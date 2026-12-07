from typing import Any, Dict, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.db.models import Camera, Shelf, ShelfSnapshot, Ticket
from src.shelfwatcher.services.audit_service import record_audit_event


def create_inspection_ticket(
    db: Session,
    store_id: int,
    shelf_id: int,
    issue_type: str,
    description: str,
    priority: str = "MEDIUM",
    zone_id: Optional[int] = None,
    created_by_user_id: Optional[int] = None,
    assigned_to_user_id: Optional[int] = None,
    actor_type: str = "agent",
) -> Dict[str, Any]:
    """
    Create an inspection ticket linked to the latest shelf snapshot.
    Prevents duplicate open/in_progress tickets for the same store/shelf/zone/issue_type.
    """
    shelf = (
        db.query(Shelf)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Shelf.shelf_id == shelf_id)
        .first()
    )
    if not shelf:
        raise ValueError(f"Shelf {shelf_id} not found for store {store_id}")

    dedup_key = f"{store_id}:{shelf_id}:{zone_id or 0}:{issue_type}"
    existing = (
        db.query(Ticket)
        .filter(
            Ticket.store_id == store_id,
            Ticket.dedup_key == dedup_key,
            Ticket.status.in_(["open", "in_progress"]),
        )
        .first()
    )
    if existing:
        return {
            "created": False,
            "duplicate_prevented": True,
            "ticket_id": existing.ticket_id,
            "status": existing.status,
            "priority": existing.priority,
            "snapshot_id": existing.snapshot_id,
            "message": f"Existing open ticket #{existing.ticket_id} already tracks this issue.",
        }

    latest_snap = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .first()
    )

    evidence = {
        "snapshot_id": latest_snap.snapshot_id if latest_snap else None,
        "captured_at": latest_snap.captured_at.isoformat() if latest_snap and latest_snap.captured_at else None,
        "total_detected": latest_snap.total_detected if latest_snap else 0,
        "unknown_count": latest_snap.unknown_count if latest_snap else 0,
        "visible_counts": (latest_snap.counts_json or {}) if latest_snap else {},
    }

    ticket = Ticket(
        store_id=store_id,
        shelf_id=shelf_id,
        zone_id=zone_id,
        snapshot_id=latest_snap.snapshot_id if latest_snap else None,
        issue_type=issue_type,
        description=description,
        priority=priority.upper(),
        status="open",
        assigned_to_user_id=assigned_to_user_id,
        created_by_user_id=created_by_user_id,
        dedup_key=dedup_key,
        evidence_json=evidence,
        created_at=clock.now(),
        updated_at=clock.now(),
    )
    db.add(ticket)
    db.flush()

    record_audit_event(
        db=db,
        action="inspection_ticket_created",
        actor_type=actor_type,
        store_id=store_id,
        user_id=created_by_user_id,
        resource_type="ticket",
        resource_id=str(ticket.ticket_id),
        details={"shelf_id": shelf_id, "issue_type": issue_type, "priority": ticket.priority},
        commit=False,
    )
    db.commit()
    db.refresh(ticket)

    return {
        "created": True,
        "duplicate_prevented": False,
        "ticket_id": ticket.ticket_id,
        "status": ticket.status,
        "priority": ticket.priority,
        "snapshot_id": ticket.snapshot_id,
        "evidence": evidence,
    }
