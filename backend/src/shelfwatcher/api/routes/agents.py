from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.agents.orchestrator import AgentOrchestrator
from src.shelfwatcher.agents.tools.approval_tools import approve_action, reject_action
from src.shelfwatcher.agents.tools.camera_tools import (
    execute_recheck_by_id,
    get_camera_recheck_status,
    schedule_camera_recheck,
)
from src.shelfwatcher.agents.tools.email_tools import (
    draft_supplier_email,
    send_approved_email,
)
from src.shelfwatcher.agents.tools.ticket_tools import create_inspection_ticket
from src.shelfwatcher.agents.workflows.daily_monitoring import (
    run_daily_monitoring_workflow,
)
from src.shelfwatcher.auth.security import (
    enforce_store_access,
    get_current_user,
    require_roles,
)
from src.shelfwatcher.db.models import (
    AgentTask,
    ApprovalRequest,
    EmailLog,
    ScheduledRecheck,
    Ticket,
    User,
)
from src.shelfwatcher.db.session import get_db

router = APIRouter(tags=["Agents & Operations"])


class AgentRunRequest(BaseModel):
    request_text: str = Field(min_length=1, max_length=2000)
    shelf_id: Optional[int] = 1
    supplier_id: Optional[int] = None
    scheduled_for: Optional[str] = None


class TicketCreateRequest(BaseModel):
    shelf_id: int = 1
    zone_id: Optional[int] = None
    issue_type: str = Field(default="manual_inspection", max_length=80)
    description: str = Field(min_length=1, max_length=2000)
    priority: str = Field(default="MEDIUM", pattern="^(?i:low|medium|high|critical)$")


class TicketUpdateRequest(BaseModel):
    status: str = Field(pattern="^(open|in_progress|resolved|closed)$")


class EmailDraftRequest(BaseModel):
    supplier_id: int
    shelf_id: int = 1
    notes: str = ""


class ApprovalDecisionRequest(BaseModel):
    comment: str = ""
    send_immediately: bool = True


class RecheckScheduleRequest(BaseModel):
    shelf_id: int = 1
    scheduled_for: Optional[str] = None
    timezone: str = "UTC"


@router.post("/agents/run")
def run_agent(
    req: AgentRunRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    orch = AgentOrchestrator(db=db)
    return orch.run(
        store_id=store_id,
        user_id=current_user.user_id,
        user_role=current_user.role,
        request_text=req.request_text,
        shelf_id=req.shelf_id,
        supplier_id=req.supplier_id,
        scheduled_for=req.scheduled_for,
    )


@router.get("/agents/tasks")
def list_agent_tasks(
    limit: int = Query(default=30, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    rows = (
        db.query(AgentTask)
        .filter(AgentTask.store_id == store_id)
        .order_by(desc(AgentTask.created_at))
        .limit(limit)
        .all()
    )
    return [
        {
            "task_id": r.task_id,
            "task_type": r.task_type,
            "status": r.status,
            "input": r.input_json,
            "output": r.output_json,
            "error_message": r.error_message,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "completed_at": r.completed_at.isoformat() if r.completed_at else None,
        }
        for r in rows
    ]


@router.post("/agents/daily-monitoring/run")
def trigger_daily_monitoring(
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    return run_daily_monitoring_workflow(db=db, store_id=store_id)


@router.get("/tickets")
def list_tickets(
    status: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    q = db.query(Ticket).filter(Ticket.store_id == store_id)
    if status:
        q = q.filter(Ticket.status == status)
    rows = q.order_by(desc(Ticket.ticket_id)).limit(limit).all()
    return [
        {
            "ticket_id": t.ticket_id,
            "store_id": t.store_id,
            "shelf_id": t.shelf_id,
            "zone_id": t.zone_id,
            "snapshot_id": t.snapshot_id,
            "issue_type": t.issue_type,
            "description": t.description,
            "priority": t.priority,
            "status": t.status,
            "evidence": t.evidence_json,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in rows
    ]


@router.post("/tickets", status_code=201)
def create_ticket_endpoint(
    req: TicketCreateRequest,
    current_user: User = Depends(require_roles("Admin", "Manager", "Floor Staff")),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    try:
        return create_inspection_ticket(
            db=db,
            store_id=store_id,
            shelf_id=req.shelf_id,
            zone_id=req.zone_id,
            issue_type=req.issue_type,
            description=req.description,
            priority=req.priority,
            created_by_user_id=current_user.user_id,
            actor_type="user",
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/tickets/{ticket_id}")
def update_ticket_status(
    ticket_id: int,
    req: TicketUpdateRequest,
    current_user: User = Depends(require_roles("Admin", "Manager", "Floor Staff")),
    db: Session = Depends(get_db),
):
    ticket = db.query(Ticket).filter(Ticket.ticket_id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    enforce_store_access(current_user, ticket.store_id)
    ticket.status = req.status
    ticket.updated_at = clock.now()
    db.commit()
    return {"ticket_id": ticket.ticket_id, "status": ticket.status}


@router.get("/approvals")
def list_approvals(
    status: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    q = db.query(ApprovalRequest).filter(ApprovalRequest.store_id == store_id)
    if status:
        q = q.filter(ApprovalRequest.status == status)
    rows = q.order_by(desc(ApprovalRequest.approval_id)).limit(50).all()
    return [
        {
            "approval_id": a.approval_id,
            "requested_action": a.requested_action,
            "action_params": a.action_params_json,
            "evidence": a.evidence_json,
            "status": a.status,
            "decision_comment": a.decision_comment,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "expires_at": a.expires_at.isoformat() if a.expires_at else None,
            "decided_at": a.decided_at.isoformat() if a.decided_at else None,
        }
        for a in rows
    ]


@router.post("/approvals/{approval_id}/approve")
def approve_request_endpoint(
    approval_id: int,
    req: ApprovalDecisionRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    try:
        approved = approve_action(
            db=db,
            approval_id=approval_id,
            approving_user=current_user,
            comment=req.comment,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    delivery = None
    if req.send_immediately and approved.requested_action == "send_supplier_email":
        delivery = send_approved_email(db=db, approval_id=approved.approval_id, approving_user=current_user)
    return {
        "approval_id": approved.approval_id,
        "status": approved.status,
        "delivery": delivery,
    }


@router.post("/approvals/{approval_id}/reject")
def reject_request_endpoint(
    approval_id: int,
    req: ApprovalDecisionRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    try:
        rejected = reject_action(
            db=db,
            approval_id=approval_id,
            approving_user=current_user,
            comment=req.comment,
        )
        return {"approval_id": rejected.approval_id, "status": rejected.status}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/emails")
def list_emails(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    rows = (
        db.query(EmailLog)
        .filter(EmailLog.store_id == store_id)
        .order_by(desc(EmailLog.email_id))
        .limit(50)
        .all()
    )
    return [
        {
            "email_id": e.email_id,
            "approval_id": e.approval_id,
            "supplier_id": e.supplier_id,
            "recipient_email": e.recipient_email,
            "subject": e.subject,
            "body": e.body,
            "status": e.status,
            "sent_at": e.sent_at.isoformat() if e.sent_at else None,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in rows
    ]


@router.post("/emails/draft", status_code=201)
def create_email_draft(
    req: EmailDraftRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    try:
        return draft_supplier_email(
            db=db,
            store_id=store_id,
            supplier_id=req.supplier_id,
            shelf_id=req.shelf_id,
            requesting_user_id=current_user.user_id,
            notes=req.notes,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/rechecks")
def list_rechecks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    return get_camera_recheck_status(db=db, store_id=store_id)


@router.post("/rechecks/schedule", status_code=201)
def schedule_recheck_endpoint(
    req: RecheckScheduleRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    try:
        sched_dt = datetime.fromisoformat(req.scheduled_for) if req.scheduled_for else clock.now()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="scheduled_for must be an ISO-8601 datetime") from exc
    try:
        return schedule_camera_recheck(
            db=db,
            store_id=store_id,
            shelf_id=req.shelf_id,
            scheduled_for=sched_dt,
            timezone_name=req.timezone,
            created_by_user_id=current_user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/rechecks/{recheck_id}/execute")
def execute_recheck_now(
    recheck_id: int,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    recheck = db.query(ScheduledRecheck).filter(ScheduledRecheck.recheck_id == recheck_id).first()
    if recheck is None:
        raise HTTPException(status_code=404, detail="Recheck not found")
    enforce_store_access(current_user, recheck.store_id)
    return execute_recheck_by_id(db=db, recheck_id=recheck_id)
