from src.shelfwatcher.vision.comparison import compare_snapshots
from src.shelfwatcher.vision.counting import aggregate_visible_counts
from src.shelfwatcher.vision.schemas import ClassifiedDetection
from src.shelfwatcher.vision.zones import ShelfZoneSpec, assign_zones


def _det(idx: int, cls: str, is_unknown: bool = False, cx: float = 0.5, cy: float = 0.25) -> ClassifiedDetection:
    w = 0.1
    x1, y1, x2, y2 = (cx - w / 2) * 1000, (cy - w / 2) * 1000, (cx + w / 2) * 1000, (cy + w / 2) * 1000
    return ClassifiedDetection(
        index=idx,
        bbox=(x1, y1, x2, y2),
        bbox_norm=(cx - w / 2, cy - w / 2, cx + w / 2, cy + w / 2),
        detector_confidence=0.85,
        predicted_class="UNKNOWN" if is_unknown else cls,
        sku_id=None if is_unknown else 1,
        classifier_confidence=0.4 if is_unknown else 0.9,
        is_unknown=is_unknown,
        crop_valid=True,
    )


def test_visible_count_aggregation_and_no_double_counting():
    dets = [
        _det(0, "milka_chocolate"),
        _det(1, "milka_chocolate"),
        _det(1, "milka_chocolate"),  # duplicate index should not double-count
        _det(2, "lays_classic"),
        _det(3, "UNKNOWN", is_unknown=True),
    ]
    summary = aggregate_visible_counts(dets)
    assert summary.total_detected == 4
    assert summary.total_classified == 3
    assert summary.unknown_count == 1
    assert summary.visible_counts == {"lays_classic": 1, "milka_chocolate": 2}


def test_zone_assignment_and_neutral_comparison():
    zones = [
        ShelfZoneSpec(zone_id=1, name="Upper", polygon=[[0.0, 0.0], [1.0, 0.0], [1.0, 0.5], [0.0, 0.5]], normalized=True),
        ShelfZoneSpec(zone_id=2, name="Lower", polygon=[[0.0, 0.5], [1.0, 0.5], [1.0, 1.0], [0.0, 1.0]], normalized=True),
    ]
    dets = [_det(0, "milka_chocolate", cy=0.25)]
    occ = assign_zones(dets, zones, 1000, 1000)
    assert occ["Upper"]["occupied"] is True
    assert occ["Lower"]["occupied"] is False

    events = compare_snapshots(
        prev_counts={"milka_chocolate": 3},
        curr_counts={"milka_chocolate": 1},
        zone_occupancy=occ,
    )
    event_types = {e.event_type for e in events}
    assert "possible_removal" in event_types
    assert "count_changed" in event_types
    assert "zone_empty" in event_types
    assert "sale" not in event_types
