"""Folder replay: step through stored frames as if they came from a camera (Section 9.2, M6)."""
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from src.shelfwatcher.api.deps import (
    ALL_ROLES,
    INGEST_ROLES,
    get_camera_for_user,
    user_store_id,
)
from src.shelfwatcher.auth.security import require_roles
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.models import Camera, User
from src.shelfwatcher.db.session import get_db
from src.shelfwatcher.ingestion.pipeline import process_frame_source
from src.shelfwatcher.ingestion.replay import replay_registry

router = APIRouter(prefix="/replay", tags=["Replay"])


def _replay_camera(db: Session, user: User, camera_id: Optional[int]) -> Camera:
    if camera_id is not None:
        cam = get_camera_for_user(db, camera_id, user)
    else:
        cam = (
            db.query(Camera)
            .filter(Camera.store_id == user_store_id(user), Camera.source_type == "replay")
            .order_by(Camera.camera_id)
            .first()
        )
        if cam is None:
            raise HTTPException(status_code=404, detail="No replay source configured")
    if cam.source_type != "replay":
        raise HTTPException(status_code=400, detail="Source is not a folder-replay source")
    return cam


def _folder(cam: Camera) -> str:
    return settings.resolve_path(cam.url_enc or settings.replay_dir)


@router.get("/status")
def replay_status(
    camera_id: Optional[int] = None,
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    cam = _replay_camera(db, current_user, camera_id)
    src = replay_registry.get(cam.camera_id, _folder(cam))
    src.refresh()
    return {
        "camera_id": cam.camera_id,
        "source_name": cam.name,
        "total_frames": src.total,
        "next_index": src.current_index,
        "next_frame": os.path.basename(src.image_files[src.current_index])
        if src.current_index < src.total else None,
        "failures": [f.__dict__ for f in src.failures],
        "data_origin": "local_test",
        "note": ("Bundled replay frames are programmatically edited copies of one shelf photo "
                 "(see data/replay/manifest.json), not real store footage."),
    }


@router.post("/step")
def replay_step(
    camera_id: Optional[int] = None,
    frames: int = Query(default=1, ge=1, le=20),
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Process the next `frames` replay frames through the full pipeline for the source's shelves."""
    cam = _replay_camera(db, current_user, camera_id)
    src = replay_registry.get(cam.camera_id, _folder(cam))
    if src.total == 0:
        raise HTTPException(status_code=404, detail="Replay folder is empty")
    failures_before = len(src.failures)
    result = process_frame_source(camera_id=cam.camera_id, source=src, db=db, max_frames=frames)
    # Only report read failures that happened during this step.
    result["errors"] = [e for e in result["errors"] if e.get("stage") != "read"] + [
        {"filename": f.label, "error": f.reason, "stage": "read"} for f in src.failures[failures_before:]
    ]
    result["next_index"] = src.current_index
    result["total_frames"] = src.total
    return result


@router.post("/reset")
def replay_reset(
    camera_id: Optional[int] = None,
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    cam = _replay_camera(db, current_user, camera_id)
    replay_registry.get(cam.camera_id, _folder(cam)).reset()
    return {"camera_id": cam.camera_id, "next_index": 0}
