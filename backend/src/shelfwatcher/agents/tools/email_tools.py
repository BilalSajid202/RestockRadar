import smtplib
import uuid
from email.message import EmailMessage
from typing import Any, Callable, Dict, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.agents.tools.approval_tools import create_approval_request
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.models import (
    ApprovalRequest,
    Camera,
    EmailLog,
    Shelf,
    ShelfSnapshot,
    Supplier,
    User,
)
from src.shelfwatcher.services.audit_service import record_audit_event


def _default_smtp_send(recipient: str, subject: str, body: str) -> str:
    if not settings.smtp_enabled:
        return "dry_run"
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
        if settings.smtp_user and settings.smtp_password:
            server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(msg)
    return "smtp_sent"


def draft_supplier_email(
    db: Session,
    store_id: int,
    supplier_id: int,
    shelf_id: int,
    requesting_user_id: Optional[int] = None,
    agent_task_id: Optional[str] = None,
    notes: str = "",
) -> Dict[str, Any]:
    """
    Draft a supplier availability-inquiry email grounded in verified shelf observations.
    Never invents supplier emails, never creates a PO, and always creates a pending ApprovalRequest.
    """
    supplier = (
        db.query(Supplier)
        .filter(Supplier.supplier_id == supplier_id, Supplier.store_id == store_id)
        .first()
    )
    if not supplier:
        raise ValueError(f"Supplier {supplier_id} not found for store {store_id}.")
    if not supplier.is_authorized:
        raise PermissionError(f"Supplier '{supplier.name}' is not authorized for external email.")

    shelf = (
        db.query(Shelf)
        .join(Camera, Shelf.camera_id == Camera.camera_id)
        .filter(Camera.store_id == store_id, Shelf.shelf_id == shelf_id)
        .first()
    )
    if not shelf:
        raise ValueError(f"Shelf {shelf_id} not found for store {store_id}.")

    snap = (
        db.query(ShelfSnapshot)
        .filter(ShelfSnapshot.shelf_id == shelf_id)
        .order_by(desc(ShelfSnapshot.snapshot_id))
        .first()
    )
    obs_time = snap.captured_at.isoformat() if snap and snap.captured_at else clock.now().isoformat()
    visible_counts = (snap.counts_json or {}) if snap else {}
    total_det = snap.total_detected if snap else 0

    subject = f"[Restock Radar] Visible Shelf Availability Update — {shelf.name}"
    body = (
        f"Hello {supplier.name},\n\n"
        f"This is an automated shelf-observation notice (pending manager review) for {shelf.name}.\n"
        f"Observation timestamp: {obs_time}\n"
        f"Total visible product detections in camera view: {total_det}\n"
        f"Observed visible SKU counts: {visible_counts}\n"
        + (f"Manager notes: {notes}\n" if notes else "")
        + "\nNote: These figures reflect visible camera-view shelf observations only, not total store inventory, "
        "and this message is not a purchase order or delivery commitment.\n\n"
        "Regards,\nRestock Radar Store Operations"
    )

    evidence = {
        "supplier_id": supplier.supplier_id,
        "supplier_email": supplier.email,
        "shelf_id": shelf_id,
        "snapshot_id": snap.snapshot_id if snap else None,
        "captured_at": obs_time,
        "visible_counts": visible_counts,
    }

    approval = create_approval_request(
        db=db,
        store_id=store_id,
        requested_action="send_supplier_email",
        action_params={
            "supplier_id": supplier.supplier_id,
            "recipient_email": supplier.email,
            "subject": subject,
        },
        evidence=evidence,
        requesting_user_id=requesting_user_id,
        agent_task_id=agent_task_id,
    )

    email_log = EmailLog(
        store_id=store_id,
        approval_id=approval.approval_id,
        supplier_id=supplier.supplier_id,
        recipient_email=supplier.email,
        subject=subject,
        body=body,
        status="pending_approval",
        idempotency_key=f"email-{uuid.uuid4()}",
        created_at=clock.now(),
    )
    db.add(email_log)
    db.flush()

    record_audit_event(
        db=db,
        action="supplier_email_drafted",
        actor_type="agent",
        store_id=store_id,
        user_id=requesting_user_id,
        resource_type="email_log",
        resource_id=str(email_log.email_id),
        details={"approval_id": approval.approval_id, "recipient": supplier.email},
        commit=False,
    )
    db.commit()
    db.refresh(email_log)

    return {
        "email_id": email_log.email_id,
        "approval_id": approval.approval_id,
        "status": email_log.status,
        "recipient_email": email_log.recipient_email,
        "subject": email_log.subject,
        "body": email_log.body,
        "evidence": evidence,
    }


def send_approved_email(
    db: Session,
    approval_id: int,
    approving_user: User,
    smtp_sender: Optional[Callable[[str, str, str], str]] = None,
) -> Dict[str, Any]:
    """
    Revalidate approval state, expiry, supplier authorization, and idempotency
    immediately before sending an approved supplier email.
    """
    approval = db.query(ApprovalRequest).filter(ApprovalRequest.approval_id == approval_id).first()
    if not approval:
        raise ValueError("Approval request not found.")
    if approval.status != "approved":
        raise PermissionError(f"Email cannot be sent: approval status is '{approval.status}'.")
    if approval.expires_at and approval.expires_at < clock.now():
        approval.status = "expired"
        db.commit()
        raise PermissionError("Email cannot be sent: approval has expired.")

    email_log = db.query(EmailLog).filter(EmailLog.approval_id == approval_id).first()
    if not email_log:
        raise ValueError("Associated email draft not found.")
    if email_log.status == "sent":
        return {
            "email_id": email_log.email_id,
            "status": "sent",
            "idempotent_replay": True,
            "recipient_email": email_log.recipient_email,
        }

    if email_log.supplier_id:
        sup = db.query(Supplier).filter(Supplier.supplier_id == email_log.supplier_id).first()
        if not sup or not sup.is_authorized:
            raise PermissionError("Recipient supplier is no longer authorized.")

    sender = smtp_sender or _default_smtp_send
    try:
        mode = sender(email_log.recipient_email, email_log.subject, email_log.body)
        email_log.status = "sent"
        email_log.sent_at = clock.now()
        record_audit_event(
            db=db,
            action="supplier_email_sent",
            actor_type="user",
            store_id=email_log.store_id,
            user_id=approving_user.user_id,
            resource_type="email_log",
            resource_id=str(email_log.email_id),
            details={"approval_id": approval_id, "mode": mode, "recipient": email_log.recipient_email},
            commit=False,
        )
        db.commit()
        return {
            "email_id": email_log.email_id,
            "status": "sent",
            "delivery_mode": mode,
            "recipient_email": email_log.recipient_email,
            "sent_at": email_log.sent_at.isoformat() if email_log.sent_at else None,
        }
    except Exception as exc:
        email_log.status = "failed"
        email_log.error_message = str(exc)
        db.commit()
        raise
