import logging
import os
from typing import Dict, List, Optional

import numpy as np

from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.crops import clip_bbox_xyxy
from src.shelfwatcher.vision.schemas import DetectorBox

logger = logging.getLogger(__name__)


class ProductDetector:
    """
    Stage A: Generic product detector backed by Ultralytics YOLO (`product_detector.pt`).
    Loads weights once and reuses them across frames.
    """

    def __init__(
        self,
        weights_path: Optional[str] = None,
        device: Optional[str] = None,
        imgsz: Optional[int] = None,
        model_version: Optional[str] = None,
    ):
        resolved = settings.resolve_path(weights_path or settings.detector_weights)
        if not os.path.exists(resolved):
            raise FileNotFoundError(
                f"Detector weights not found at '{resolved}'. "
                "Verify DETECTOR_WEIGHTS in configuration."
            )

        from ultralytics import YOLO

        self.weights_path = resolved
        self.device = device or settings.inference_device
        self.imgsz = imgsz or settings.detector_image_size
        self.model_version = model_version or settings.detector_model_version

        logger.info("Loading YOLO product detector from %s (device=%s)", self.weights_path, self.device)
        self.model = YOLO(self.weights_path)
        self.class_names: Dict[int, str] = {
            int(k): str(v) for k, v in getattr(self.model, "names", {0: "object"}).items()
        }

    def detect(
        self,
        frame: np.ndarray,
        conf: Optional[float] = None,
        iou: Optional[float] = None,
        imgsz: Optional[int] = None,
    ) -> List[DetectorBox]:
        """Run generic product detection on a BGR image and return clipped boxes."""
        if frame is None or frame.size == 0:
            return []

        img_h, img_w = frame.shape[:2]
        conf_thresh = settings.detector_confidence if conf is None else float(conf)
        iou_thresh = settings.iou_nms if iou is None else float(iou)
        image_size = self.imgsz if imgsz is None else int(imgsz)

        results = self.model.predict(
            source=frame,
            conf=conf_thresh,
            iou=iou_thresh,
            imgsz=image_size,
            device=self.device,
            verbose=False,
        )

        if not results:
            return []

        boxes = results[0].boxes
        if boxes is None or len(boxes) == 0:
            return []

        detections: List[DetectorBox] = []
        for box in boxes:
            xyxy = box.xyxy[0].cpu().numpy()
            clipped = clip_bbox_xyxy(
                x1=float(xyxy[0]),
                y1=float(xyxy[1]),
                x2=float(xyxy[2]),
                y2=float(xyxy[3]),
                image_width=img_w,
                image_height=img_h,
            )
            if clipped is None:
                continue

            cls_id = int(box.cls[0].item())
            cls_name = self.class_names.get(cls_id, "object")
            confidence = float(box.conf[0].item())

            detections.append(
                DetectorBox(
                    bbox=clipped,
                    bbox_norm=clipped.to_normalized(img_w, img_h),
                    confidence=confidence,
                    class_id=cls_id,
                    class_name=cls_name,
                    model_version=self.model_version,
                )
            )

        return detections


_detector_instance: Optional[ProductDetector] = None


def get_detector(
    weights_path: Optional[str] = None,
    device: Optional[str] = None,
    force_reload: bool = False,
) -> ProductDetector:
    """Return cached singleton ProductDetector instance."""
    global _detector_instance
    if force_reload or _detector_instance is None:
        _detector_instance = ProductDetector(weights_path=weights_path, device=device)
    elif weights_path is not None:
        resolved = settings.resolve_path(weights_path)
        if resolved != _detector_instance.weights_path:
            _detector_instance = ProductDetector(weights_path=resolved, device=device)
    return _detector_instance


def detect_products(
    frame: np.ndarray,
    conf: Optional[float] = None,
) -> List[DetectorBox]:
    """Top-level interface returning generic product detections for one frame."""
    return get_detector().detect(frame=frame, conf=conf)
