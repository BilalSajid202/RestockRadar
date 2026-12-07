"""Shared API dependencies: role groups, store-scoped lookups, and query parsing."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from src.shelfwatcher.auth.security import enforce_store_access
from src.shelfwatcher.db.models import Camera, Shelf, ShelfSnapshot, User

# Role groups (PROJECT_CONTEXT Section 5)
ALL_ROLES = ("Admin", "Manager", "Floor Staff", "ML Engineer", "Read-only")
INGEST_ROLES = ("Admin", "Manager", "ML Engineer")
ALERT_ROLES = ("Admin", "Manager", "Floor Staff")
CONFIG_ROLES = ("Admin",)


def user_store_id(user: User) -> int:
    return user.store_id or 1


def get_shelf_for_user(db: Session, shelf_id: int, user: User) -> Shelf:
    """Return the shelf if it exists and belongs to the user's store; otherwise 404."""
    shelf = db.query(Shelf).filter(Shelf.shelf_id == shelf_id).first()
    if shelf is None:
        raise HTTPException(status_code=404, detail="Shelf not found")
    camera = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first()
    if camera is not None:
        try:
            enforce_store_access(user, camera.store_id)
        except HTTPException:
            raise HTTPException(status_code=404, detail="Shelf not found")
    return shelf


def get_camera_for_user(db: Session, camera_id: int, user: User) -> Camera:
    camera = db.query(Camera).filter(Camera.camera_id == camera_id).first()
    if camera is None:
        raise HTTPException(status_code=404, detail="Source not found")
    try:
        enforce_store_access(user, camera.store_id)
    except HTTPException:
        raise HTTPException(status_code=404, detail="Source not found")
    return camera


def store_shelf_ids(db: Session, user: User) -> list[int]:
    q = db.query(Shelf.shelf_id).join(Camera, Shelf.camera_id == Camera.camera_id)
    if not (user.role.lower() == "admin" and user.store_id is None):
        q = q.filter(Camera.store_id == user_store_id(user))
    return [row[0] for row in q.all()]


def get_snapshot_for_user(db: Session, snapshot_id: int, user: User) -> ShelfSnapshot:
    snap = db.query(ShelfSnapshot).filter(ShelfSnapshot.snapshot_id == snapshot_id).first()
    if snap is None or snap.shelf_id not in store_shelf_ids(db, user):
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return snap


def as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
