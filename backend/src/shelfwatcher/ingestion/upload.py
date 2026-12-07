"""Validation and decoding for uploaded images and videos (PROJECT_CONTEXT Sections 9.2 and 15)."""
import os
from typing import Optional

import cv2
import numpy as np

from src.shelfwatcher import clock
from src.shelfwatcher.config import settings
from src.shelfwatcher.ingestion.base import Frame, FrameSource, normalize_frame

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
MIN_IMAGE_SIDE = 32


class UploadValidationError(ValueError):
    """Raised when an uploaded file is rejected. `status_code` maps to the HTTP response."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _sniff_image(data: bytes) -> Optional[str]:
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:2] == b"BM":
        return "bmp"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def _sniff_video(data: bytes) -> bool:
    return (
        data[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free")  # MP4 / MOV
        or data[:4] == b"\x1a\x45\xdf\xa3"  # Matroska / WebM
        or (data[:4] == b"RIFF" and data[8:12] == b"AVI ")
    )


def check_size(data: bytes) -> None:
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(data) == 0:
        raise UploadValidationError("Uploaded file is empty.")
    if len(data) > max_bytes:
        raise UploadValidationError(f"File exceeds the {settings.max_upload_mb} MB upload limit.", status_code=413)


def decode_image_upload(data: bytes, filename: Optional[str] = None) -> np.ndarray:
    """Validate size, extension, and magic bytes, then decode to a BGR uint8 image."""
    check_size(data)
    ext = os.path.splitext(filename or "")[1].lower()
    if ext and ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise UploadValidationError(f"Unsupported image extension '{ext}'.", status_code=415)
    if _sniff_image(data) is None:
        raise UploadValidationError("File content is not a supported image (JPEG, PNG, BMP, WebP).", status_code=415)

    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    img = normalize_frame(img)
    if img is None:
        raise UploadValidationError("Image could not be decoded (corrupt or unsupported color channels).")
    h, w = img.shape[:2]
    if min(h, w) < MIN_IMAGE_SIDE:
        raise UploadValidationError(f"Image is too small ({w}x{h}); minimum side is {MIN_IMAGE_SIDE}px.")
    return img


def validate_video_upload(data: bytes, filename: Optional[str] = None) -> str:
    """Validate a video upload and return the file suffix to use for the temporary file."""
    check_size(data)
    ext = os.path.splitext(filename or "")[1].lower() or ".mp4"
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise UploadValidationError(f"Unsupported video extension '{ext}'.", status_code=415)
    if not _sniff_video(data):
        raise UploadValidationError("File content is not a supported video container.", status_code=415)
    return ext


class UploadSource(FrameSource):
    """Single-frame source wrapping an already decoded upload."""

    source_type = "upload"

    def __init__(self, image: np.ndarray, camera_id: int = 1, filename: Optional[str] = None):
        super().__init__()
        self._frame: Optional[Frame] = Frame(
            camera_id=camera_id, captured_at=clock.now(), image=image, source="upload", filename=filename
        )

    def read(self) -> Optional[Frame]:
        frame, self._frame = self._frame, None
        return frame
