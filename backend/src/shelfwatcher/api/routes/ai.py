from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher.ai.chat_service import ChatService
from src.shelfwatcher.ai.schemas import ChatRequest, SummaryRequest
from src.shelfwatcher.ai.summary_service import generate_operational_summary
from src.shelfwatcher.auth.security import get_current_user
from src.shelfwatcher.db.models import ChatMessage, ChatSession, User
from src.shelfwatcher.db.session import get_db

router = APIRouter(prefix="/ai", tags=["Generative AI"])
_chat_service = ChatService()


@router.post("/chat")
def ai_chat(
    req: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    return _chat_service.answer_question(
        db=db,
        question=req.message,
        store_id=store_id,
        user_id=current_user.user_id,
        session_id=req.session_id,
        explicit_language=req.language,
    )


@router.get("/sessions")
def list_chat_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.store_id == store_id)
        .order_by(desc(ChatSession.updated_at))
        .limit(30)
        .all()
    )
    return [
        {
            "session_id": s.session_id,
            "title": s.title,
            "language": s.language,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }
        for s in sessions
    ]


@router.get("/sessions/{session_id}/messages")
def get_session_messages(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sess = db.query(ChatSession).filter(ChatSession.session_id == session_id).first()
    if not sess or (current_user.store_id is not None and sess.store_id != current_user.store_id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.message_id)
        .all()
    )
    return [
        {
            "message_id": m.message_id,
            "role": m.role,
            "content": m.content,
            "language": m.language,
            "sql_query": m.sql_query,
            "evidence": m.evidence_json,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in msgs
    ]


@router.post("/summary")
def ai_summary(
    req: SummaryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    start_dt: Optional[datetime] = datetime.fromisoformat(req.start_date) if req.start_date else None
    end_dt: Optional[datetime] = datetime.fromisoformat(req.end_date) if req.end_date else None
    return generate_operational_summary(
        db=db,
        store_id=store_id,
        period=req.period,
        language=req.language,
        start_date=start_dt,
        end_date=end_dt,
    )
