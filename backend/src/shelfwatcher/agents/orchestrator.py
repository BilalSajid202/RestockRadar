import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.agents.state import AgentWorkflowState
from src.shelfwatcher.agents.tools.camera_tools import schedule_camera_recheck
from src.shelfwatcher.agents.tools.email_tools import draft_supplier_email
from src.shelfwatcher.agents.tools.read_tools import (
    get_daily_summary,
    get_latest_shelf_snapshot,
    get_pending_approvals,
)
from src.shelfwatcher.agents.tools.ticket_tools import create_inspection_ticket
from src.shelfwatcher.db.models import AgentTask
from src.shelfwatcher.services.audit_service import record_audit_event


class AgentOrchestrator:
    """LangGraph-based stateful orchestrator with backend-enforced permissions and persistence."""

    def __init__(self, db: Session):
        self.db = db
        self.graph = self._build_graph()

    def _classify_intent(self, state: AgentWorkflowState) -> AgentWorkflowState:
        text_lower = (state.get("request_text") or "").lower()
        if any(k in text_lower for k in ("email", "supplier", "vendor")):
            intent = "draft_supplier_email"
        elif any(k in text_lower for k in ("recheck", "schedule", "camera")):
            intent = "schedule_recheck"
        elif any(k in text_lower for k in ("ticket", "inspect", "empty")):
            intent = "create_ticket"
        elif any(k in text_lower for k in ("approval", "pending")):
            intent = "list_approvals"
        elif any(k in text_lower for k in ("summary", "report")):
            intent = "daily_summary"
        else:
            intent = "inspect_shelf"
        return {**state, "intent": intent}

    def _execute_workflow(self, state: AgentWorkflowState) -> AgentWorkflowState:
        intent = state.get("intent", "inspect_shelf")
        store_id = state["store_id"]
        user_id = state["user_id"]
        shelf_id = state.get("shelf_id") or 1
        task_id = state["task_id"]
        outputs = list(state.get("tool_outputs") or [])

        try:
            if intent == "create_ticket":
                res = create_inspection_ticket(
                    db=self.db,
                    store_id=store_id,
                    shelf_id=shelf_id,
                    issue_type="manual_inspection",
                    description=state.get("request_text") or "Requested shelf inspection",
                    priority="HIGH",
                    created_by_user_id=user_id,
                    actor_type="agent",
                )
                outputs.append({"tool": "create_inspection_ticket", "result": res})
                msg = (
                    f"Inspection ticket #{res['ticket_id']} is {res['status']}."
                    if res.get("created")
                    else res.get("message", "Existing open ticket found.")
                )
                return {**state, "tool_outputs": outputs, "status": "completed", "response_text": msg}

            if intent == "draft_supplier_email":
                supplier_id = state.get("supplier_id") or 1
                res = draft_supplier_email(
                    db=self.db,
                    store_id=store_id,
                    supplier_id=supplier_id,
                    shelf_id=shelf_id,
                    requesting_user_id=user_id,
                    agent_task_id=task_id,
                    notes=state.get("request_text") or "",
                )
                outputs.append({"tool": "draft_supplier_email", "result": res})
                return {
                    **state,
                    "tool_outputs": outputs,
                    "approval_id": res["approval_id"],
                    "status": "waiting_approval",
                    "response_text": (
                        f"Supplier email draft #{res['email_id']} created for {res['recipient_email']}. "
                        f"Human approval #{res['approval_id']} is required before sending."
                    ),
                }

            if intent == "schedule_recheck":
                sched_str = state.get("scheduled_for")
                sched_dt = clock.now() + timedelta(hours=12) if not sched_str else datetime.fromisoformat(sched_str)
                res = schedule_camera_recheck(
                    db=self.db,
                    store_id=store_id,
                    shelf_id=shelf_id,
                    scheduled_for=sched_dt,
                    created_by_user_id=user_id,
                )
                outputs.append({"tool": "schedule_camera_recheck", "result": res})
                return {
                    **state,
                    "tool_outputs": outputs,
                    "status": "completed",
                    "response_text": f"Scheduled camera recheck #{res['recheck_id']} for {res['scheduled_for']}.",
                }

            if intent == "list_approvals":
                approvals = get_pending_approvals(self.db, store_id=store_id)
                outputs.append({"tool": "get_pending_approvals", "result": approvals})
                return {
                    **state,
                    "tool_outputs": outputs,
                    "status": "completed",
                    "response_text": f"Found {len(approvals)} pending approval request(s).",
                }

            if intent == "daily_summary":
                summary = get_daily_summary(self.db, store_id=store_id)
                outputs.append({"tool": "get_daily_summary", "result": summary})
                return {
                    **state,
                    "tool_outputs": outputs,
                    "status": "completed",
                    "response_text": summary["summary_text"],
                }

            snap = get_latest_shelf_snapshot(self.db, store_id=store_id, shelf_id=shelf_id)
            outputs.append({"tool": "get_latest_shelf_snapshot", "result": snap})
            return {
                **state,
                "tool_outputs": outputs,
                "status": "completed",
                "response_text": f"Latest shelf snapshot for shelf {shelf_id}: {snap}",
            }
        except Exception as exc:
            return {
                **state,
                "tool_outputs": outputs,
                "status": "failed",
                "error": str(exc),
                "response_text": f"Workflow error: {exc}",
            }

    def _build_graph(self):
        graph = StateGraph(AgentWorkflowState)
        graph.add_node("classify_intent", self._classify_intent)
        graph.add_node("execute_workflow", self._execute_workflow)
        graph.set_entry_point("classify_intent")
        graph.add_edge("classify_intent", "execute_workflow")
        graph.add_edge("execute_workflow", END)
        return graph.compile()

    def run(
        self,
        store_id: int,
        user_id: int,
        user_role: str,
        request_text: str,
        shelf_id: Optional[int] = None,
        supplier_id: Optional[int] = None,
        scheduled_for: Optional[str] = None,
    ) -> Dict[str, Any]:
        task_id = str(uuid.uuid4())
        task = AgentTask(
            task_id=task_id,
            store_id=store_id,
            user_id=user_id,
            task_type="orchestrator_run",
            status="running",
            input_json={
                "request_text": request_text,
                "shelf_id": shelf_id,
                "supplier_id": supplier_id,
            },
            created_at=clock.now(),
            updated_at=clock.now(),
        )
        self.db.add(task)
        self.db.commit()

        final_state = self.graph.invoke(
            {
                "task_id": task_id,
                "store_id": store_id,
                "user_id": user_id,
                "user_role": user_role,
                "request_text": request_text,
                "shelf_id": shelf_id,
                "supplier_id": supplier_id,
                "scheduled_for": scheduled_for,
                "tool_outputs": [],
            }
        )

        task.status = final_state.get("status", "completed")
        task.output_json = {
            "intent": final_state.get("intent"),
            "response_text": final_state.get("response_text"),
            "approval_id": final_state.get("approval_id"),
            "tool_outputs": final_state.get("tool_outputs"),
        }
        task.error_message = final_state.get("error")
        task.updated_at = clock.now()
        if task.status in ("completed", "failed"):
            task.completed_at = clock.now()

        record_audit_event(
            db=self.db,
            action="agent_task_executed",
            actor_type="agent",
            store_id=store_id,
            user_id=user_id,
            resource_type="agent_task",
            resource_id=task_id,
            details={"intent": final_state.get("intent"), "status": task.status},
            commit=False,
        )
        self.db.commit()

        return {
            "task_id": task_id,
            "intent": final_state.get("intent"),
            "status": task.status,
            "approval_id": final_state.get("approval_id"),
            "response_text": final_state.get("response_text"),
            "tool_outputs": final_state.get("tool_outputs"),
            "error": final_state.get("error"),
        }
