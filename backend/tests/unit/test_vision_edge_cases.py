import numpy as np
import pytest

from src.shelfwatcher.ingestion.quality import check_quality
from src.shelfwatcher.vision.classifier import get_classifier
from src.shelfwatcher.vision.detector import get_detector
from src.shelfwatcher.vision.pipeline import run_two_stage_pipeline


def test_detector_and_classifier_singletons():
    d1 = get_detector()
    d2 = get_detector()
    assert d1 is d2
    assert 0 in d1.class_names

    c1 = get_classifier()
    c2 = get_classifier()
    assert c1 is c2
    assert len(c1.expected_classes) == 28


def test_detector_handles_empty_frame():
    det = get_detector()
    assert det.detect(None) == []  # type: ignore[arg-type]
    assert det.detect(np.array([], dtype=np.uint8)) == []


def test_pipeline_rejects_empty_or_corrupt_frame():
    with pytest.raises(ValueError):
        run_two_stage_pipeline(image=None, save_annotated=False)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        run_two_stage_pipeline(image=np.zeros((0, 0, 3), dtype=np.uint8), save_annotated=False)


def test_pipeline_handles_blank_frame_with_zero_detections():
    blank = np.full((320, 320, 3), 120, dtype=np.uint8)
    res = run_two_stage_pipeline(image=blank, source_id="test_blank", save_annotated=False)
    assert res.total_detected == 0
    assert res.total_classified == 0
    assert res.unknown_count == 0
    assert res.visible_counts == {}


def test_quality_gate_rejects_empty_dark_and_uniform_frames():
    assert check_quality(np.array([], dtype=np.uint8)).valid_flag is False
    dark = np.full((100, 100, 3), 5, dtype=np.uint8)
    assert check_quality(dark).valid_flag is False
    uniform = np.full((100, 100, 3), 128, dtype=np.uint8)
    assert check_quality(uniform).valid_flag is False
