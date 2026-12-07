from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher.db.models import (
    Alert,
    ApprovalRequest,
    Camera,
    Frame,
    Shelf,
    ShelfEvent,
    ShelfSnapshot,
    ShelfZone,
    Ticket,
)
from src.shelfwatcher.ingestion.pipeline import snapshot_context
from src.shelfwatcher.vision.comparison import (
    SnapshotContext,
    check_comparability,
    compare_snapshots,
)


def _ctx(db: Session, snap: ShelfSnapshot) -> SnapshotContext:
    frame = db.query(Frame).filter(Frame.frame_id == snap.frame_id).first() if snap.frame_id else None
    return snapshot_context(snap, frame)


def get_overview_metrics(db: Session, store_id: Optional[int] = 1) -> Dict[str, Any]:
    """Return store-level monitoring KPIs grounded in persisted snapshots, tickets, and approvals."""
    shelf_q = db.query(Shelf).join(Camera, Shelf.camera_id == Camera.camera_id)
    if store_id is not None:
        shelf_q = shelf_q.filter(Camera.store_id == store_id)
    shelves = shelf_q.all()
    shelf_ids = [s.shelf_id for s in shelves]

    zone_count = (
        db.query(ShelfZone).filter(ShelfZone.shelf_id.in_(shelf_ids)).count()
        if shelf_ids
        else 0
    )

    total_detected = 0
    total_classified = 0
    unknown_count = 0
    latest_snapshot_at: Optional[datetime] = None

    for s in shelves:
        snap = (
            db.query(ShelfSnapshot)
            .filter(ShelfSnapshot.shelf_id == s.shelf_id)
            .order_by(desc(ShelfSnapshot.snapshot_id))
            .first()
        )
        if snap:
            total_detected += snap.total_detected or 0
            total_classified += snap.total_classified or 0
            unknown_count += snap.unknown_count or 0
            if snap.captured_at and (latest_snapshot_at is None or snap.captured_at > latest_snapshot_at):
                latest_snapshot_at = snap.captured_at

    ticket_q = db.query(Ticket).filter(Ticket.status.in_(["open", "in_progress"]))
    approval_q = db.query(ApprovalRequest).filter(ApprovalRequest.status == "pending")
    if store_id is not None:
        ticket_q = ticket_q.filter(Ticket.store_id == store_id)
        approval_q = approval_q.filter(ApprovalRequest.store_id == store_id)

    open_alerts = (
        db.query(Alert).filter(Alert.shelf_id.in_(shelf_ids), Alert.acknowledged.is_(False)).count()
        if shelf_ids else 0
    )
    frames_q = db.query(Frame).join(Camera, Frame.camera_id == Camera.camera_id)
    if store_id is not None:
        frames_q = frames_q.filter(Camera.store_id == store_id)
    frames_total = frames_q.count()
    frames_rejected = frames_q.filter(Frame.valid_flag.is_(False)).count()

    return {
        "store_id": store_id,
        "monitored_shelves": len(shelves),
        "monitored_zones": zone_count,
        "visible_products_detected": total_detected,
        "visible_products_classified": total_classified,
        "unknown_detections": unknown_count,
        "latest_snapshot_at": latest_snapshot_at.isoformat() if latest_snapshot_at else None,
        "unknown_rate": round(unknown_count / total_detected, 4) if total_detected else None,
        "open_alerts": open_alerts,
        "frames_processed": frames_total,
        "frames_rejected": frames_rejected,
        "open_tickets": ticket_q.count(),
        "pending_approvals": approval_q.count(),
    }


def get_visible_count_history(
    db: Session,
    store_id: Optional[int] = 1,
    shelf_id: Optional[int] = None,
    sku_class: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    q = (
        db.query(ShelfSnapshot)
        .join(Shelf, ShelfSnapshot.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
    )
    if store_id is not None:
        q = q.filter(Camera.store_id == store_id)
    if shelf_id is not None:
        q = q.filter(ShelfSnapshot.shelf_id == shelf_id)
    if start_date is not None:
        q = q.filter(ShelfSnapshot.captured_at >= start_date)
    if end_date is not None:
        q = q.filter(ShelfSnapshot.captured_at <= end_date)

    snaps = q.order_by(desc(ShelfSnapshot.captured_at)).limit(limit).all()
    snaps.reverse()

    items: List[Dict[str, Any]] = []
    for snap in snaps:
        counts = snap.counts_json or {}
        if sku_class:
            sku_val = counts.get(sku_class, 0)
            filtered_counts = {sku_class: sku_val}
        else:
            filtered_counts = counts
        items.append(
            {
                "snapshot_id": snap.snapshot_id,
                "shelf_id": snap.shelf_id,
                "frame_id": snap.frame_id,
                "captured_at": snap.captured_at.isoformat() if snap.captured_at else None,
                "total_detected": snap.total_detected,
                "total_classified": snap.total_classified,
                "unknown_count": snap.unknown_count,
                "visible_counts": filtered_counts,
                "zone_occupancy": snap.zone_occupancy_json or {},
            }
        )
    return items


def get_event_analytics(
    db: Session,
    store_id: Optional[int] = 1,
    shelf_id: Optional[int] = None,
    event_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    q = (
        db.query(ShelfEvent)
        .join(Shelf, ShelfEvent.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
    )
    if store_id is not None:
        q = q.filter(Camera.store_id == store_id)
    if shelf_id is not None:
        q = q.filter(ShelfEvent.shelf_id == shelf_id)
    if event_type is not None:
        q = q.filter(ShelfEvent.event_type == event_type)
    if start_date is not None:
        q = q.filter(ShelfEvent.occurred_at >= start_date)
    if end_date is not None:
        q = q.filter(ShelfEvent.occurred_at <= end_date)

    events = q.order_by(desc(ShelfEvent.occurred_at)).limit(limit).all()
    summary: Dict[str, int] = {}
    for ev in events:
        summary[ev.event_type] = summary.get(ev.event_type, 0) + 1

    return {
        "summary_by_type": summary,
        "events": [
            {
                "event_id": e.event_id,
                "shelf_id": e.shelf_id,
                "zone_id": e.zone_id,
                "sku_class": e.sku_class,
                "event_type": e.event_type,
                "before_count": e.before_count,
                "after_count": e.after_count,
                "delta": (e.after_count or 0) - (e.before_count or 0),
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
            }
            for e in events
        ],
    }


def compare_shelf_snapshots(
    db: Session,
    shelf_id: int,
    snapshot_a_id: Optional[int] = None,
    snapshot_b_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Compare two snapshots for a shelf (defaults to previous vs latest)."""
    if snapshot_a_id and snapshot_b_id:
        snap_prev = db.query(ShelfSnapshot).filter(
            ShelfSnapshot.shelf_id == shelf_id, ShelfSnapshot.snapshot_id == snapshot_a_id
        ).first()
        snap_curr = db.query(ShelfSnapshot).filter(
            ShelfSnapshot.shelf_id == shelf_id, ShelfSnapshot.snapshot_id == snapshot_b_id
        ).first()
    else:
        latest_two = (
            db.query(ShelfSnapshot)
            .filter(ShelfSnapshot.shelf_id == shelf_id)
            .order_by(desc(ShelfSnapshot.snapshot_id))
            .limit(2)
            .all()
        )
        if len(latest_two) < 2:
            return {
                "comparable": False,
                "reason": "At least two snapshots are required for comparison",
                "changes": [],
            }
        snap_curr, snap_prev = latest_two[0], latest_two[1]

    if not snap_prev or not snap_curr:
        return {"comparable": False, "reason": "Requested snapshot(s) not found", "changes": []}

    verdict = check_comparability(_ctx(db, snap_prev), _ctx(db, snap_curr))
    if not verdict.comparable:
        return {
            "comparable": False,
            "reason": "Snapshots are not comparable: " + "; ".join(verdict.reasons),
            "previous_snapshot_id": snap_prev.snapshot_id,
            "current_snapshot_id": snap_curr.snapshot_id,
            "changes": [],
        }

    events = compare_snapshots(
        prev_counts=snap_prev.counts_json or {},
        curr_counts=snap_curr.counts_json or {},
        prev_unknown=snap_prev.unknown_count or 0,
        curr_unknown=snap_curr.unknown_count or 0,
        zone_occupancy=snap_curr.zone_occupancy_json or {},
    )
    return {
        "comparable": True,
        "previous_snapshot_id": snap_prev.snapshot_id,
        "previous_captured_at": snap_prev.captured_at.isoformat() if snap_prev.captured_at else None,
        "current_snapshot_id": snap_curr.snapshot_id,
        "current_captured_at": snap_curr.captured_at.isoformat() if snap_curr.captured_at else None,
        "changes": [
            {
                "event_type": ev.event_type,
                "sku_class": ev.sku_class,
                "before_count": ev.before_count,
                "after_count": ev.after_count,
                "delta": ev.delta,
                "zone_name": ev.zone_name,
                "note": "Observed visual shelf change; not proof of sale or total inventory.",
            }
            for ev in events
        ],
    }
