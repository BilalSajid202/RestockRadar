from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.shelfwatcher.auth.security import (
    create_access_token,
    get_current_user,
    hash_password,
    require_roles,
    verify_password,
)
from src.shelfwatcher.db.models import User
from src.shelfwatcher.db.session import get_db
from src.shelfwatcher.services.audit_service import record_audit_event

router = APIRouter(prefix="/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    email: str
    password: str


class CreateUserRequest(BaseModel):
    email: str
    password: str = Field(min_length=6)
    role: str = Field(default="Manager")
    store_id: Optional[int] = 1
    language: str = Field(default="en")


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    token = create_access_token(user)
    record_audit_event(
        db=db,
        action="user_login",
        actor_type="user",
        store_id=user.store_id,
        user_id=user.user_id,
        resource_type="user",
        resource_id=str(user.user_id),
        commit=True,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "role": user.role,
            "store_id": user.store_id,
            "language": user.language,
        },
    }


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    return {
        "user_id": current_user.user_id,
        "email": current_user.email,
        "role": current_user.role,
        "store_id": current_user.store_id,
        "language": current_user.language,
    }


@router.get("/users")
def list_users(
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    if current_user.store_id is not None:
        query = query.filter(User.store_id == current_user.store_id)
    users = query.order_by(User.user_id).all()
    return [
        {
            "user_id": u.user_id,
            "email": u.email,
            "role": u.role,
            "store_id": u.store_id,
            "language": u.language,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]


@router.post("/users", status_code=201)
def create_user(
    req: CreateUserRequest,
    current_user: User = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
):
    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        store_id=req.store_id if req.store_id is not None else current_user.store_id,
        email=req.email,
        role=req.role,
        language=req.language,
        password_hash=hash_password(req.password),
    )
    db.add(user)
    db.flush()
    record_audit_event(
        db=db,
        action="user_created",
        actor_type="user",
        store_id=user.store_id,
        user_id=current_user.user_id,
        resource_type="user",
        resource_id=str(user.user_id),
        details={"created_email": user.email, "role": user.role},
        commit=True,
    )
    return {
        "user_id": user.user_id,
        "email": user.email,
        "role": user.role,
        "store_id": user.store_id,
        "language": user.language,
    }
