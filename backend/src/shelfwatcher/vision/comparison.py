"""
Frame-to-frame comparison with neutral event semantics (PROJECT_CONTEXT Section 9.10 and 14).

A count decrease is never reported as a sale: it can be caused by occlusion, camera
movement, lighting, detection misses, or products being moved. Event names are limited to
`possible_addition`, `possible_removal`, `count_changed`, `zone_empty`, `unknown_detected`.
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

NEUTRAL_NOTE = "Visual count change between comparable frames; not proof of sale."


@dataclass
class ComparisonEvent:
    """Neutral frame-to-frame visual change event (never claims a sale)."""

    event_type: str  # possible_addition | possible_removal | count_changed | zone_empty | unknown_detected
    sku_class: Optional[str]
    before_count: int
    after_count: int
    delta: int
    zone_name: Optional[str] = None
    evidence: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SnapshotContext:
    """Capture conditions that must match for two snapshots to be comparable."""

    camera_id: Optional[int]
    image_width: Optional[int]
    image_height: Optional[int]
    detector_version: Optional[str]
    classifier_version: Optional[str]
    detector_confidence: Optional[float] = None
    sku_confidence: Optional[float] = None
    roi_bounds: Optional[Sequence[int]] = None  # pixel rectangle analysed; None = unknown/whole frame


@dataclass
class Comparability:
    comparable: bool
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"comparable": self.comparable, "reasons": self.reasons}


def check_comparability(prev: SnapshotContext, curr: SnapshotContext) -> Comparability:
    """
    Decide whether two snapshots can be compared. A different camera, image size (a proxy
    for camera movement or ROI change), model version, or threshold makes count deltas
    meaningless, so the comparison is flagged invalid instead of producing events.
    """
    reasons: List[str] = []
    if prev.camera_id != curr.camera_id:
        reasons.append("different camera/source")
    if (prev.image_width, prev.image_height) != (curr.image_width, curr.image_height):
        reasons.append(
            f"image size changed ({prev.image_width}x{prev.image_height} -> "
            f"{curr.image_width}x{curr.image_height}); camera or ROI may have moved"
        )
    if prev.detector_version != curr.detector_version:
        reasons.append(f"detector version changed ({prev.detector_version} -> {curr.detector_version})")
    if prev.classifier_version != curr.classifier_version:
        reasons.append(f"classifier version changed ({prev.classifier_version} -> {curr.classifier_version})")
    if prev.roi_bounds is not None and curr.roi_bounds is not None and list(prev.roi_bounds) != list(curr.roi_bounds):
        reasons.append(f"shelf ROI changed ({list(prev.roi_bounds)} -> {list(curr.roi_bounds)})")
    for name in ("detector_confidence", "sku_confidence"):
        a, b = getattr(prev, name), getattr(curr, name)
        if a is not None and b is not None and abs(float(a) - float(b)) > 1e-9:
            reasons.append(f"{name} threshold changed ({a} -> {b})")
    return Comparability(comparable=not reasons, reasons=reasons)


def detect_consistent_changes(
    history: Sequence[Mapping[str, int]],
    consistency_frames: int = 1,
    tolerance: int = 0,
) -> List[ComparisonEvent]:
    """
    Report per-SKU count changes that have persisted for `consistency_frames` consecutive
    comparable snapshots.

    `history` is ordered oldest -> newest and ends with the current snapshot. With k =
    consistency_frames, a change fires at the current snapshot when the last k counts all
    agree (within tolerance) with the current count and the count just before them differs
    by more than tolerance. Each stable change therefore fires exactly once, and a product
    that disappears for fewer than k frames is not reported.
    """
    k = max(1, int(consistency_frames))
    if len(history) < k + 1:
        return []

    window = history[-k:]
    baseline = history[-k - 1]
    current = history[-1]
    skus = sorted(set().union(*[set(h.keys()) for h in [baseline, *window]]))

    events: List[ComparisonEvent] = []
    for sku in skus:
        after = int(current.get(sku, 0))
        if any(abs(int(h.get(sku, 0)) - after) > tolerance for h in window):
            continue  # not yet stable across the consistency window
        before = int(baseline.get(sku, 0))
        delta = after - before
        if abs(delta) <= tolerance:
            continue
        events.append(
            ComparisonEvent(
                event_type="possible_addition" if delta > 0 else "possible_removal",
                sku_class=sku,
                before_count=before,
                after_count=after,
                delta=delta,
                evidence={"note": NEUTRAL_NOTE, "consistency_frames": k},
            )
        )

    total_before = sum(int(v) for v in baseline.values())
    total_after = sum(int(v) for v in current.values())
    totals_stable = all(abs(sum(int(v) for v in h.values()) - total_after) <= tolerance for h in window)
    if totals_stable and abs(total_after - total_before) > tolerance:
        events.append(
            ComparisonEvent(
                event_type="count_changed",
                sku_class=None,
                before_count=total_before,
                after_count=total_after,
                delta=total_after - total_before,
                evidence={"note": "Total classified visible count changed.", "consistency_frames": k},
            )
        )
    return events


def frame_level_events(
    curr_unknown: int = 0,
    prev_unknown: int = 0,
    zone_occupancy: Optional[Dict[str, Any]] = None,
) -> List[ComparisonEvent]:
    """Events that describe the current frame alone and need no comparison baseline."""
    events: List[ComparisonEvent] = []
    if curr_unknown > 0:
        events.append(
            ComparisonEvent(
                event_type="unknown_detected",
                sku_class="UNKNOWN",
                before_count=prev_unknown,
                after_count=curr_unknown,
                delta=curr_unknown - prev_unknown,
                evidence={"unknown_count": curr_unknown},
            )
        )
    for z_name, z_info in (zone_occupancy or {}).items():
        if isinstance(z_info, dict) and not z_info.get("occupied", True):
            events.append(
                ComparisonEvent(
                    event_type="zone_empty",
                    sku_class=None,
                    before_count=0,
                    after_count=0,
                    delta=0,
                    zone_name=z_name,
                    evidence={"zone_id": z_info.get("zone_id"), "zone_name": z_name},
                )
            )
    return events


def compare_snapshots(
    prev_counts: Dict[str, int],
    curr_counts: Dict[str, int],
    prev_unknown: int = 0,
    curr_unknown: int = 0,
    tolerance: int = 0,
    zone_occupancy: Optional[Dict[str, Any]] = None,
) -> List[ComparisonEvent]:
    """
    Direct comparison of two visible-count dictionaries (no consistency window).
    Used for explicit user-selected snapshot pairs and scheduled rechecks.
    """
    events = detect_consistent_changes([prev_counts, curr_counts], consistency_frames=1, tolerance=tolerance)
    events.extend(frame_level_events(curr_unknown=curr_unknown, prev_unknown=prev_unknown,
                                     zone_occupancy=zone_occupancy))
    return events
