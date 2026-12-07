from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.db.models import AuditLog


def record_audit_event(
    db: Session,
    action: str,
    actor_type: str = "system",
    store_id: Optional[int] = None,
    user_id: Optional[int] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    commit: bool = False,
) -> AuditLog:
    entry = AuditLog(
        store_id=store_id,
        user_id=user_id,
        actor_type=actor_type,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        details_json=details or {},
        created_at=clock.now(),
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    else:
        db.flush()
    return entry
