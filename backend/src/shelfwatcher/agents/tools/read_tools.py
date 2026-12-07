from typing import Any, Dict, List, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher.ai.summary_service import generate_operational_summary
from src.shelfwatcher.db.models import (
    ApprovalRequest,
    Camera,
    Shelf,
    ShelfEvent,
    ShelfSnapshot,
)


def get_latest_shelf_snapshot(db: Session, store_id: int, shelf_id: int) -> Optional[Dict[str, Any]]:
    shelf = (
        db.query(Shelf)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Shelf.shelf_id == shelf_id)
        .first()
    )
    if not shelf:
        return None
    snap = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .first()
    )
    if not snap:
        return {"shelf_id": shelf_id, "shelf_name": shelf.name, "snapshot_id": None, "visible_counts": {}}
    return {
        "shelf_id": shelf_id,
        "shelf_name": shelf.name,
        "snapshot_id": snap.snapshot_id,
        "captured_at": snap.captured_at.isoformat() if snap.captured_at else None,
        "total_detected": snap.total_detected,
        "total_classified": snap.total_classified,
        "unknown_count": snap.unknown_count,
        "visible_counts": snap.counts_json or {},
        "zone_occupancy": snap.zone_occupancy_json or {},
    }


def get_visible_sku_counts(db: Session, store_id: int, shelf_id: int) -> Dict[str, int]:
    snap = get_latest_shelf_snapshot(db, store_id, shelf_id)
    if not snap:
        return {}
    return snap.get("visible_counts", {})


def get_shelf_events(db: Session, store_id: int, shelf_id: int, limit: int = 20) -> List[Dict[str, Any]]:
    rows = (
        db.query(ShelfEvent)
        .join(Shelf, ShelfEvent.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, ShelfEvent.shelf_id == shelf_id)
        .order_by(desc(ShelfEvent.event_id))
        .limit(limit)
        .all()
    )
    return [
        {
            "event_id": e.event_id,
            "sku_class": e.sku_class,
            "event_type": e.event_type,
            "before_count": e.before_count,
            "after_count": e.after_count,
            "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
        }
        for e in rows
    ]


def get_daily_summary(db: Session, store_id: int, period: str = "daily", language: str = "en") -> Dict[str, Any]:
    return generate_operational_summary(
        db=db,
        store_id=store_id,
        period="weekly" if period == "weekly" else "daily",
        language="ur" if language == "ur" else "en",
    )


def get_pending_approvals(db: Session, store_id: int) -> List[Dict[str, Any]]:
    rows = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.store_id == store_id, ApprovalRequest.status == "pending")
        .order_by(desc(ApprovalRequest.approval_id))
        .all()
    )
    return [
        {
            "approval_id": a.approval_id,
            "requested_action": a.requested_action,
            "action_params": a.action_params_json,
            "evidence": a.evidence_json,
            "status": a.status,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "expires_at": a.expires_at.isoformat() if a.expires_at else None,
        }
        for a in rows
    ]
