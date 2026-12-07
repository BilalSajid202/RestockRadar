from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.api.deps import (
    ALERT_ROLES,
    ALL_ROLES,
    INGEST_ROLES,
    as_utc,
    get_camera_for_user,
    get_shelf_for_user,
    get_snapshot_for_user,
    store_shelf_ids,
    user_store_id,
)
from src.shelfwatcher.api.routes.shelves import analyze_image_bytes, analyze_video_bytes
from src.shelfwatcher.api.serializers import (
    alert_dict,
    detection_dict,
    event_dict,
    frame_dict,
    snapshot_dict,
)
from src.shelfwatcher.auth.security import require_roles
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.models import (
    SKU,
    Alert,
    Camera,
    Detection,
    Frame,
    ModelRegistryEntry,
    Shelf,
    ShelfEvent,
    ShelfSnapshot,
    ShelfZone,
    User,
)
from src.shelfwatcher.db.session import get_db
from src.shelfwatcher.ingestion.camera import CameraSource, parse_camera_device
from src.shelfwatcher.ingestion.pipeline import (
    get_runtime_thresholds,
    process_frame_source,
)
from src.shelfwatcher.models.registry import registry_report
from src.shelfwatcher.services.audit_service import record_audit_event

router = APIRouter(tags=["Monitoring"])

EVENT_TYPES = {"possible_addition", "possible_removal", "count_changed", "zone_empty",
               "unknown_detected", "low_quality_frame"}


# ---------------------------------------------------------------- models & catalog
@router.get("/models")
def get_models(current_user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    """Active detector/classifier provenance, live checksum verification, and runtime thresholds."""
    thresholds = get_runtime_thresholds(db)
    report = registry_report()
    entries = db.query(ModelRegistryEntry).order_by(ModelRegistryEntry.id).all()
    return {
        "active": {
            "detector_version": settings.detector_model_version,
            "classifier_version": settings.classifier_model_version,
            "detector_confidence": thresholds.detector_confidence,
            "sku_confidence": thresholds.sku_confidence,
            "detector_image_size": settings.detector_image_size,
            "classifier_image_size": settings.classifier_image_size,
            "inference_device": settings.inference_device,
            "supported_sku_count": report["classifier"].get("supported_sku_count", 0),
            "tracking_enabled": False,
        },
        "registry": report,
        "registered": [
            {
                "model_id": e.model_id,
                "model_type": e.model_type,
                "version": e.version,
                "checksum": e.checksum,
                "dataset_info": e.dataset_info,
                "metrics": e.metrics_json,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in entries
        ],
    }


@router.get("/skus")
def list_skus(current_user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    """Supported SKU catalog (the classifier's class set). Products outside it are reported as UNKNOWN."""
    return [
        {"sku_id": s.sku_id, "class_name": s.class_name, "name_en": s.name_en, "brand": s.brand,
         "variant": s.variant, "pack_size": s.pack_size}
        for s in db.query(SKU).filter(SKU.is_active.is_(True)).order_by(SKU.sku_id).all()
    ]


# ---------------------------------------------------------------- sources, zones
@router.get("/sources")
def list_sources(current_user: User = Depends(require_roles(*ALL_ROLES)), db: Session = Depends(get_db)):
    cams = db.query(Camera).filter(Camera.store_id == user_store_id(current_user)).order_by(Camera.camera_id).all()
    return [
        {
            "camera_id": c.camera_id,
            "name": c.name,
            "source_type": c.source_type,
            "is_active": c.is_active,
            "status": c.status,
            "last_seen": c.last_seen.isoformat() if c.last_seen else None,
            "shelf_ids": [s.shelf_id for s in db.query(Shelf).filter(Shelf.camera_id == c.camera_id).all()],
        }
        for c in cams
    ]


@router.post("/sources/{camera_id}/capture")
def capture_from_local_camera(
    camera_id: int,
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Grab one frame from a locally attached camera source and analyze it for its shelves."""
    camera = get_camera_for_user(db, camera_id, current_user)
    if camera.source_type != "camera":
        raise HTTPException(status_code=400, detail="Source is not a local camera; use upload or replay instead.")
    if not camera.is_active:
        raise HTTPException(status_code=409, detail="Camera source is inactive.")
    source = CameraSource(device=parse_camera_device(camera.url_enc, settings.local_camera_index),
                          camera_id=camera.camera_id)
    try:
        source.open()
    except RuntimeError as exc:
        camera.status = "UNAVAILABLE"
        db.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    camera.status = "ACTIVE"
    return process_frame_source(camera_id=camera.camera_id, source=source, db=db, max_frames=1)


@router.get("/zones")
def list_zones(
    shelf_id: Optional[int] = None,
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    ids = [shelf_id] if shelf_id is not None else store_shelf_ids(db, current_user)
    if shelf_id is not None:
        get_shelf_for_user(db, shelf_id, current_user)
    zones = db.query(ShelfZone).filter(ShelfZone.shelf_id.in_(ids)).order_by(ShelfZone.zone_id).all() if ids else []
    return [{"zone_id": z.zone_id, "shelf_id": z.shelf_id, "name": z.name, "polygon": z.polygon_json,
             "normalized": z.normalized} for z in zones]


# ---------------------------------------------------------------- ingestion aliases (Section 9.14)
@router.post("/frames")
async def submit_frame(
    shelf_id: int = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Upload an image for analysis against a shelf."""
    shelf = get_shelf_for_user(db, shelf_id, current_user)
    contents = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    return analyze_image_bytes(shelf, contents, file.filename, db)


@router.post("/videos")
async def submit_video(
    shelf_id: int = Form(...),
    max_frames: int = Form(default=10),
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles(*INGEST_ROLES)),
    db: Session = Depends(get_db),
):
    """Submit a video; sampled frames are analyzed against a shelf."""
    shelf = get_shelf_for_user(db, shelf_id, current_user)
    contents = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    return analyze_video_bytes(shelf, contents, file.filename, max_frames, db)


@router.get("/frames")
def list_frames(
    shelf_id: Optional[int] = None,
    valid: Optional[bool] = None,
    limit: int = Query(default=50, ge=1, le=500),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    cams = [c.camera_id for c in db.query(Camera).filter(Camera.store_id == user_store_id(current_user)).all()]
    if shelf_id is not None:
        cams = [get_shelf_for_user(db, shelf_id, current_user).camera_id]
    q = db.query(Frame).filter(Frame.camera_id.in_(cams)) if cams else db.query(Frame).filter(False)
    if valid is not None:
        q = q.filter(Frame.valid_flag.is_(valid))
    return [frame_dict(f) for f in q.order_by(desc(Frame.frame_id)).limit(limit).all()]


# ---------------------------------------------------------------- snapshots
def _snapshot_query(db: Session, user: User, shelf_id: Optional[int], source_type: Optional[str],
                    start: Optional[datetime], end: Optional[datetime]):
    ids = store_shelf_ids(db, user)
    if shelf_id is not None:
        get_shelf_for_user(db, shelf_id, user)
        ids = [shelf_id]
    q = db.query(ShelfSnapshot).filter(ShelfSnapshot.shelf_id.in_(ids or [-1]))
    if source_type:
        q = q.filter(ShelfSnapshot.source_type == source_type)
    if start:
        q = q.filter(ShelfSnapshot.captured_at >= as_utc(start))
    if end:
        q = q.filter(ShelfSnapshot.captured_at <= as_utc(end))
    return q


@router.get("/snapshots/latest")
def latest_snapshot(
    shelf_id: Optional[int] = None,
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    snap = _snapshot_query(db, current_user, shelf_id, None, None, None).order_by(
        desc(ShelfSnapshot.snapshot_id)).first()
    if snap is None:
        raise HTTPException(status_code=404, detail="No snapshots yet")
    return snapshot_dict(snap)


@router.get("/snapshots")
def list_snapshots(
    shelf_id: Optional[int] = None,
    source_type: Optional[str] = None,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    snaps = _snapshot_query(db, current_user, shelf_id, source_type, start, end).order_by(
        desc(ShelfSnapshot.snapshot_id)).limit(limit).all()
    snaps.reverse()
    return [snapshot_dict(s) for s in snaps]


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(snapshot_id: int, current_user: User = Depends(require_roles(*ALL_ROLES)),
                 db: Session = Depends(get_db)):
    return snapshot_dict(get_snapshot_for_user(db, snapshot_id, current_user))


# ---------------------------------------------------------------- detections review queue
@router.get("/detections")
def list_detections(
    shelf_id: Optional[int] = None,
    snapshot_id: Optional[int] = None,
    unknown_only: bool = False,
    max_confidence: Optional[float] = Query(default=None, ge=0.0, le=1.0),
    sku_class: Optional[str] = None,
    limit: int = Query(default=100, ge=1, le=1000),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    """Per-detection records; `unknown_only` / `max_confidence` form the low-confidence review queue."""
    ids = store_shelf_ids(db, current_user)
    if shelf_id is not None:
        get_shelf_for_user(db, shelf_id, current_user)
        ids = [shelf_id]
    q = db.query(Detection).filter(Detection.shelf_id.in_(ids or [-1]))
    if snapshot_id is not None:
        snap = get_snapshot_for_user(db, snapshot_id, current_user)
        q = q.filter(Detection.frame_id == snap.frame_id)
    if unknown_only:
        q = q.filter(Detection.is_unknown.is_(True))
    if max_confidence is not None:
        q = q.filter(Detection.classifier_confidence <= max_confidence)
    if sku_class:
        q = q.filter(Detection.predicted_class == sku_class)
    return [detection_dict(d) for d in q.order_by(desc(Detection.detection_id)).limit(limit).all()]


# ---------------------------------------------------------------- events & alerts
@router.get("/events")
def list_events(
    shelf_id: Optional[int] = None,
    event_type: Optional[str] = None,
    sku_class: Optional[str] = None,
    zone_id: Optional[int] = None,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    """Neutral comparison events (possible_addition, possible_removal, count_changed, ...)."""
    if event_type and event_type not in EVENT_TYPES:
        raise HTTPException(status_code=400, detail=f"event_type must be one of {sorted(EVENT_TYPES)}")
    ids = store_shelf_ids(db, current_user)
    if shelf_id is not None:
        get_shelf_for_user(db, shelf_id, current_user)
        ids = [shelf_id]
    q = db.query(ShelfEvent).filter(ShelfEvent.shelf_id.in_(ids or [-1]))
    if event_type:
        q = q.filter(ShelfEvent.event_type == event_type)
    if sku_class:
        q = q.filter(ShelfEvent.sku_class == sku_class)
    if zone_id is not None:
        q = q.filter(ShelfEvent.zone_id == zone_id)
    if start:
        q = q.filter(ShelfEvent.occurred_at >= as_utc(start))
    if end:
        q = q.filter(ShelfEvent.occurred_at <= as_utc(end))
    return [event_dict(e) for e in q.order_by(desc(ShelfEvent.event_id)).limit(limit).all()]


@router.get("/alerts")
def list_alerts(
    shelf_id: Optional[int] = None,
    status: Optional[str] = Query(default=None, pattern="^(open|acknowledged|dismissed)$"),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_roles(*ALL_ROLES)),
    db: Session = Depends(get_db),
):
    """Observational alerts with evidence links. Alerts never create orders or contact suppliers."""
    ids = store_shelf_ids(db, current_user)
    if shelf_id is not None:
        get_shelf_for_user(db, shelf_id, current_user)
        ids = [shelf_id]
    q = db.query(Alert).filter(Alert.shelf_id.in_(ids or [-1]))
    if status == "open":
        q = q.filter(Alert.acknowledged.is_(False))
    elif status == "acknowledged":
        q = q.filter(Alert.acknowledged.is_(True), Alert.dismissed.isnot(True))
    elif status == "dismissed":
        q = q.filter(Alert.dismissed.is_(True))
    return [alert_dict(a) for a in q.order_by(desc(Alert.alert_id)).limit(limit).all()]


def _decide_alert(alert_id: int, user: User, db: Session, dismiss: bool):
    alert = db.query(Alert).filter(Alert.alert_id == alert_id).first()
    if alert is None or alert.shelf_id not in store_shelf_ids(db, user):
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.acknowledged = True
    alert.dismissed = bool(dismiss)
    alert.acknowledged_by = user.email
    alert.acknowledged_at = clock.now()
    record_audit_event(
        db=db, action="alert_dismissed" if dismiss else "alert_acknowledged", actor_type="user",
        store_id=user_store_id(user), user_id=user.user_id, resource_type="alert",
        resource_id=str(alert.alert_id), details={"alert_type": alert.alert_type}, commit=False,
    )
    db.commit()
    return alert_dict(alert)


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: int, current_user: User = Depends(require_roles(*ALERT_ROLES)),
                      db: Session = Depends(get_db)):
    return _decide_alert(alert_id, current_user, db, dismiss=False)


@router.post("/alerts/{alert_id}/dismiss")
def dismiss_alert(alert_id: int, current_user: User = Depends(require_roles(*ALERT_ROLES)),
                  db: Session = Depends(get_db)):
    return _decide_alert(alert_id, current_user, db, dismiss=True)
