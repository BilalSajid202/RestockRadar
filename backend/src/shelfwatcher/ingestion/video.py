"""Video file source that samples frames at a fixed time interval."""
import logging
import os
from datetime import timedelta
from typing import Optional

import cv2

from src.shelfwatcher import clock
from src.shelfwatcher.config import settings
from src.shelfwatcher.ingestion.base import Frame, FrameSource, normalize_frame

logger = logging.getLogger(__name__)


class VideoSource(FrameSource):
    """
    Reads frames from a video file every `sample_interval_seconds`. A frame that fails to
    decode in the middle of the file is recorded in `failures` and skipped; reading stops
    only at the end of the video.
    """

    source_type = "video"

    def __init__(
        self,
        video_path: str,
        camera_id: int = 1,
        sample_interval_seconds: Optional[float] = None,
    ):
        super().__init__()
        self.video_path = video_path
        self.camera_id = camera_id
        self.sample_interval_seconds = (
            settings.frame_sample_interval_seconds
            if sample_interval_seconds is None
            else max(0.1, float(sample_interval_seconds))
        )
        self._cap: Optional[cv2.VideoCapture] = None
        self._fps: float = 30.0
        self._frame_count: int = 0
        self._frame_step: int = 30
        self._current_frame_idx: int = 0
        self._start_time = clock.now()

    def open(self) -> None:
        if self._cap is not None:
            return
        if not os.path.exists(self.video_path):
            raise FileNotFoundError(f"Video file not found: {self.video_path}")
        self._cap = cv2.VideoCapture(self.video_path)
        if not self._cap.isOpened():
            self._cap = None
            raise RuntimeError("Could not open video file (unsupported codec or corrupt container).")
        fps = self._cap.get(cv2.CAP_PROP_FPS)
        self._fps = fps if fps and fps > 0 else 30.0
        self._frame_count = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self._frame_step = max(1, int(round(self._fps * self.sample_interval_seconds)))
        self._current_frame_idx = 0

    def read(self) -> Optional[Frame]:
        self.open()
        assert self._cap is not None
        while True:
            if self._frame_count and self._current_frame_idx >= self._frame_count:
                return None
            idx = self._current_frame_idx
            self._current_frame_idx += self._frame_step
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, img = self._cap.read()
            image = normalize_frame(img) if ok else None
            if image is None:
                if not self._frame_count:
                    return None  # unknown length: treat the first failed read as end of stream
                logger.warning("Video frame %d could not be decoded; skipping", idx)
                self.record_failure(f"frame {idx}", "decode failure")
                continue
            return Frame(
                camera_id=self.camera_id,
                captured_at=self._start_time + timedelta(seconds=idx / self._fps),
                image=image,
                source="video",
                filename=f"{os.path.basename(self.video_path)}#f{idx}",
            )

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
