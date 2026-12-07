import numpy as np

from src.shelfwatcher.vision.crops import clip_bbox_xyxy, extract_crop
from src.shelfwatcher.vision.schemas import BoundingBox


def test_clip_bbox_valid_and_out_of_bounds():
    clipped = clip_bbox_xyxy(-10.0, -5.0, 250.0, 120.0, image_width=200, image_height=100)
    assert clipped is not None
    assert clipped.x1 == 0.0
    assert clipped.y1 == 0.0
    assert clipped.x2 == 200.0
    assert clipped.y2 == 100.0


def test_clip_bbox_rejects_zero_or_inverted_box():
    assert clip_bbox_xyxy(50.0, 50.0, 50.0, 90.0, 200, 200) is None
    assert clip_bbox_xyxy(80.0, 10.0, 40.0, 50.0, 200, 200) is None
    assert clip_bbox_xyxy(250.0, 10.0, 300.0, 50.0, 200, 200) is None


def test_extract_crop_valid_and_small_rejection():
    img = np.zeros((200, 200, 3), dtype=np.uint8)
    valid_box = BoundingBox(10.0, 10.0, 60.0, 80.0)
    crop = extract_crop(img, valid_box, index=0, padding=0.0, min_size=16)
    assert crop.valid is True
    assert crop.width == 50
    assert crop.height == 70
    assert crop.crop_image is not None

    tiny_box = BoundingBox(10.0, 10.0, 18.0, 20.0)
    tiny_crop = extract_crop(img, tiny_box, index=1, padding=0.0, min_size=16)
    assert tiny_crop.valid is False
    assert "too small" in (tiny_crop.rejection_reason or "").lower()
