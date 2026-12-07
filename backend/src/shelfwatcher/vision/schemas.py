from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np


@dataclass(frozen=True)
class BoundingBox:
    """Pixel-space bounding box (x1, y1, x2, y2) clipped to image dimensions."""

    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    @property
    def area(self) -> float:
        return self.width * self.height

    @property
    def center(self) -> Tuple[float, float]:
        return ((self.x1 + self.x2) / 2.0, (self.y1 + self.y2) / 2.0)

    def as_xyxy(self) -> Tuple[float, float, float, float]:
        return (self.x1, self.y1, self.x2, self.y2)

    def as_int_xyxy(self) -> Tuple[int, int, int, int]:
        return (int(round(self.x1)), int(round(self.y1)), int(round(self.x2)), int(round(self.y2)))

    def to_normalized(self, image_width: int, image_height: int) -> Tuple[float, float, float, float]:
        if image_width <= 0 or image_height <= 0:
            return (0.0, 0.0, 0.0, 0.0)
        return (
            round(self.x1 / image_width, 6),
            round(self.y1 / image_height, 6),
            round(self.x2 / image_width, 6),
            round(self.y2 / image_height, 6),
        )


@dataclass
class DetectorBox:
    """Output of Stage A generic product detector."""

    bbox: BoundingBox
    bbox_norm: Tuple[float, float, float, float]
    confidence: float
    class_id: int
    class_name: str
    model_version: str


@dataclass
class CropItem:
    """Extracted product crop with validation metadata."""

    index: int
    bbox: BoundingBox
    bbox_norm: Tuple[float, float, float, float]
    crop_image: Optional[np.ndarray]
    valid: bool
    width: int
    height: int
    rejection_reason: Optional[str] = None
    saved_path: Optional[str] = None


@dataclass
class ClassificationCandidate:
    class_index: int
    class_name: str
    confidence: float


@dataclass
class ClassificationResult:
    """Output of Stage B SKU classifier."""

    predicted_class: str  # SKU class name or "UNKNOWN"
    raw_class: Optional[str]
    raw_class_index: Optional[int]
    sku_id: Optional[int]
    confidence: float
    is_unknown: bool
    top_k: List[ClassificationCandidate] = field(default_factory=list)
    model_version: str = "classifier-v1"
    unknown_reason: Optional[str] = None


@dataclass
class ClassifiedDetection:
    """Combined Stage A + Stage B detection result for one product instance."""

    index: int
    bbox: Tuple[float, float, float, float]       # pixel xyxy
    bbox_norm: Tuple[float, float, float, float]  # normalized xyxy in [0, 1]
    detector_confidence: float
    predicted_class: str                          # SKU class name or "UNKNOWN"
    sku_id: Optional[int]
    classifier_confidence: float
    is_unknown: bool
    crop_valid: bool
    crop_reason: Optional[str] = None
    raw_classifier_class: Optional[str] = None
    unknown_reason: Optional[str] = None
    top_k: List[Dict[str, Any]] = field(default_factory=list)
    zone_id: Optional[int] = None
    zone_name: Optional[str] = None
    detector_model_version: str = "detector-v1"
    classifier_model_version: str = "classifier-v1"


@dataclass
class FrameResult:
    """Complete two-stage inference output for a single frame."""

    frame_id: Optional[int]
    source_id: str
    timestamp: datetime
    image_width: int
    image_height: int
    detector_model_version: str
    classifier_model_version: str
    detections: List[ClassifiedDetection]
    total_detected: int
    total_classified: int
    unknown_count: int
    visible_counts: Dict[str, int]
    zone_counts: Dict[str, Dict[str, int]] = field(default_factory=dict)
    zone_occupancy: Dict[str, Any] = field(default_factory=dict)
    annotated_image_path: Optional[str] = None
    quality: Dict[str, Any] = field(default_factory=dict)
    inference_ms: float = 0.0
    data_origin: str = "local_test"
    thresholds: Dict[str, float] = field(default_factory=dict)
    roi_bounds: Optional[List[int]] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "frame_id": self.frame_id,
            "source_id": self.source_id,
            "timestamp": self.timestamp.isoformat(),
            "image_width": self.image_width,
            "image_height": self.image_height,
            "detector_model_version": self.detector_model_version,
            "classifier_model_version": self.classifier_model_version,
            "total_detected": self.total_detected,
            "total_classified": self.total_classified,
            "unknown_count": self.unknown_count,
            "visible_counts": self.visible_counts,
            "zone_counts": self.zone_counts,
            "zone_occupancy": self.zone_occupancy,
            "annotated_image_path": self.annotated_image_path,
            "quality": self.quality,
            "inference_ms": round(self.inference_ms, 2),
            "data_origin": self.data_origin,
            "thresholds": self.thresholds,
            "roi_bounds": self.roi_bounds,
            "detections": [
                {
                    "index": d.index,
                    "bbox": list(d.bbox),
                    "bbox_norm": list(d.bbox_norm),
                    "detector_confidence": round(d.detector_confidence, 4),
                    "predicted_class": d.predicted_class,
                    "sku_id": d.sku_id,
                    "classifier_confidence": round(d.classifier_confidence, 4),
                    "is_unknown": d.is_unknown,
                    "crop_valid": d.crop_valid,
                    "crop_reason": d.crop_reason,
                    "raw_classifier_class": d.raw_classifier_class,
                    "unknown_reason": d.unknown_reason,
                    "top_k": d.top_k,
                    "zone_id": d.zone_id,
                    "zone_name": d.zone_name,
                    "detector_model_version": d.detector_model_version,
                    "classifier_model_version": d.classifier_model_version,
                }
                for d in self.detections
            ],
        }
