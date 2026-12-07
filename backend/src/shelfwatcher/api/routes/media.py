"""
Authenticated media access (PROJECT_CONTEXT Section 15.3): raw frames, annotated snapshots and
per-detection crops are served by record ID only, after store-access checks. Disk paths are
resolved server-side and confined to the backend data directory and the configured output folders.
"""
import os

import cv2
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from src.shelfwatcher.api.deps import (
    ALL_ROLES,
    get_snapshot_for_user,
    store_shelf_ids,
    user_store_id,
)
from src.shelfwatcher.auth.security import require_roles
from src.shelfwatcher.config import BACKEND_DIR, settings
from src.shelfwatcher.db.models import Camera, Detection, Frame, User
from src.shelfwatcher.db.session import get_db

router = APIRouter(prefix="/media", tags=["Media"])

DATA_ROOT = os.path.realpath(os.path.join(BACKEND_DIR, "data"))
TRAINED_ROOT = os.path.realpath(os.path.join(BACKEND_DIR, "trained"))
CACHE_HEADERS = {"Cache-Control": "private, max-age=3600"}


def _allowed_roots() -> list:
    """backend/data, backend/trained, and wherever RAW/ANNOTATED/CROPS_OUTPUT_DIR point."""
    roots = [DATA_ROOT, TRAINED_ROOT]
    for d in (settings.raw_output_dir, settings.annotated_output_dir, settings.crops_output_dir):
        roots.append(os.path.realpath(settings.resolve_path(d)))
    return roots


def _safe_path(rel_path: str) -> str:
    full = os.path.realpath(os.path.join(BACKEND_DIR, rel_path))
    if not any(os.path.normcase(full).startswith(os.path.normcase(root) + os.sep) for root in _allowed_roots()):
        raise HTTPException(status_code=404, detail="Media not available")
    if not os.path.isfile(full):
        raise HTTPException(status_code=404, detail="Media file missing (retention policy or moved)")
    return full


def _frame_for_user(db: Session, frame_id: int, user: User) -> Frame:
    frame = db.query(Frame).filter(Frame.frame_id == frame_id).first()
    if frame is None:
        raise HTTPException(status_code=404, detail="Frame not found")
    cam = db.query(Camera).filter(Camera.camera_id == frame.camera_id).first()
    if cam is None or cam.store_id != user_store_id(user):
        raise HTTPException(status_code=404, detail="Frame not found")
    return frame


@router.get("/frames/{frame_id}")
def get_raw_frame(frame_id: int, current_user: User = Depends(require_roles(*ALL_ROLES)),
                  db: Session = Depends(get_db)):
    frame = _frame_for_user(db, frame_id, current_user)
    return FileResponse(_safe_path(frame.path), media_type="image/jpeg", headers=CACHE_HEADERS)


@router.get("/snapshots/{snapshot_id}/annotated")
def get_annotated_snapshot(snapshot_id: int, current_user: User = Depends(require_roles(*ALL_ROLES)),
                           db: Session = Depends(get_db)):
    snap = get_snapshot_for_user(db, snapshot_id, current_user)
    if not snap.annotated_path:
        raise HTTPException(status_code=404, detail="No annotated image for this snapshot")
    return FileResponse(_safe_path(snap.annotated_path), media_type="image/jpeg", headers=CACHE_HEADERS)


@router.get("/detections/{detection_id}/crop")
def get_detection_crop(detection_id: int, current_user: User = Depends(require_roles(*ALL_ROLES)),
                       db: Session = Depends(get_db)):
    """Re-crop a detection from its stored raw frame so reviewers can inspect what the classifier saw."""
    det = db.query(Detection).filter(Detection.detection_id == detection_id).first()
    if det is None or det.shelf_id not in store_shelf_ids(db, current_user):
        raise HTTPException(status_code=404, detail="Detection not found")
    frame = _frame_for_user(db, det.frame_id, current_user)
    image = cv2.imread(_safe_path(frame.path))
    if image is None:
        raise HTTPException(status_code=404, detail="Source frame unreadable")
    h, w = image.shape[:2]
    x1, y1, x2, y2 = [int(round(v)) for v in det.bbox]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    if x2 <= x1 or y2 <= y1:
        raise HTTPException(status_code=422, detail="Detection box is empty after clipping")
    ok, buf = cv2.imencode(".jpg", image[y1:y2, x1:x2])
    if not ok:
        raise HTTPException(status_code=500, detail="Crop encoding failed")
    return Response(content=buf.tobytes(), media_type="image/jpeg", headers=CACHE_HEADERS)
