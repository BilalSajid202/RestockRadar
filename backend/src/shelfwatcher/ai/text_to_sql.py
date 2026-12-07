import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine, text

from src.shelfwatcher.ai.llm_provider import (
    BaseLLMProvider,
    MockLLMProvider,
    get_llm_provider,
)
from src.shelfwatcher.ai.sql_validator import validate_sql
from src.shelfwatcher.config import settings

logger = logging.getLogger(__name__)

SCHEMA_PROMPT = """
You are a read-only PostgreSQL analyst for Restock Radar.
Generate ONLY a single PostgreSQL SELECT query (no markdown, no explanation, no semicolons).
Never use SELECT *; list columns explicitly.
Every query MUST be scoped to the current store with the bind parameter :store_id
(for example JOIN cameras c ON s.camera_id = c.camera_id WHERE c.store_id = :store_id,
or tickets.store_id = :store_id). Queries without :store_id are rejected.
Visible counts are camera-view observations only; never describe a decrease as a sale.
Allowlisted tables:
- shelves(shelf_id, camera_id, name, location_label, aisle, level)
- cameras(camera_id, store_id, name, source_type, is_active, status, last_seen)
- shelf_zones(zone_id, shelf_id, name, polygon_json, normalized)
- skus(sku_id, class_name, name_en, brand, variant, pack_size, is_active)
- shelf_snapshots(snapshot_id, frame_id, shelf_id, captured_at, total_detected, total_classified, unknown_count, counts_json, zone_occupancy_json, detector_version, classifier_version)
- shelf_events(event_id, shelf_id, zone_id, sku_id, sku_class, event_type, before_count, after_count, occurred_at)
- alerts(alert_id, shelf_id, snapshot_id, frame_id, alert_type, severity, message, acknowledged, created_at)
- tickets(ticket_id, store_id, shelf_id, zone_id, snapshot_id, issue_type, description, priority, status, created_at)
- frames(frame_id, camera_id, captured_at, valid_flag, quality_score, source, data_origin)
- detections(detection_id, frame_id, shelf_id, zone_id, predicted_class, detector_confidence, classifier_confidence, is_unknown)
"""


@dataclass
class TextToSQLResult:
    ok: bool
    sql: Optional[str] = None
    rows: List[Dict[str, Any]] = field(default_factory=list)
    row_count: int = 0
    blocked_reason: Optional[str] = None
    error: Optional[str] = None


_ro_engine = None


def _get_ro_engine():
    global _ro_engine
    if _ro_engine is None:
        url = settings.read_only_database_url or settings.database_url
        _ro_engine = create_engine(url, pool_pre_ping=True)
    return _ro_engine


def _rule_based_sql(question: str) -> Optional[str]:
    q = question.lower()
    if any(k in q for k in ("unknown", "غیر معروف", "ناشناختہ")):
        return (
            "SELECT ss.snapshot_id, s.name AS shelf_name, ss.unknown_count, ss.total_detected, ss.captured_at "
            "FROM shelf_snapshots ss "
            "JOIN shelves s ON ss.shelf_id = s.shelf_id "
            "JOIN cameras c ON s.camera_id = c.camera_id "
            "WHERE c.store_id = :store_id AND ss.unknown_count > 0 "
            "ORDER BY ss.captured_at DESC LIMIT 20"
        )
    if any(k in q for k in ("possible removal", "removals", "decrease", "کمی", "ہٹائے")):
        return (
            "SELECT se.event_id, s.name AS shelf_name, se.sku_class, se.event_type, "
            "se.before_count, se.after_count, se.occurred_at "
            "FROM shelf_events se "
            "JOIN shelves s ON se.shelf_id = s.shelf_id "
            "JOIN cameras c ON s.camera_id = c.camera_id "
            "WHERE c.store_id = :store_id AND se.event_type = 'possible_removal' "
            "ORDER BY se.occurred_at DESC LIMIT 20"
        )
    if any(k in q for k in ("ticket", "inspection", "معائنہ", "ٹکٹ")):
        return (
            "SELECT t.ticket_id, t.shelf_id, t.issue_type, t.priority, t.status, t.description, t.created_at "
            "FROM tickets t "
            "WHERE t.store_id = :store_id "
            "ORDER BY t.created_at DESC LIMIT 20"
        )
    if any(k in q for k in ("zero", "empty", "خالی")):
        return (
            "SELECT s.shelf_id, s.name AS shelf_name, ss.snapshot_id, ss.zone_occupancy_json, ss.captured_at "
            "FROM shelf_snapshots ss "
            "JOIN shelves s ON ss.shelf_id = s.shelf_id "
            "JOIN cameras c ON s.camera_id = c.camera_id "
            "WHERE c.store_id = :store_id "
            "ORDER BY ss.captured_at DESC LIMIT 10"
        )
    if any(k in q for k in ("change", "history", "7 days", "seven days", "تبدیلی")):
        return (
            "SELECT se.event_id, s.name AS shelf_name, se.sku_class, se.event_type, "
            "se.before_count, se.after_count, se.occurred_at "
            "FROM shelf_events se "
            "JOIN shelves s ON se.shelf_id = s.shelf_id "
            "JOIN cameras c ON s.camera_id = c.camera_id "
            "WHERE c.store_id = :store_id "
            "ORDER BY se.occurred_at DESC LIMIT 25"
        )
    # Default: latest shelf snapshots
    return (
        "SELECT s.shelf_id, s.name AS shelf_name, ss.snapshot_id, ss.total_detected, "
        "ss.total_classified, ss.unknown_count, ss.counts_json, ss.captured_at "
        "FROM shelves s "
        "JOIN cameras c ON s.camera_id = c.camera_id "
        "LEFT JOIN shelf_snapshots ss ON ss.shelf_id = s.shelf_id "
        "WHERE c.store_id = :store_id "
        "ORDER BY ss.captured_at DESC NULLS LAST LIMIT 15"
    )


def _strip_sql_fences(raw: str) -> str:
    cleaned = raw.strip()
    m = re.search(r"```(?:sql)?\s*(.*?)```", cleaned, re.DOTALL | re.IGNORECASE)
    if m:
        cleaned = m.group(1).strip()
    return cleaned


class TextToSQLService:
    def __init__(self, llm_provider: Optional[BaseLLMProvider] = None):
        self.llm = llm_provider or get_llm_provider()

    def generate_sql(self, question: str) -> str:
        if isinstance(self.llm, MockLLMProvider):
            return _rule_based_sql(question) or ""
        raw = self.llm.generate(
            system_prompt=SCHEMA_PROMPT,
            user_prompt=f"Question: {question}\nReturn ONLY the PostgreSQL SELECT query:",
        )
        return _strip_sql_fences(raw)

    def execute_validated_sql(self, raw_sql: str, store_id: int = 1) -> TextToSQLResult:
        validation = validate_sql(raw_sql, max_rows=settings.sql_max_rows)
        if not validation.valid or not validation.sanitized_sql:
            return TextToSQLResult(
                ok=False,
                sql=raw_sql,
                blocked_reason=validation.reason or "SQL failed security validation",
            )

        engine = _get_ro_engine()
        timeout_ms = max(500, int(settings.sql_timeout_seconds * 1000))
        is_sqlite = engine.dialect.name == "sqlite"
        if is_sqlite:
            revalidated = validate_sql(raw_sql, max_rows=settings.sql_max_rows, dialect="sqlite")
            validation = revalidated if revalidated.valid else validation
        try:
            with engine.connect() as conn:
                with conn.begin():
                    if is_sqlite:
                        conn.exec_driver_sql("PRAGMA query_only = ON")
                    else:
                        conn.execute(text("SET TRANSACTION READ ONLY"))
                        conn.execute(text(f"SET LOCAL statement_timeout = {timeout_ms}"))
                    try:
                        result = conn.execute(text(validation.sanitized_sql), {"store_id": store_id})
                        columns = list(result.keys())
                        rows = []
                        for r in result.fetchall():
                            row_dict = {}
                            for col, val in zip(columns, r):
                                if hasattr(val, "isoformat"):
                                    row_dict[col] = val.isoformat()
                                else:
                                    row_dict[col] = val
                            rows.append(row_dict)
                    finally:
                        if is_sqlite:
                            conn.exec_driver_sql("PRAGMA query_only = OFF")
            return TextToSQLResult(
                ok=True,
                sql=validation.sanitized_sql,
                rows=rows,
                row_count=len(rows),
            )
        except Exception as exc:
            logger.warning("Read-only SQL execution error: %s", exc)
            return TextToSQLResult(
                ok=False,
                sql=validation.sanitized_sql,
                error=str(exc),
                blocked_reason="Query could not be executed safely against the read-only database view.",
            )

    def ask(self, question: str, store_id: int = 1) -> TextToSQLResult:
        raw_sql = self.generate_sql(question)
        return self.execute_validated_sql(raw_sql, store_id=store_id)
