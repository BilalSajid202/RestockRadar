from typing import Any, Dict, List

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher.agents.tools.ticket_tools import create_inspection_ticket
from src.shelfwatcher.ai.summary_service import generate_operational_summary
from src.shelfwatcher.db.models import Camera, Shelf, ShelfSnapshot
from src.shelfwatcher.services.audit_service import record_audit_event


def run_daily_monitoring_workflow(
    db: Session,
    store_id: int = 1,
    unknown_rate_threshold: float = 0.50,
) -> Dict[str, Any]:
    """
    Scheduled operational workflow:
    - Inspects latest snapshots per shelf
    - Flags empty zones or high-UNKNOWN observations with deduplicated inspection tickets
    - Generates daily summary
    - Never sends supplier emails or creates purchase orders automatically
    """
    shelves = (
        db.query(Shelf)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id)
        .all()
    )

    tickets_created: List[Dict[str, Any]] = []
    for shelf in shelves:
        snap = (
            db.query(ShelfSnapshot)
            .filter(ShelfSnapshot.shelf_id == shelf.shelf_id)
            .order_by(desc(ShelfSnapshot.snapshot_id))
            .first()
        )
        if not snap:
            continue

        occ = snap.zone_occupancy_json or {}
        for z_name, z_info in occ.items():
            if isinstance(z_info, dict) and not z_info.get("occupied", True):
                res = create_inspection_ticket(
                    db=db,
                    store_id=store_id,
                    shelf_id=shelf.shelf_id,
                    zone_id=z_info.get("zone_id"),
                    issue_type="zone_empty",
                    description=f"Zone '{z_name}' on {shelf.name} had zero visible products at {snap.captured_at}.",
                    priority="HIGH",
                    actor_type="celery",
                )
                tickets_created.append(res)

        if (snap.total_detected or 0) > 0 and (snap.unknown_count / snap.total_detected) >= unknown_rate_threshold:
            res = create_inspection_ticket(
                db=db,
                store_id=store_id,
                shelf_id=shelf.shelf_id,
                issue_type="high_unknown_rate",
                description=(
                    f"High UNKNOWN rate on {shelf.name}: "
                    f"{snap.unknown_count}/{snap.total_detected} detections."
                ),
                priority="MEDIUM",
                actor_type="celery",
            )
            tickets_created.append(res)

    summary = generate_operational_summary(db=db, store_id=store_id, period="daily", language="en")
    record_audit_event(
        db=db,
        action="daily_monitoring_completed",
        actor_type="celery",
        store_id=store_id,
        details={"tickets_evaluated": len(tickets_created)},
        commit=True,
    )
    return {
        "store_id": store_id,
        "shelves_checked": len(shelves),
        "tickets": tickets_created,
        "summary": summary,
    }
