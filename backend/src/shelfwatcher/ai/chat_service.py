import json
import uuid
from typing import List, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.ai.context_builder import build_operational_context
from src.shelfwatcher.ai.language_service import (
    detect_language,
    format_grounded_response_ur,
)
from src.shelfwatcher.ai.llm_provider import (
    BaseLLMProvider,
    MockLLMProvider,
    get_llm_provider,
)
from src.shelfwatcher.ai.schemas import ChatResponse, EvidenceReference
from src.shelfwatcher.ai.text_to_sql import TextToSQLService
from src.shelfwatcher.db.models import ChatMessage, ChatSession


class ChatService:
    def __init__(self, llm_provider: Optional[BaseLLMProvider] = None):
        self.llm = llm_provider or get_llm_provider()
        self.text_to_sql = TextToSQLService(llm_provider=self.llm)

    def _get_or_create_session(
        self,
        db: Session,
        store_id: int,
        user_id: Optional[int],
        session_id: Optional[str],
        language: str,
        first_message: str,
    ) -> ChatSession:
        if session_id:
            sess = db.query(ChatSession).filter(ChatSession.session_id == session_id).first()
            if sess and sess.store_id == store_id:
                return sess

        new_id = session_id or str(uuid.uuid4())
        sess = ChatSession(
            session_id=new_id,
            store_id=store_id,
            user_id=user_id,
            language=language,
            title=first_message[:80],
            created_at=clock.now(),
            updated_at=clock.now(),
        )
        db.add(sess)
        db.flush()
        return sess

    def _load_history(self, db: Session, session_id: str, limit: int = 8) -> List[dict]:
        rows = (
            db.query(ChatMessage)
            .filter(ChatMessage.session_id == session_id)
            .order_by(desc(ChatMessage.message_id))
            .limit(limit)
            .all()
        )
        rows.reverse()
        return [{"role": r.role, "content": r.content} for r in rows]

    def answer_question(
        self,
        db: Session,
        question: str,
        store_id: int = 1,
        user_id: Optional[int] = None,
        session_id: Optional[str] = None,
        explicit_language: Optional[str] = None,
    ) -> ChatResponse:
        lang = detect_language(question, explicit_language)
        session = self._get_or_create_session(
            db=db,
            store_id=store_id,
            user_id=user_id,
            session_id=session_id,
            language=lang,
            first_message=question,
        )
        history = self._load_history(db, session.session_id)

        db.add(
            ChatMessage(
                session_id=session.session_id,
                role="user",
                content=question,
                language=lang,
                created_at=clock.now(),
            )
        )

        sql_res = self.text_to_sql.ask(question=question, store_id=store_id)
        context = build_operational_context(db=db, store_id=store_id)

        evidence: List[EvidenceReference] = []
        if sql_res.ok and sql_res.rows:
            for row in sql_res.rows[:5]:
                ts = row.get("captured_at") or row.get("occurred_at") or row.get("created_at")
                ref_id = str(
                    row.get("snapshot_id")
                    or row.get("event_id")
                    or row.get("ticket_id")
                    or row.get("shelf_id")
                    or ""
                )
                evidence.append(
                    EvidenceReference(
                        source_type="sql_query",
                        reference_id=ref_id or None,
                        timestamp=str(ts) if ts else None,
                        detail=json.dumps(row, default=str)[:220],
                    )
                )

        if sql_res.blocked_reason:
            observed_en = "The requested query could not be executed safely against the read-only analytics schema."
            interp_en = f"Limitation: {sql_res.blocked_reason}"
        elif not sql_res.rows:
            observed_en = "No matching shelf observation records were found in the database for this query."
            interp_en = (
                f"Store currently has {len(context['shelves'])} monitored shelf/shelves, "
                f"{len(context['open_tickets'])} open ticket(s), and {context['pending_approvals']} pending approval(s). "
                "Upload a shelf image or run a camera recheck to populate observations."
            )
        else:
            observed_en = (
                f"Retrieved {sql_res.row_count} verified database record(s). "
                f"Sample record: {json.dumps(sql_res.rows[0], default=str)}"
            )
            if isinstance(self.llm, MockLLMProvider):
                interp_en = (
                    "These figures reflect visible camera observations only (not total store or back-room inventory). "
                    "Any count decreases are recorded as possible removals rather than confirmed sales."
                )
            else:
                sys_prompt = (
                    "You are Restock Radar's Store Manager AI Assistant. "
                    "Answer strictly using the provided database rows and operational context. "
                    "Never invent numbers, never claim a disappearance is a confirmed sale, "
                    "and clearly distinguish visible shelf counts from total store inventory. "
                    f"Respond in {'Urdu (preserving SKU IDs, timestamps, and numbers)' if lang == 'ur' else 'English'}."
                )
                user_prompt = (
                    f"Question: {question}\n"
                    f"SQL Query: {sql_res.sql}\n"
                    f"SQL Rows: {json.dumps(sql_res.rows[:10], default=str)}\n"
                    f"Store Context: {json.dumps(context, default=str)}"
                )
                interp_en = self.llm.generate(sys_prompt, user_prompt, history=history)

        if lang == "ur":
            observed_out, interp_out, full_answer = format_grounded_response_ur(
                observed_facts=observed_en,
                ai_interpretation=interp_en,
                has_data=bool(sql_res.rows),
            )
        else:
            observed_out = observed_en
            interp_out = interp_en
            full_answer = f"Observed Data:\n{observed_out}\n\nAI Interpretation:\n{interp_out}"

        db.add(
            ChatMessage(
                session_id=session.session_id,
                role="assistant",
                content=full_answer,
                language=lang,
                sql_query=sql_res.sql,
                evidence_json=[e.model_dump() for e in evidence],
                created_at=clock.now(),
            )
        )
        session.updated_at = clock.now()
        db.commit()

        return ChatResponse(
            session_id=session.session_id,
            language=lang,
            observed_facts=observed_out,
            ai_interpretation=interp_out,
            answer=full_answer,
            sql_query=sql_res.sql,
            sql_rows=sql_res.rows,
            evidence=evidence,
            blocked_reason=sql_res.blocked_reason,
        )
