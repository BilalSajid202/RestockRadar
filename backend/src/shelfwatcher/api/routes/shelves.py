import os
import tempfile
from typing import Any, Dict, List

import cv2
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher.api.deps import (
    ALL_ROLES,
    INGEST_ROLES,
    get_shelf_for_user,
    store_shelf_ids,
)
from src.shelfwatcher.api.serializers import detection_dict, snapshot_dict
from src.shelfwatcher.auth.security import require_roles
from src.shelfwatcher.config import BACKEND_DIR, settings
from src.shelfwatcher.db.models import (
    Camera,
    Shelf,
    ShelfSnapshot,
    ShelfZone,
    User,
)
from src.shelfwatcher.db.models import (
    Detection as DBDetection,
)
from src.shelfwatcher.db.session import get_db
from src.shelfwatcher.ingestion.pipeline import (
    process_frame_source,
    process_image_for_shelf,
)
from src.shelfwatcher.ingestion.upload import (
    UploadValidationError,
    decode_image_upload,
    validate_video_upload,
)
from src.shelfwatcher.ingestion.video import VideoSource

router = APIRouter(prefix="/shelves", tags=["Shelves"])

SAMPLE_SOURCES = [
    ("trained/shelf_demo_annotated.jpg",
     "Kaggle demo shelf photo (already has drawn boxes; illustration only, not a clean benchmark)"),
]


def _sample_catalog() -> Dict[str, Dict[str, str]]:
    catalog: Dict[str, Dict[str, str]] = {}
    for rel, label in SAMPLE_SOURCES:
        if os.path.exists(os.path.join(BACKEND_DIR, rel)):
            catalog[os.path.basename(rel)] = {"path": rel, "label": label, "data_origin": "local_test"}
    samples_dir = os.path.join(BACKEND_DIR, "data", "samples")
    if os.path.isdir(samples_dir):
        for fname in sorted(os.listdir(samples_dir)):
            if fname.lower().endswith((".jpg", ".jpeg", ".png")):
                catalog[fname] = {"path": f"data/samples/{fname}", "label": f"Sample: {fname}", "data_origin": "local_test"}
    replay_dir = settings.resolve_path(settings.replay_dir)
    if os.path.isdir(replay_dir):
        for fname in sorted(f for f in os.listdir(replay_dir) if f.lower().endswith((".jpg", ".jpeg", ".png")))[:2]:
            catalog[fname] = {
                "path": os.path.relpath(os.path.join(replay_dir, fname), BACKEND_DIR).replace("\\", "/"),
                "label": f"Replay frame {fname} (edited demo photo)",
                "data_origin": "local_test",
            }
    return catalog


def _shelf_summary(db: Session, s: Shelf) -> Dict[str, Any]:
    snap = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == s.shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .first()
    )
    cam = db.query(Camera).filter(Camera.camera_id == s.camera_id).first()
    return {
        "shelf_id": s.shelf_id,
        "camera_id": s.camera_id,
        "source_name": cam.name if cam else None,
        "source_type": cam.source_type if cam else None,
        "name": s.name,
        "location_label": s.location_label,
        "aisle": s.aisle,
        "level": s.level,
        "zone_count": db.query(ShelfZone).filter(ShelfZone.shelf_id == s.shelf_id).count(),
        "latest_snapshot_id": snap.snapshot_id if snap else None,
        "total_detected": snap.total_detected if snap else 0,
        "total_classified": snap.total_classified if snap else 0,
        "unknown_count": snap.unknown_count if snap else 0,
        "visible_counts": (snap.counts_json or {}) if snap else {},
        "detector_version": snap.detector_version if snap else None,
        "classifier_version": snap.classifier_version if snap else None,
        "data_origin": snap.data_origin if snap else None,
        "last_updated": snap.captured_at.isoformat() if snap and snap.captured_at else None,
    }


@router.get("")
def list_shelves(current_user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    """List monitored shelves in the user's store with their latest visible-count snapshot."""
    ids = store_shelf_ids(db, current_user)
    shelves = db.query(Shelf).filter(Shelf.shelf_id.in_(ids)).order_by(Shelf.shelf_id).all() if ids else []
    return [_shelf_summary(db, s) for s in shelves]


@router.get("/samples/list")
def list_sample_images(current_user: User = Depends(require_roles(*ALL_ROLES))):
    """Sample images that can be analyzed server-side with one click (no filesystem paths exposed)."""
    return [{"sample_id": k, "name": v["label"]} for k, v in _sample_catalog().items()]


@router.get("/{shelf_id}/state")
def get_shelf_state(
    shelf_id: int,
    snapshot_id: int | None = None,
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    """Shelf configuration, a snapshot (latest by default), and that snapshot's detections."""
    shelf = get_shelf_for_user(db, shelf_id, current_user)
    q = db.query(ShelfSnapshot).filter(ShelfSnapshot.shelf_id == shelf_id)
    snap = (
        q.filter(ShelfSnapshot.snapshot_id == snapshot_id).first()
        if snapshot_id is not None
        else q.order_by(desc(ShelfSnapshot.snapshot_id)).first()
    )
    if snapshot_id is not None and snap is None:
        raise HTTPException(status_code=404, detail="Snapshot not found for this shelf")

    detections: List[Dict[str, Any]] = []
    if snap and snap.frame_id:
        dets = (
            db.query(DBDetection)
            .filter(DBDetection.frame_id == snap.frame_id, DBDetection.shelf_id == shelf_id)
            .order_by(DBDetection.detection_id)
            .all()
        )
        detections = [{**detection_dict(d), "index": i} for i, d in enumerate(dets)]

    zones = db.query(ShelfZone).filter(ShelfZone.shelf_id == shelf_id).order_by(ShelfZone.zone_id).all()
    return {
        **_shelf_summary(db, shelf),
        "roi_polygon": shelf.roi_polygon,
        "zones": [{"zone_id": z.zone_id, "name": z.name, "polygon": z.polygon_json, "normalized": z.normalized}
                  for z in zones],
        "latest_snapshot": snapshot_dict(snap) if snap else None,
        "detections": detections,
    }


@router.get("/{shelf_id}/history")
def get_shelf_history(
    shelf_id: int,
    limit: int = Query(default=50, ge=1, le=500),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    """Chronological snapshot history for visible-count charts."""
    get_shelf_for_user(db, shelf_id, current_user)
    snaps = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .limit(limit)
        .all()
    )
    snaps.reverse()
    return [snapshot_dict(s, include_occupancy=True) for s in snaps]


def analyze_image_bytes(shelf: Shelf, contents: bytes, filename: str | None, db: Session) -> Dict[str, Any]:
    try:
        img = decode_image_upload(contents, filename)
    except UploadValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    result = process_image_for_shelf(shelf=shelf, image=img, db=db, source_type="upload",
                                     filename=filename, data_origin="local_test")
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail={
            "message": f"Frame rejected by quality gate: {result.get('reason')}",
            "frame_id": result.get("frame_id"),
            "quality": result.get("quality"),
        })
    return result


def analyze_video_bytes(shelf: Shelf, contents: bytes, filename: str | None, max_frames: int, db: Session):
    try:
        suffix = validate_video_upload(contents, filename)
    except UploadValidationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(contents)
            tmp_path = tmp.name
        source = VideoSource(video_path=tmp_path, camera_id=shelf.camera_id)
        try:
            source.open()
        except (RuntimeError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        out = process_frame_source(
            camera_id=shelf.camera_id, source=source, db=db,
            max_frames=max(1, min(max_frames, settings.max_video_frames)),
        )
        frames = [f for f in out["frames"] if f.get("shelf_id") == shelf.shelf_id]
        return {
            "ok": bool(frames),
            "shelf_id": shelf.shelf_id,
            "frames_read": out["frames_read"],
            "frames_processed": sum(1 for f in frames if f.get("ok")),
            "frames_rejected": sum(1 for f in frames if not f.get("ok")),
            "results": frames,
            "errors": out["errors"],
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


@router.post("/{shelf_id}/upload")
async def upload_and_analyze_shelf(
    shelf_id: int,
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Run detector -> crops -> classifier -> UNKNOWN gating -> visible counts on one uploaded image."""
    shelf = get_shelf_for_user(db, shelf_id, current_user)
    contents = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    return analyze_image_bytes(shelf, contents, file.filename, db)


@router.post("/{shelf_id}/upload-video")
async def upload_and_analyze_video(
    shelf_id: int,
    file: UploadFile = File(...),
    max_frames: int = Query(default=10, ge=1, le=100),
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Sample a video every FRAME_SAMPLE_INTERVAL_SECONDS and analyze each sampled frame."""
    shelf = get_shelf_for_user(db, shelf_id, current_user)
    contents = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    return analyze_video_bytes(shelf, contents, file.filename, max_frames, db)


@router.post("/{shelf_id}/samples/{sample_id}/analyze")
def analyze_sample(
    shelf_id: int,
    sample_id: str,
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Analyze one of the bundled sample images for this shelf."""
    shelf = get_shelf_for_user(db, shelf_id, current_user)
    entry = _sample_catalog().get(sample_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Unknown sample")
    img = cv2.imread(os.path.join(BACKEND_DIR, entry["path"]))
    if img is None:
        raise HTTPException(status_code=500, detail="Sample image could not be read")
    result = process_image_for_shelf(shelf=shelf, image=img, db=db, source_type="upload",
                                     filename=sample_id, data_origin=entry["data_origin"])
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=f"Frame rejected by quality gate: {result.get('reason')}")
    return result
