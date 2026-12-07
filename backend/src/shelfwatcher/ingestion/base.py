"""
Frame source interface (PROJECT_CONTEXT Section 9.2).

Every input (upload, video file, folder replay, local camera) produces `Frame` objects
through the same `open() / read() / close()` contract so they all feed one pipeline.
Frames are BGR uint8 arrays with a UTC timestamp, a source type, and a stable frame label.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, List, Optional

import numpy as np


@dataclass
class Frame:
    camera_id: int
    captured_at: datetime  # UTC
    image: np.ndarray      # BGR uint8, shape (H, W, 3)
    source: str            # upload | video | replay | camera
    filename: Optional[str] = None


@dataclass
class FrameReadFailure:
    """A frame that could not be decoded. Recorded instead of silently skipped."""

    source: str
    label: str
    reason: str


class FrameSource(ABC):
    """Abstract frame source. A failed frame read must never crash a replay loop."""

    source_type: str = "unknown"

    def __init__(self) -> None:
        self.failures: List[FrameReadFailure] = []

    def open(self) -> None:
        """Acquire underlying resources. Called automatically by `read()` when needed."""

    @abstractmethod
    def read(self) -> Optional[Frame]:
        """Return the next frame, or None when the source is exhausted or unavailable."""

    def close(self) -> None:
        """Release underlying resources."""

    def iter_frames(self, max_frames: Optional[int] = None) -> Iterator[Frame]:
        """Yield frames until the source is exhausted or `max_frames` is reached, then close."""
        count = 0
        try:
            while max_frames is None or count < max_frames:
                frame = self.read()
                if frame is None:
                    break
                yield frame
                count += 1
        finally:
            self.close()

    def record_failure(self, label: str, reason: str) -> None:
        self.failures.append(FrameReadFailure(source=self.source_type, label=label, reason=reason))

    def __enter__(self) -> "FrameSource":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def normalize_frame(image: Optional[np.ndarray]) -> Optional[np.ndarray]:
    """
    Convert a decoded image to the documented BGR uint8 3-channel layout.
    Grayscale and BGRA inputs are converted; anything else returns None.
    """
    if image is None or not hasattr(image, "ndim") or image.size == 0:
        return None
    import cv2

    if image.dtype != np.uint8:
        image = np.clip(image, 0, 255).astype(np.uint8)
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.ndim == 3 and image.shape[2] == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    if image.ndim == 3 and image.shape[2] == 3:
        return image
    return None
