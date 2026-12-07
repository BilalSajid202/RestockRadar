from typing import Any, Dict

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher.db.models import (
    Alert,
    ApprovalRequest,
    Camera,
    Shelf,
    ShelfEvent,
    ShelfSnapshot,
    Ticket,
)


def build_operational_context(db: Session, store_id: int = 1) -> Dict[str, Any]:
    """Assemble grounded store context from PostgreSQL records."""
    shelves = (
        db.query(Shelf)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id)
        .all()
    )
    shelf_summaries = []
    for s in shelves:
        snap = (
            db.query(ShelfSnapshot)
            .filter(ShelfSnapshot.shelf_id == s.shelf_id)
            .order_by(desc(ShelfSnapshot.snapshot_id))
            .first()
        )
        shelf_summaries.append(
            {
                "shelf_id": s.shelf_id,
                "name": s.name,
                "aisle": s.aisle,
                "latest_snapshot_id": snap.snapshot_id if snap else None,
                "captured_at": snap.captured_at.isoformat() if snap and snap.captured_at else None,
                "total_detected": snap.total_detected if snap else 0,
                "total_classified": snap.total_classified if snap else 0,
                "unknown_count": snap.unknown_count if snap else 0,
                "visible_counts": (snap.counts_json or {}) if snap else {},
            }
        )

    recent_events = (
        db.query(ShelfEvent)
        .join(Shelf, ShelfEvent.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id)
        .order_by(desc(ShelfEvent.event_id))
        .limit(10)
        .all()
    )

    open_tickets = (
        db.query(Ticket)
        .filter(Ticket.store_id == store_id, Ticket.status.in_(["open", "in_progress"]))
        .order_by(desc(Ticket.ticket_id))
        .limit(10)
        .all()
    )

    pending_approvals = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.store_id == store_id, ApprovalRequest.status == "pending")
        .count()
    )

    unack_alerts = (
        db.query(Alert)
        .join(Shelf, Alert.shelf_id == Shelf.shelf_id)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Alert.acknowledged == False)
        .count()
    )

    return {
        "store_id": store_id,
        "shelves": shelf_summaries,
        "recent_events": [
            {
                "event_id": e.event_id,
                "shelf_id": e.shelf_id,
                "sku_class": e.sku_class,
                "event_type": e.event_type,
                "before_count": e.before_count,
                "after_count": e.after_count,
                "occurred_at": e.occurred_at.isoformat() if e.occurred_at else None,
            }
            for e in recent_events
        ],
        "open_tickets": [
            {
                "ticket_id": t.ticket_id,
                "shelf_id": t.shelf_id,
                "issue_type": t.issue_type,
                "priority": t.priority,
                "status": t.status,
            }
            for t in open_tickets
        ],
        "pending_approvals": pending_approvals,
        "unacknowledged_alerts": unack_alerts,
    }
