from datetime import timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.shelfwatcher import clock
from src.shelfwatcher.agents.tools.approval_tools import approve_action, reject_action
from src.shelfwatcher.agents.tools.camera_tools import (
    execute_recheck_by_id,
    schedule_camera_recheck,
)
from src.shelfwatcher.agents.tools.email_tools import (
    draft_supplier_email,
    send_approved_email,
)
from src.shelfwatcher.agents.tools.ticket_tools import create_inspection_ticket
from src.shelfwatcher.api.main import app
from src.shelfwatcher.db.models import ApprovalRequest, Supplier, Ticket, User
from src.shelfwatcher.db.session import SessionLocal


def _headers(client: TestClient, email: str, password: str) -> dict:
    r = client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_ticket_creation_and_duplicate_prevention():
    db = SessionLocal()
    try:
        # Clean up any open test tickets with this issue_type
        db.query(Ticket).filter(Ticket.issue_type == "pytest_empty_shelf").delete()
        db.commit()

        r1 = create_inspection_ticket(
            db=db,
            store_id=1,
            shelf_id=1,
            issue_type="pytest_empty_shelf",
            description="Empty beverage shelf observed",
            priority="HIGH",
        )
        assert r1["created"] is True
        assert r1["duplicate_prevented"] is False

        r2 = create_inspection_ticket(
            db=db,
            store_id=1,
            shelf_id=1,
            issue_type="pytest_empty_shelf",
            description="Duplicate request",
            priority="HIGH",
        )
        assert r2["created"] is False
        assert r2["duplicate_prevented"] is True
        assert r2["ticket_id"] == r1["ticket_id"]
    finally:
        db.query(Ticket).filter(Ticket.issue_type == "pytest_empty_shelf").delete()
        db.commit()
        db.close()


def test_email_approval_send_reject_and_expired():
    db = SessionLocal()
    try:
        manager = db.query(User).filter(User.email == "manager@shelfwatcher.local").first()
        staff = db.query(User).filter(User.email == "staff@shelfwatcher.local").first()
        sup = db.query(Supplier).filter(Supplier.store_id == 1, Supplier.is_authorized == True).first()
        assert manager and staff and sup

        draft = draft_supplier_email(
            db=db,
            store_id=1,
            supplier_id=sup.supplier_id,
            shelf_id=1,
            requesting_user_id=manager.user_id,
            notes="Check beverage availability",
        )
        approval_id = draft["approval_id"]

        # Cannot send before approval
        with pytest.raises(PermissionError):
            send_approved_email(db=db, approval_id=approval_id, approving_user=manager)

        # Floor Staff cannot approve
        with pytest.raises(PermissionError):
            approve_action(db=db, approval_id=approval_id, approving_user=staff)

        # Manager approves and sends via mocked SMTP
        approve_action(db=db, approval_id=approval_id, approving_user=manager, comment="Looks accurate")
        sent_calls = []

        def fake_smtp(to_addr: str, subj: str, body: str) -> str:
            sent_calls.append((to_addr, subj))
            return "mock_smtp"

        send_res = send_approved_email(
            db=db,
            approval_id=approval_id,
            approving_user=manager,
            smtp_sender=fake_smtp,
        )
        assert send_res["status"] == "sent"
        assert len(sent_calls) == 1

        # Idempotent retry does not send duplicate email
        replay_res = send_approved_email(
            db=db,
            approval_id=approval_id,
            approving_user=manager,
            smtp_sender=fake_smtp,
        )
        assert replay_res["idempotent_replay"] is True
        assert len(sent_calls) == 1

        # Rejection workflow
        draft2 = draft_supplier_email(db=db, store_id=1, supplier_id=sup.supplier_id, shelf_id=1)
        rej = reject_action(db=db, approval_id=draft2["approval_id"], approving_user=manager, comment="Not needed")
        assert rej.status == "rejected"

        # Expired approval workflow
        draft3 = draft_supplier_email(db=db, store_id=1, supplier_id=sup.supplier_id, shelf_id=1)
        app3 = db.query(ApprovalRequest).filter(ApprovalRequest.approval_id == draft3["approval_id"]).first()
        app3.expires_at = clock.now() - timedelta(hours=1)
        db.commit()
        with pytest.raises(ValueError, match="expired"):
            approve_action(db=db, approval_id=draft3["approval_id"], approving_user=manager)
    finally:
        db.close()


def test_scheduled_recheck_success_and_camera_unavailable():
    db = SessionLocal()
    try:
        # 1. Camera unavailable -> records failed cleanly
        sched_fail = schedule_camera_recheck(
            db=db,
            store_id=1,
            shelf_id=1,
            scheduled_for=clock.now(),
        )
        res_fail = execute_recheck_by_id(
            db=db,
            recheck_id=sched_fail["recheck_id"],
            frame_provider=lambda cam: None,
        )
        assert res_fail["status"] == "failed"

        # 2. Valid frame captured -> runs two-stage pipeline and completes
        sched_ok = schedule_camera_recheck(
            db=db,
            store_id=1,
            shelf_id=1,
            scheduled_for=clock.now(),
        )
        # Create a textured synthetic image that passes QualityGate
        rng = np.random.default_rng(42)
        textured = rng.integers(60, 200, size=(320, 320, 3), dtype=np.uint8)
        res_ok = execute_recheck_by_id(
            db=db,
            recheck_id=sched_ok["recheck_id"],
            frame_provider=lambda cam: textured,
        )
        assert res_ok["status"] == "completed"
        assert res_ok["result_snapshot_id"] is not None
    finally:
        db.close()


def test_agent_orchestrator_and_daily_monitoring_endpoints():
    client = TestClient(app)
    headers = _headers(client, "manager@shelfwatcher.local", "manager123")

    r_run = client.post(
        "/agents/run",
        headers=headers,
        json={"request_text": "Prepare an email to the supplier about low visible shelf availability", "shelf_id": 1, "supplier_id": 1},
    )
    assert r_run.status_code == 200
    assert r_run.json()["status"] == "waiting_approval"
    assert r_run.json()["approval_id"] is not None

    r_mon = client.post("/agents/daily-monitoring/run", headers=headers)
    assert r_mon.status_code == 200
    assert "summary" in r_mon.json()
