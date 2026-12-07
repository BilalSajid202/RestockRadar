import logging
from typing import List, Optional

import numpy as np

from src.shelfwatcher.config import settings
from src.shelfwatcher.vision.schemas import BoundingBox, CropItem, DetectorBox

logger = logging.getLogger(__name__)


def clip_bbox_xyxy(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    image_width: int,
    image_height: int,
) -> Optional[BoundingBox]:
    """Clip pixel coordinates to image boundaries and reject zero/negative-area boxes."""
    if image_width <= 0 or image_height <= 0:
        return None

    cx1 = max(0.0, min(float(image_width), float(x1)))
    cy1 = max(0.0, min(float(image_height), float(y1)))
    cx2 = max(0.0, min(float(image_width), float(x2)))
    cy2 = max(0.0, min(float(image_height), float(y2)))

    if cx2 <= cx1 or cy2 <= cy1:
        return None

    return BoundingBox(x1=cx1, y1=cy1, x2=cx2, y2=cy2)


def extract_crop(
    image: np.ndarray,
    bbox: BoundingBox,
    index: int = 0,
    padding: Optional[float] = None,
    min_size: Optional[int] = None,
) -> CropItem:
    """
    Safely slice a product crop from the original image.
    Applies optional fractional padding, clips to image bounds,
    and rejects zero-area or excessively small crops.
    """
    if image is None or image.size == 0:
        return CropItem(
            index=index,
            bbox=bbox,
            bbox_norm=(0.0, 0.0, 0.0, 0.0),
            crop_image=None,
            valid=False,
            width=0,
            height=0,
            rejection_reason="Empty source image",
        )

    img_h, img_w = image.shape[:2]
    pad_frac = settings.crop_padding if padding is None else max(0.0, padding)
    min_px = settings.min_crop_size if min_size is None else max(1, min_size)

    bw = bbox.width
    bh = bbox.height
    pad_x = bw * pad_frac
    pad_y = bh * pad_frac

    ix1 = max(0, int(round(bbox.x1 - pad_x)))
    iy1 = max(0, int(round(bbox.y1 - pad_y)))
    ix2 = min(img_w, int(round(bbox.x2 + pad_x)))
    iy2 = min(img_h, int(round(bbox.y2 + pad_y)))

    crop_w = ix2 - ix1
    crop_h = iy2 - iy1
    bbox_norm = bbox.to_normalized(img_w, img_h)

    if crop_w <= 0 or crop_h <= 0:
        return CropItem(
            index=index,
            bbox=bbox,
            bbox_norm=bbox_norm,
            crop_image=None,
            valid=False,
            width=0,
            height=0,
            rejection_reason="Zero-area bounding box after clipping",
        )

    if crop_w < min_px or crop_h < min_px:
        return CropItem(
            index=index,
            bbox=bbox,
            bbox_norm=bbox_norm,
            crop_image=None,
            valid=False,
            width=crop_w,
            height=crop_h,
            rejection_reason=f"Crop too small ({crop_w}x{crop_h} < {min_px}px)",
        )

    crop_slice = image[iy1:iy2, ix1:ix2].copy()
    return CropItem(
        index=index,
        bbox=bbox,
        bbox_norm=bbox_norm,
        crop_image=crop_slice,
        valid=True,
        width=crop_w,
        height=crop_h,
        rejection_reason=None,
    )


def extract_crops(
    image: np.ndarray,
    detections: List[DetectorBox],
    padding: Optional[float] = None,
    min_size: Optional[int] = None,
) -> List[CropItem]:
    """Extract and validate crops for all detector boxes in a frame."""
    return [
        extract_crop(
            image=image,
            bbox=det.bbox,
            index=idx,
            padding=padding,
            min_size=min_size,
        )
        for idx, det in enumerate(detections)
    ]
