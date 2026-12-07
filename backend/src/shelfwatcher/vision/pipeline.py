import logging
import os
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from src.shelfwatcher.config import settings
from src.shelfwatcher.ingestion.quality import check_quality
from src.shelfwatcher.vision.classifier import get_classifier
from src.shelfwatcher.vision.counting import aggregate_visible_counts
from src.shelfwatcher.vision.crops import clip_bbox_xyxy, extract_crops
from src.shelfwatcher.vision.detector import get_detector
from src.shelfwatcher.vision.schemas import (
    ClassifiedDetection,
    DetectorBox,
    FrameResult,
)
from src.shelfwatcher.vision.zones import ShelfZoneSpec, assign_zones

logger = logging.getLogger(__name__)


def annotate_frame(
    image: np.ndarray,
    detections: List[ClassifiedDetection],
) -> np.ndarray:
    """
    Draw bounding boxes, predicted SKU labels, and confidence values on a copy of the image.
    Uses a distinct visual color and `[UNKNOWN]` label for uncertain/unsupported predictions.
    """
    annotated = image.copy()
    img_h, img_w = annotated.shape[:2]

    # BGR colors
    COLOR_KNOWN = (46, 204, 113)    # Emerald green for confident known SKUs
    COLOR_UNKNOWN = (0, 140, 255)   # Distinct amber/orange for UNKNOWN
    COLOR_INVALID = (60, 60, 230)   # Red for invalid/rejected crops

    font = cv2.FONT_HERSHEY_SIMPLEX
    font_scale = max(0.38, min(0.65, img_w / 1800.0))
    thickness = max(1, int(round(font_scale * 2.5)))

    for det in detections:
        x1 = max(0, min(img_w - 1, int(round(det.bbox[0]))))
        y1 = max(0, min(img_h - 1, int(round(det.bbox[1]))))
        x2 = max(0, min(img_w - 1, int(round(det.bbox[2]))))
        y2 = max(0, min(img_h - 1, int(round(det.bbox[3]))))

        if not det.crop_valid:
            color = COLOR_INVALID
            label = "UNKNOWN (bad crop)"
        elif det.is_unknown or det.predicted_class == "UNKNOWN":
            color = COLOR_UNKNOWN
            label = f"UNKNOWN {det.classifier_confidence:.2f}"
        else:
            color = COLOR_KNOWN
            label = f"{det.predicted_class} {det.classifier_confidence:.2f}"

        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)

        (tw, th), _ = cv2.getTextSize(label, font, font_scale, thickness)
        label_y1 = max(0, y1 - th - 8)
        label_y2 = y1 if y1 >= th + 8 else min(img_h - 1, y1 + th + 8)
        cv2.rectangle(annotated, (x1, label_y1), (min(img_w - 1, x1 + tw + 8), label_y2), color, -1)

        text_y = label_y2 - 4 if y1 >= th + 8 else label_y2 - 4
        cv2.putText(
            annotated,
            label,
            (x1 + 4, text_y),
            font,
            font_scale,
            (255, 255, 255),
            thickness,
            cv2.LINE_AA,
        )

    return annotated


def roi_bounds(
    image_width: int,
    image_height: int,
    roi_polygon: Optional[Sequence[Sequence[float]]],
) -> Tuple[int, int, int, int]:
    """
    Return the (x1, y1, x2, y2) pixel rectangle enclosing a shelf ROI polygon.
    Polygons whose coordinates are all within [0, 1] are treated as normalized.
    Without a valid polygon (fewer than 3 vertices) the whole frame is used.
    """
    if not roi_polygon or len(roi_polygon) < 3:
        return 0, 0, image_width, image_height
    pts = np.array(roi_polygon, dtype=np.float64)
    if float(pts.max()) <= 1.0:
        pts = pts * np.array([image_width, image_height], dtype=np.float64)
    x1 = int(max(0, np.floor(pts[:, 0].min())))
    y1 = int(max(0, np.floor(pts[:, 1].min())))
    x2 = int(min(image_width, np.ceil(pts[:, 0].max())))
    y2 = int(min(image_height, np.ceil(pts[:, 1].max())))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return 0, 0, image_width, image_height
    return x1, y1, x2, y2


def run_two_stage_pipeline(
    image: np.ndarray,
    source_id: str = "upload",
    frame_id: Optional[int] = None,
    timestamp: Optional[datetime] = None,
    detector_conf: Optional[float] = None,
    sku_conf: Optional[float] = None,
    save_annotated: Optional[bool] = None,
    save_crops: Optional[bool] = None,
    output_dir: Optional[str] = None,
    output_filename: Optional[str] = None,
    zones: Optional[List[ShelfZoneSpec]] = None,
    sku_id_map: Optional[Dict[str, int]] = None,
    data_origin: str = "local_test",
    roi_polygon: Optional[Sequence[Sequence[float]]] = None,
) -> FrameResult:
    """
    Execute the complete two-stage YOLO inference pipeline on one frame:
      1. Validate the frame and measure quality.
      2. Stage A: detect generic product boxes (inside the shelf ROI when configured).
      3. Crop each detected product safely.
      4. Stage B: classify all valid crops in batches into a SKU or UNKNOWN.
      5. Assign optional shelf zones and aggregate visible SKU counts.
      6. Annotate and optionally save the output image.
    All returned boxes are in full-frame pixel coordinates.
    """
    t_start = time.perf_counter()
    ts = timestamp or datetime.now(timezone.utc)

    if image is None or not hasattr(image, "size") or image.size == 0:
        raise ValueError("Input image is empty or could not be decoded.")
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"Expected a 3-channel BGR image, got shape {image.shape}.")

    img_h, img_w = image.shape[:2]
    quality_res = check_quality(image)
    quality_dict = {
        "valid_flag": quality_res.valid_flag,
        "quality_score": round(quality_res.quality_score, 3),
        "brightness": round(quality_res.brightness, 2),
        "blur_variance": round(quality_res.blur_variance, 2),
        "identical_ratio": round(quality_res.identical_ratio, 4),
        "warnings": [quality_res.failure_reason] if quality_res.failure_reason else [],
    }

    detector = get_detector()
    classifier = get_classifier()
    det_threshold = settings.detector_confidence if detector_conf is None else float(detector_conf)
    sku_threshold = settings.sku_confidence if sku_conf is None else float(sku_conf)

    # Stage A: generic product detection, restricted to the shelf ROI if one is configured
    rx1, ry1, rx2, ry2 = roi_bounds(img_w, img_h, roi_polygon)
    roi_img = image[ry1:ry2, rx1:rx2] if (rx1, ry1, rx2, ry2) != (0, 0, img_w, img_h) else image
    roi_boxes = detector.detect(roi_img, conf=det_threshold)
    det_boxes: List[DetectorBox] = []
    for b in roi_boxes:
        full = clip_bbox_xyxy(b.bbox.x1 + rx1, b.bbox.y1 + ry1, b.bbox.x2 + rx1, b.bbox.y2 + ry1, img_w, img_h)
        if full is None:
            continue
        det_boxes.append(
            DetectorBox(
                bbox=full,
                bbox_norm=full.to_normalized(img_w, img_h),
                confidence=b.confidence,
                class_id=b.class_id,
                class_name=b.class_name,
                model_version=b.model_version,
            )
        )

    # Safe crop extraction from the full frame
    crops = extract_crops(image, det_boxes)

    should_save_crops = settings.save_crops if save_crops is None else save_crops
    crops_dir = settings.resolve_path(settings.crops_output_dir)
    if should_save_crops:
        os.makedirs(crops_dir, exist_ok=True)
        for crop_item in crops:
            if crop_item.valid and crop_item.crop_image is not None:
                crop_name = f"{source_id}_{ts.strftime('%Y%m%d_%H%M%S')}_crop_{crop_item.index}.jpg"
                crop_path = os.path.join(crops_dir, crop_name)
                cv2.imwrite(crop_path, crop_item.crop_image)
                crop_item.saved_path = crop_path

    # Stage B: batched SKU classification for valid crops
    cls_results = classifier.classify_batch(
        [c.crop_image if c.valid else None for c in crops],
        conf_threshold=sku_threshold,
        sku_id_map=sku_id_map,
    )

    classified_detections: List[ClassifiedDetection] = []
    for det_box, crop_item, cls_res in zip(det_boxes, crops, cls_results):
        crop_ok = crop_item.valid and crop_item.crop_image is not None
        classified_detections.append(
            ClassifiedDetection(
                index=crop_item.index,
                bbox=det_box.bbox.as_xyxy(),
                bbox_norm=det_box.bbox_norm,
                detector_confidence=det_box.confidence,
                predicted_class=cls_res.predicted_class if crop_ok else "UNKNOWN",
                sku_id=cls_res.sku_id if crop_ok else None,
                classifier_confidence=cls_res.confidence if crop_ok else 0.0,
                is_unknown=cls_res.is_unknown if crop_ok else True,
                crop_valid=crop_ok,
                crop_reason=None if crop_ok else crop_item.rejection_reason,
                raw_classifier_class=cls_res.raw_class if crop_ok else None,
                unknown_reason=cls_res.unknown_reason if crop_ok else crop_item.rejection_reason,
                top_k=[
                    {"class_index": c.class_index, "class_name": c.class_name, "confidence": c.confidence}
                    for c in cls_res.top_k
                ] if crop_ok else [],
                detector_model_version=detector.model_version,
                classifier_model_version=classifier.model_version,
            )
        )

    zone_occupancy = assign_zones(classified_detections, zones, img_w, img_h) if zones else {}
    counts = aggregate_visible_counts(classified_detections)

    should_annotate = settings.save_annotated_frames if save_annotated is None else save_annotated
    annotated_path: Optional[str] = None
    if should_annotate:
        ann_dir = settings.resolve_path(output_dir or settings.annotated_output_dir)
        os.makedirs(ann_dir, exist_ok=True)
        fname = output_filename or f"ann_{source_id}_{ts.strftime('%Y%m%d_%H%M%S_%f')}.jpg"
        annotated_path = os.path.join(ann_dir, fname)
        annotated_img = annotate_frame(image, classified_detections)
        if (rx1, ry1, rx2, ry2) != (0, 0, img_w, img_h):
            cv2.rectangle(annotated_img, (rx1, ry1), (rx2 - 1, ry2 - 1), (255, 191, 0), 2)
        if not cv2.imwrite(annotated_path, annotated_img):
            raise IOError(f"Failed to write annotated frame to {annotated_path}")

    elapsed_ms = (time.perf_counter() - t_start) * 1000.0

    return FrameResult(
        frame_id=frame_id,
        source_id=source_id,
        timestamp=ts,
        image_width=img_w,
        image_height=img_h,
        detector_model_version=detector.model_version,
        classifier_model_version=classifier.model_version,
        detections=classified_detections,
        total_detected=counts.total_detected,
        total_classified=counts.total_classified,
        unknown_count=counts.unknown_count,
        visible_counts=counts.visible_counts,
        zone_counts=counts.zone_counts,
        zone_occupancy=zone_occupancy,
        annotated_image_path=annotated_path,
        quality=quality_dict,
        inference_ms=elapsed_ms,
        data_origin=data_origin,
        thresholds={"detector_confidence": det_threshold, "sku_confidence": sku_threshold},
        roi_bounds=[rx1, ry1, rx2, ry2],
    )
