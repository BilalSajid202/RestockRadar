import numpy as np

from src.shelfwatcher.vision.classifier import get_classifier, load_class_mapping


def test_class_mapping_matches_trained_classifier():
    mapping = load_class_mapping()
    expected = mapping["classifier_classes"]
    classifier = get_classifier()
    ordered = [classifier.model_names[i] for i in sorted(classifier.model_names.keys())]
    assert ordered == expected
    assert len(ordered) == 28


def test_classifier_returns_unknown_for_invalid_crop():
    classifier = get_classifier()
    res = classifier.classify(np.array([], dtype=np.uint8))
    assert res.is_unknown is True
    assert res.predicted_class == "UNKNOWN"
    assert res.sku_id is None


def test_classifier_returns_unknown_when_below_threshold():
    classifier = get_classifier()
    # Blank gray image should not reach 0.99 confidence
    blank = np.full((64, 64, 3), 128, dtype=np.uint8)
    res = classifier.classify(blank, conf_threshold=0.9999)
    assert res.is_unknown is True
    assert res.predicted_class == "UNKNOWN"
    assert res.sku_id is None
