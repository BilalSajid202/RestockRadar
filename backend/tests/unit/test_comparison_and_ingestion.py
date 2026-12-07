"""Unit tests for comparability, the consistency rule, and frame ingestion helpers."""
import os
from datetime import timezone

import cv2
import numpy as np
import pytest

from src.shelfwatcher.ingestion.base import normalize_frame
from src.shelfwatcher.ingestion.replay import ReplaySource, parse_timestamp_from_name
from src.shelfwatcher.ingestion.upload import (
    UploadValidationError,
    decode_image_upload,
    validate_video_upload,
)
from src.shelfwatcher.vision.comparison import (
    SnapshotContext,
    check_comparability,
    detect_consistent_changes,
    frame_level_events,
)
from src.shelfwatcher.vision.pipeline import roi_bounds


def _ctx(**overrides) -> SnapshotContext:
    base = dict(camera_id=1, image_width=640, image_height=480, detector_version="d1",
                classifier_version="c1", detector_confidence=0.25, sku_confidence=0.6,
                roi_bounds=[0, 0, 640, 480])
    base.update(overrides)
    return SnapshotContext(**base)


# --- comparability ---------------------------------------------------------------------------

def test_identical_context_is_comparable():
    assert check_comparability(_ctx(), _ctx()).comparable is True


@pytest.mark.parametrize("change,needle", [
    ({"camera_id": 2}, "camera"),
    ({"image_width": 1280}, "image size"),
    ({"detector_version": "d2"}, "detector version"),
    ({"classifier_version": "c2"}, "classifier version"),
    ({"sku_confidence": 0.7}, "sku_confidence"),
    ({"roi_bounds": [0, 0, 320, 240]}, "ROI"),
])
def test_context_changes_make_snapshots_incomparable(change, needle):
    res = check_comparability(_ctx(), _ctx(**change))
    assert res.comparable is False
    assert any(needle in r for r in res.reasons)


# --- consistency rule ------------------------------------------------------------------------

def test_single_frame_dropout_is_not_reported_with_consistency_two():
    history = [{"milka": 3}, {"milka": 3}, {"milka": 0}]
    assert detect_consistent_changes(history, consistency_frames=2) == []


def test_persistent_change_fires_once():
    h = [{"milka": 3}, {"milka": 3}, {"milka": 1}, {"milka": 1}]
    events = detect_consistent_changes(h, consistency_frames=2)
    removal = [e for e in events if e.event_type == "possible_removal"]
    assert len(removal) == 1 and removal[0].before_count == 3 and removal[0].after_count == 1
    # One frame later the change is old news: nothing fires again
    assert detect_consistent_changes(h + [{"milka": 1}], consistency_frames=2) == []


def test_tolerance_suppresses_small_changes_and_events_are_neutral():
    assert detect_consistent_changes([{"a": 5}, {"a": 4}], consistency_frames=1, tolerance=1) == []
    events = detect_consistent_changes([{"a": 2}, {"a": 5}], consistency_frames=1)
    types = {e.event_type for e in events}
    assert types == {"possible_addition", "count_changed"}
    assert not any("sale" in e.event_type for e in events)


def test_new_sku_appearing_is_possible_addition():
    events = detect_consistent_changes([{}, {"lays": 2}], consistency_frames=1)
    assert any(e.event_type == "possible_addition" and e.sku_class == "lays" for e in events)


def test_frame_level_events():
    events = frame_level_events(curr_unknown=2, zone_occupancy={
        "Upper": {"zone_id": 1, "occupied": True}, "Lower": {"zone_id": 2, "occupied": False},
    })
    types = [(e.event_type, e.zone_name) for e in events]
    assert ("unknown_detected", None) in types
    assert ("zone_empty", "Lower") in types
    assert ("zone_empty", "Upper") not in types


# --- ROI -------------------------------------------------------------------------------------

def test_roi_bounds_normalized_pixel_and_invalid():
    assert roi_bounds(100, 50, None) == (0, 0, 100, 50)
    assert roi_bounds(100, 50, [[0.1, 0.2], [0.5, 0.2], [0.5, 0.8], [0.1, 0.8]]) == (10, 10, 50, 40)
    assert roi_bounds(100, 50, [[10, 5], [60, 5], [60, 45]]) == (10, 5, 60, 45)
    assert roi_bounds(100, 50, [[0.5, 0.5], [0.5, 0.5], [0.5, 0.5]]) == (0, 0, 100, 50)  # degenerate


# --- frame normalization and uploads -------------------------------------------------------

def test_normalize_frame_channels():
    assert normalize_frame(None) is None
    assert normalize_frame(np.zeros((0, 0), np.uint8)) is None
    assert normalize_frame(np.zeros((10, 10), np.uint8)).shape == (10, 10, 3)
    assert normalize_frame(np.zeros((10, 10, 4), np.uint8)).shape == (10, 10, 3)
    out = normalize_frame(np.ones((10, 10, 3), np.float32))
    assert out.dtype == np.uint8


def _jpeg(w=64, h=64) -> bytes:
    ok, buf = cv2.imencode(".jpg", np.random.randint(0, 255, (h, w, 3), np.uint8))
    assert ok
    return buf.tobytes()


def test_decode_image_upload_accepts_valid_and_rejects_bad():
    assert decode_image_upload(_jpeg(), "shelf.jpg").shape == (64, 64, 3)
    with pytest.raises(UploadValidationError) as e:
        decode_image_upload(b"not an image at all", "shelf.jpg")
    assert e.value.status_code == 415
    with pytest.raises(UploadValidationError) as e:
        decode_image_upload(_jpeg(), "payload.exe")
    assert e.value.status_code == 415
    with pytest.raises(UploadValidationError):
        decode_image_upload(b"", "shelf.jpg")
    with pytest.raises(UploadValidationError):
        decode_image_upload(_jpeg(16, 16), "tiny.jpg")


def test_validate_video_upload_checks_container():
    mp4_header = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
    assert validate_video_upload(mp4_header, "clip.mp4") == ".mp4"
    with pytest.raises(UploadValidationError) as e:
        validate_video_upload(_jpeg(), "clip.mp4")
    assert e.value.status_code == 415


# --- replay ----------------------------------------------------------------------------------

def test_parse_timestamp_from_name():
    ts = parse_timestamp_from_name("cam1_20261008T080000Z.jpg")
    assert ts is not None and ts.tzinfo == timezone.utc and ts.hour == 8
    assert parse_timestamp_from_name("20261008_093015.png").minute == 30
    assert parse_timestamp_from_name("frame.jpg") is None
    assert parse_timestamp_from_name("20261399_000000.jpg") is None  # invalid date


def test_replay_skips_corrupt_frames_and_stops(tmp_path):
    cv2.imwrite(os.path.join(tmp_path, "20261008_080000.jpg"), np.full((40, 40, 3), 100, np.uint8))
    with open(os.path.join(tmp_path, "20261008_080100.jpg"), "wb") as f:
        f.write(b"corrupt bytes")
    cv2.imwrite(os.path.join(tmp_path, "20261008_080200.jpg"), np.full((40, 40, 3), 150, np.uint8))

    src = ReplaySource(str(tmp_path), camera_id=7, loop=False)
    assert src.total == 3
    frames = list(src.iter_frames())
    assert [f.filename for f in frames] == ["20261008_080000.jpg", "20261008_080200.jpg"]
    assert frames[0].camera_id == 7 and frames[0].captured_at.minute == 0
    assert len(src.failures) == 1 and src.failures[0].label == "20261008_080100.jpg"
    assert src.read() is None

    src.reset()
    assert src.read().filename == "20261008_080000.jpg"


def test_replay_loop_wraps_around(tmp_path):
    cv2.imwrite(os.path.join(tmp_path, "a.jpg"), np.full((40, 40, 3), 100, np.uint8))
    src = ReplaySource(str(tmp_path), loop=True)
    assert src.read().filename == "a.jpg"
    assert src.read().filename == "a.jpg"


def test_replay_missing_folder_is_empty(tmp_path):
    src = ReplaySource(str(tmp_path / "nope"))
    assert src.total == 0 and src.read() is None
