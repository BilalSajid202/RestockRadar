from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: Optional[str] = None
    language: Optional[Literal["en", "ur"]] = None


class EvidenceReference(BaseModel):
    source_type: str  # sql_query | snapshot | event | ticket | alert
    reference_id: Optional[str] = None
    timestamp: Optional[str] = None
    detail: Optional[str] = None


class ChatResponse(BaseModel):
    session_id: str
    language: Literal["en", "ur"]
    observed_facts: str
    ai_interpretation: str
    answer: str
    sql_query: Optional[str] = None
    sql_rows: List[Dict[str, Any]] = Field(default_factory=list)
    evidence: List[EvidenceReference] = Field(default_factory=list)
    blocked_reason: Optional[str] = None


class SQLValidationResult(BaseModel):
    valid: bool
    sanitized_sql: Optional[str] = None
    reason: Optional[str] = None
    tables_referenced: List[str] = Field(default_factory=list)


class SummaryRequest(BaseModel):
    period: Literal["daily", "weekly", "custom"] = "daily"
    language: Literal["en", "ur"] = "en"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
