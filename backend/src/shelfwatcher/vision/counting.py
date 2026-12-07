from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from src.shelfwatcher.vision.schemas import ClassifiedDetection, FrameResult


@dataclass
class CountingSummary:
    """Aggregated visible product counts for a single frame (not total store inventory)."""

    total_detected: int
    total_classified: int
    unknown_count: int
    visible_counts: Dict[str, int] = field(default_factory=dict)
    zone_counts: Dict[str, Dict[str, int]] = field(default_factory=dict)


def aggregate_visible_counts(
    detections: List[ClassifiedDetection],
    zone_filter: Optional[str] = None,
) -> CountingSummary:
    """
    Aggregate visible product counts per SKU from classified detections.
    - Keeps UNKNOWN detections separate from known SKU counts.
    - Prevents double-counting by tracking detection index within the frame.
    - Supports optional filtering by zone_name.
    """
    visible_counts: Dict[str, int] = {}
    zone_counts: Dict[str, Dict[str, int]] = {}
    seen_indices: Set[int] = set()

    total_detected = 0
    total_classified = 0
    unknown_count = 0

    for det in detections:
        if det.index in seen_indices:
            continue
        seen_indices.add(det.index)

        if zone_filter is not None and det.zone_name != zone_filter:
            continue

        total_detected += 1

        if det.is_unknown or det.predicted_class == "UNKNOWN":
            unknown_count += 1
            if det.zone_name:
                z_map = zone_counts.setdefault(det.zone_name, {})
                z_map["UNKNOWN"] = z_map.get("UNKNOWN", 0) + 1
        else:
            total_classified += 1
            sku_cls = det.predicted_class
            visible_counts[sku_cls] = visible_counts.get(sku_cls, 0) + 1
            if det.zone_name:
                z_map = zone_counts.setdefault(det.zone_name, {})
                z_map[sku_cls] = z_map.get(sku_cls, 0) + 1

    # Deterministic key order
    sorted_visible = dict(sorted(visible_counts.items()))
    return CountingSummary(
        total_detected=total_detected,
        total_classified=total_classified,
        unknown_count=unknown_count,
        visible_counts=sorted_visible,
        zone_counts=zone_counts,
    )


def summarize_frame_counts(frame_result: FrameResult, zone_name: Optional[str] = None) -> Dict[str, int]:
    """Convenience interface matching Section 9.8 of PROJECT_CONTEXT.md."""
    summary = aggregate_visible_counts(frame_result.detections, zone_filter=zone_name)
    return summary.visible_counts
