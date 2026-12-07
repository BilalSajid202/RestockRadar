from src.shelfwatcher.vision.classifier import (
    SKUClassifier,
    classify_product_crop,
    get_classifier,
    load_class_mapping,
)
from src.shelfwatcher.vision.comparison import (
    Comparability,
    ComparisonEvent,
    SnapshotContext,
    check_comparability,
    compare_snapshots,
    detect_consistent_changes,
    frame_level_events,
)
from src.shelfwatcher.vision.counting import (
    CountingSummary,
    aggregate_visible_counts,
    summarize_frame_counts,
)
from src.shelfwatcher.vision.crops import clip_bbox_xyxy, extract_crop, extract_crops
from src.shelfwatcher.vision.detector import (
    ProductDetector,
    detect_products,
    get_detector,
)
from src.shelfwatcher.vision.pipeline import annotate_frame, run_two_stage_pipeline
from src.shelfwatcher.vision.schemas import (
    BoundingBox,
    ClassificationResult,
    ClassifiedDetection,
    CropItem,
    DetectorBox,
    FrameResult,
)
from src.shelfwatcher.vision.zones import ShelfZoneSpec, assign_zones

__all__ = [
    "ProductDetector",
    "get_detector",
    "detect_products",
    "SKUClassifier",
    "get_classifier",
    "classify_product_crop",
    "load_class_mapping",
    "clip_bbox_xyxy",
    "extract_crop",
    "extract_crops",
    "aggregate_visible_counts",
    "summarize_frame_counts",
    "CountingSummary",
    "ShelfZoneSpec",
    "assign_zones",
    "Comparability",
    "ComparisonEvent",
    "SnapshotContext",
    "check_comparability",
    "compare_snapshots",
    "detect_consistent_changes",
    "frame_level_events",
    "annotate_frame",
    "run_two_stage_pipeline",
    "BoundingBox",
    "DetectorBox",
    "CropItem",
    "ClassificationResult",
    "ClassifiedDetection",
    "FrameResult",
]
