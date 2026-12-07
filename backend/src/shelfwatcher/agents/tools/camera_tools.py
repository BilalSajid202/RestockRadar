import logging
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

import numpy as np
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.models import (
    Alert,
    Camera,
    ScheduledRecheck,
    Shelf,
    ShelfSnapshot,
)
from src.shelfwatcher.ingestion.camera import CameraSource, parse_camera_device
from src.shelfwatcher.ingestion.pipeline import process_image_for_shelf
from src.shelfwatcher.ingestion.replay import replay_registry

logger = logging.getLogger(__name__)
from src.shelfwatcher.services.analytics_service import compare_shelf_snapshots
from src.shelfwatcher.services.audit_service import record_audit_event


def schedule_camera_recheck(
    db: Session,
    store_id: int,
    shelf_id: int,
    scheduled_for: datetime,
    timezone_name: str = "UTC",
    created_by_user_id: Optional[int] = None,
    dispatch_celery: bool = False,
) -> Dict[str, Any]:
    shelf = (
        db.query(Shelf)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Shelf.shelf_id == shelf_id)
        .first()
    )
    if not shelf:
        raise ValueError(f"Shelf {shelf_id} not found for store {store_id}.")
    camera = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first()
    if not camera or not camera.is_active:
        raise ValueError("Configured camera/source is inactive or unavailable.")

    prev_snap = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .first()
    )

    recheck = ScheduledRecheck(
        store_id=store_id,
        shelf_id=shelf_id,
        camera_id=camera.camera_id,
        scheduled_for=scheduled_for,
        timezone=timezone_name,
        status="scheduled",
        previous_snapshot_id=prev_snap.snapshot_id if prev_snap else None,
        created_by_user_id=created_by_user_id,
        created_at=clock.now(),
    )
    db.add(recheck)
    db.flush()

    if dispatch_celery:
        try:
            from src.shelfwatcher.tasks.camera_tasks import execute_camera_recheck

            async_res = execute_camera_recheck.apply_async(
                args=[recheck.recheck_id],
                eta=scheduled_for,
            )
            recheck.celery_task_id = async_res.id
        except Exception as exc:
            # The beat task `run_due_rechecks` will still pick this recheck up when it is due.
            logger.warning("Celery dispatch failed for recheck %s: %s", recheck.recheck_id, exc)

    record_audit_event(
        db=db,
        action="camera_recheck_scheduled",
        actor_type="agent",
        store_id=store_id,
        user_id=created_by_user_id,
        resource_type="scheduled_recheck",
        resource_id=str(recheck.recheck_id),
        details={"shelf_id": shelf_id, "scheduled_for": scheduled_for.isoformat()},
        commit=False,
    )
    db.commit()
    db.refresh(recheck)

    return {
        "recheck_id": recheck.recheck_id,
        "shelf_id": recheck.shelf_id,
        "camera_id": recheck.camera_id,
        "scheduled_for": recheck.scheduled_for.isoformat(),
        "status": recheck.status,
        "celery_task_id": recheck.celery_task_id,
    }


def _capture_from_configured_source(camera: Camera) -> Optional[np.ndarray]:
    """Capture a fresh frame from a replay folder (advancing its cursor) or a local camera."""
    if camera.source_type == "replay":
        src = replay_registry.get(camera.camera_id, settings.resolve_path(camera.url_enc or settings.replay_dir))
        frame = src.read()
        return frame.image if frame else None
    if camera.source_type == "camera":
        cam = CameraSource(device=parse_camera_device(camera.url_enc, settings.local_camera_index),
                           camera_id=camera.camera_id)
        try:
            frame = cam.read()
            return frame.image if frame else None
        finally:
            cam.close()
    raise RuntimeError(
        f"Source '{camera.name}' is an {camera.source_type} source and cannot be re-captured automatically; "
        "upload a new image instead."
    )


def execute_recheck_by_id(
    db: Session,
    recheck_id: int,
    frame_provider: Optional[Callable[[Camera], Optional[np.ndarray]]] = None,
) -> Dict[str, Any]:
    recheck = db.query(ScheduledRecheck).filter(ScheduledRecheck.recheck_id == recheck_id).first()
    if not recheck:
        raise ValueError(f"ScheduledRecheck {recheck_id} not found.")
    if recheck.status == "completed":
        return {"recheck_id": recheck_id, "status": "completed", "idempotent_replay": True}

    recheck.status = "running"
    db.commit()

    shelf = db.query(Shelf).filter(Shelf.shelf_id == recheck.shelf_id).first()
    camera = db.query(Camera).filter(Camera.camera_id == recheck.camera_id).first()
    if not shelf or not camera or not camera.is_active:
        recheck.status = "failed"
        recheck.error_message = "Camera or shelf unavailable."
        recheck.executed_at = clock.now()
        db.commit()
        return {"recheck_id": recheck_id, "status": "failed", "error": recheck.error_message}

    try:
        provider = frame_provider or _capture_from_configured_source
        image = provider(camera)
        if image is None:
            raise RuntimeError(f"Camera/source '{camera.name}' returned no frame.")

        res = process_image_for_shelf(
            shelf=shelf,
            image=image,
            db=db,
            source_type=camera.source_type or "replay",
            filename=f"recheck_{recheck_id}.jpg",
            data_origin="local_test",
        )
        if not res.get("ok"):
            raise RuntimeError(res.get("reason", "Frame failed quality checks."))

        new_snap_id = res.get("snapshot_id")
        cmp = (
            compare_shelf_snapshots(
                db=db,
                shelf_id=shelf.shelf_id,
                snapshot_a_id=recheck.previous_snapshot_id,
                snapshot_b_id=new_snap_id,
            )
            if recheck.previous_snapshot_id and new_snap_id
            else {"comparable": False, "changes": []}
        )

        recheck.status = "completed"
        recheck.result_snapshot_id = new_snap_id
        recheck.comparison_summary_json = cmp
        recheck.executed_at = clock.now()
        record_audit_event(
            db=db,
            action="camera_recheck_completed",
            actor_type="celery",
            store_id=recheck.store_id,
            resource_type="scheduled_recheck",
            resource_id=str(recheck_id),
            details={"result_snapshot_id": new_snap_id},
            commit=False,
        )
        db.commit()
        return {
            "recheck_id": recheck_id,
            "status": "completed",
            "result_snapshot_id": new_snap_id,
            "comparison": cmp,
        }
    except Exception as exc:
        recheck.status = "failed"
        recheck.error_message = str(exc)
        recheck.executed_at = clock.now()
        db.add(
            Alert(
                shelf_id=recheck.shelf_id,
                alert_type="camera_recheck_failed",
                severity="WARNING",
                message=f"Scheduled camera recheck #{recheck_id} failed: {exc}",
                created_at=clock.now(),
            )
        )
        record_audit_event(
            db=db,
            action="camera_recheck_failed",
            actor_type="celery",
            store_id=recheck.store_id,
            resource_type="scheduled_recheck",
            resource_id=str(recheck_id),
            details={"error": str(exc)},
            commit=False,
        )
        db.commit()
        return {"recheck_id": recheck_id, "status": "failed", "error": str(exc)}


def run_due_rechecks(db: Session, now: Optional[datetime] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """Execute every scheduled recheck whose time has come (called by Celery beat)."""
    now = now or clock.now()
    due = (
        db.query(ScheduledRecheck)
        .filter(ScheduledRecheck.status == "scheduled", ScheduledRecheck.scheduled_for <= now)
        .order_by(ScheduledRecheck.scheduled_for)
        .limit(limit)
        .all()
    )
    return [execute_recheck_by_id(db=db, recheck_id=r.recheck_id) for r in due]


def get_camera_recheck_status(db: Session, store_id: int, limit: int = 30) -> List[Dict[str, Any]]:
    rows = (
        db.query(ScheduledRecheck)
        .filter(ScheduledRecheck.store_id == store_id)
        .order_by(desc(ScheduledRecheck.recheck_id))
        .limit(limit)
        .all()
    )
    return [
        {
            "recheck_id": r.recheck_id,
            "shelf_id": r.shelf_id,
            "camera_id": r.camera_id,
            "scheduled_for": r.scheduled_for.isoformat() if r.scheduled_for else None,
            "timezone": r.timezone,
            "status": r.status,
            "result_snapshot_id": r.result_snapshot_id,
            "comparison_summary": r.comparison_summary_json,
            "error_message": r.error_message,
            "executed_at": r.executed_at.isoformat() if r.executed_at else None,
        }
        for r in rows
    ]
