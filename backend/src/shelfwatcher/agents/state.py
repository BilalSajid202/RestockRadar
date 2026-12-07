from typing import Any, Dict, List, Optional, TypedDict


class AgentWorkflowState(TypedDict, total=False):
    task_id: str
    store_id: int
    user_id: int
    user_role: str
    request_text: str
    intent: str
    shelf_id: Optional[int]
    supplier_id: Optional[int]
    scheduled_for: Optional[str]
    status: str
    evidence: Dict[str, Any]
    tool_outputs: List[Dict[str, Any]]
    approval_id: Optional[int]
    response_text: str
    error: Optional[str]
