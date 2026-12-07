"""Folder replay: serves a directory of stored frames in stable filename order as a camera feed."""
import glob
import logging
import os
import re
import threading
from datetime import datetime, timezone
from typing import Dict, List, Optional

import cv2

from src.shelfwatcher import clock
from src.shelfwatcher.ingestion.base import Frame, FrameSource, normalize_frame

logger = logging.getLogger(__name__)

_TS_PATTERN = re.compile(r"(\d{8})[_T-]?(\d{6})")
IMAGE_PATTERNS = ("*.jpg", "*.jpeg", "*.png", "*.bmp")


def parse_timestamp_from_name(filename: str) -> Optional[datetime]:
    """Extract a UTC timestamp from names like '20261008_080000.jpg' or 'cam1_20261008T080000Z.jpg'."""
    m = _TS_PATTERN.search(os.path.basename(filename))
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


class ReplaySource(FrameSource):
    """
    Serves images from a folder in sorted filename order. Timestamps come from the filename
    when present, otherwise from the application clock. Unreadable files are recorded in
    `failures` and skipped so a corrupt frame never stops the replay.
    """

    source_type = "replay"

    def __init__(self, folder_path: str, camera_id: int = 1, loop: bool = False):
        super().__init__()
        self.folder_path = folder_path
        self.camera_id = camera_id
        self.loop = loop
        self.current_index = 0
        self.image_files: List[str] = []
        self.refresh()

    def refresh(self) -> None:
        files: List[str] = []
        if os.path.isdir(self.folder_path):
            for pat in IMAGE_PATTERNS:
                files.extend(glob.glob(os.path.join(self.folder_path, pat)))
        self.image_files = sorted(set(files))

    @property
    def total(self) -> int:
        return len(self.image_files)

    def reset(self) -> None:
        self.current_index = 0
        self.failures.clear()

    def read(self) -> Optional[Frame]:
        attempts = 0
        while attempts <= len(self.image_files):
            if not self.image_files:
                return None
            if self.current_index >= len(self.image_files):
                if not self.loop:
                    return None
                self.current_index = 0
            filepath = self.image_files[self.current_index]
            self.current_index += 1
            attempts += 1

            image = normalize_frame(cv2.imread(filepath, cv2.IMREAD_UNCHANGED))
            if image is None:
                logger.warning("Replay frame unreadable, skipping: %s", filepath)
                self.record_failure(os.path.basename(filepath), "unreadable or corrupt image")
                continue

            filename = os.path.basename(filepath)
            return Frame(
                camera_id=self.camera_id,
                captured_at=parse_timestamp_from_name(filename) or clock.now(),
                image=image,
                source="replay",
                filename=filename,
            )
        return None


class ReplayRegistry:
    """Keeps one replay cursor per camera so successive steps advance through the folder."""

    def __init__(self) -> None:
        self._sources: Dict[int, ReplaySource] = {}
        self._lock = threading.Lock()

    def get(self, camera_id: int, folder_path: str, loop: bool = True) -> ReplaySource:
        with self._lock:
            src = self._sources.get(camera_id)
            if src is None or os.path.abspath(src.folder_path) != os.path.abspath(folder_path):
                src = ReplaySource(folder_path=folder_path, camera_id=camera_id, loop=loop)
                self._sources[camera_id] = src
            return src

    def reset(self, camera_id: Optional[int] = None) -> None:
        with self._lock:
            if camera_id is None:
                for src in self._sources.values():
                    src.reset()
            elif camera_id in self._sources:
                self._sources[camera_id].reset()


replay_registry = ReplayRegistry()
