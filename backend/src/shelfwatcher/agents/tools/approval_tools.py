from datetime import timedelta
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.auth.security import check_user_has_role, enforce_store_access
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.models import ApprovalRequest, EmailLog, User
from src.shelfwatcher.services.audit_service import record_audit_event


def create_approval_request(
    db: Session,
    store_id: int,
    requested_action: str,
    action_params: Dict[str, Any],
    evidence: Optional[Dict[str, Any]] = None,
    requesting_user_id: Optional[int] = None,
    agent_task_id: Optional[str] = None,
) -> ApprovalRequest:
    now = clock.now()
    req = ApprovalRequest(
        store_id=store_id,
        agent_task_id=agent_task_id,
        requested_action=requested_action,
        action_params_json=action_params,
        evidence_json=evidence or {},
        requesting_user_id=requesting_user_id,
        status="pending",
        expires_at=now + timedelta(hours=settings.approval_expiry_hours),
        created_at=now,
    )
    db.add(req)
    db.flush()
    record_audit_event(
        db=db,
        action="approval_requested",
        actor_type="agent",
        store_id=store_id,
        user_id=requesting_user_id,
        resource_type="approval_request",
        resource_id=str(req.approval_id),
        details={"requested_action": requested_action},
        commit=False,
    )
    return req


def approve_action(
    db: Session,
    approval_id: int,
    approving_user: User,
    comment: str = "",
) -> ApprovalRequest:
    if not check_user_has_role(approving_user, ("Admin", "Manager")):
        raise PermissionError("Only Admin or Manager users can approve actions.")

    req = db.query(ApprovalRequest).filter(ApprovalRequest.approval_id == approval_id).first()
    if not req:
        raise ValueError("Approval request not found.")
    enforce_store_access(approving_user, req.store_id)

    now = clock.now()
    if req.expires_at and req.expires_at < now and req.status == "pending":
        req.status = "expired"
        req.decided_at = now
        db.commit()
        raise ValueError("Approval request has expired.")

    if req.status != "pending":
        raise ValueError(f"Approval request is already '{req.status}'.")

    req.status = "approved"
    req.approving_user_id = approving_user.user_id
    req.decision_comment = comment
    req.decided_at = now

    email_log = db.query(EmailLog).filter(EmailLog.approval_id == req.approval_id).first()
    if email_log and email_log.status in ("draft", "pending_approval"):
        email_log.status = "approved"

    record_audit_event(
        db=db,
        action="approval_granted",
        actor_type="user",
        store_id=req.store_id,
        user_id=approving_user.user_id,
        resource_type="approval_request",
        resource_id=str(req.approval_id),
        details={"requested_action": req.requested_action, "comment": comment},
        commit=False,
    )
    db.commit()
    db.refresh(req)
    return req


def reject_action(
    db: Session,
    approval_id: int,
    approving_user: User,
    comment: str = "",
) -> ApprovalRequest:
    if not check_user_has_role(approving_user, ("Admin", "Manager")):
        raise PermissionError("Only Admin or Manager users can reject actions.")

    req = db.query(ApprovalRequest).filter(ApprovalRequest.approval_id == approval_id).first()
    if not req:
        raise ValueError("Approval request not found.")
    enforce_store_access(approving_user, req.store_id)

    if req.status != "pending":
        raise ValueError(f"Approval request is already '{req.status}'.")

    now = clock.now()
    req.status = "rejected"
    req.approving_user_id = approving_user.user_id
    req.decision_comment = comment
    req.decided_at = now

    email_log = db.query(EmailLog).filter(EmailLog.approval_id == req.approval_id).first()
    if email_log and email_log.status in ("draft", "pending_approval"):
        email_log.status = "rejected"

    record_audit_event(
        db=db,
        action="approval_rejected",
        actor_type="user",
        store_id=req.store_id,
        user_id=approving_user.user_id,
        resource_type="approval_request",
        resource_id=str(req.approval_id),
        details={"requested_action": req.requested_action, "comment": comment},
        commit=False,
    )
    db.commit()
    db.refresh(req)
    return req
