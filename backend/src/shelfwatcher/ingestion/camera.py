"""Optional local camera source (USB webcam index or a local stream URL readable by OpenCV)."""
from typing import Optional, Union

import cv2

from src.shelfwatcher import clock
from src.shelfwatcher.ingestion.base import Frame, FrameSource, normalize_frame


class CameraSource(FrameSource):
    """
    Reads frames from a locally available camera. No live store camera is assumed; this is
    for a webcam or phone-as-webcam stream on the operator's own machine.
    """

    source_type = "camera"

    def __init__(self, device: Union[int, str] = 0, camera_id: int = 1, warmup_frames: int = 3):
        super().__init__()
        self.device = device
        self.camera_id = camera_id
        self.warmup_frames = max(0, warmup_frames)
        self._cap: Optional[cv2.VideoCapture] = None

    def open(self) -> None:
        if self._cap is not None:
            return
        self._cap = cv2.VideoCapture(self.device)
        if not self._cap.isOpened():
            self._cap = None
            raise RuntimeError(f"Could not open local camera '{self.device}'.")
        for _ in range(self.warmup_frames):  # let auto-exposure settle
            self._cap.read()

    def read(self) -> Optional[Frame]:
        self.open()
        assert self._cap is not None
        ok, img = self._cap.read()
        image = normalize_frame(img) if ok else None
        if image is None:
            self.record_failure(str(self.device), "camera returned no frame")
            return None
        return Frame(
            camera_id=self.camera_id,
            captured_at=clock.now(),
            image=image,
            source="camera",
            filename=f"camera_{self.device}.jpg",
        )

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


def parse_camera_device(value: Optional[str], default_index: int = 0) -> Union[int, str]:
    """A camera source's `url_enc` may hold a device index ('0') or a local stream URL."""
    if value is None or str(value).strip() == "":
        return default_index
    text = str(value).strip()
    return int(text) if text.isdigit() else text
