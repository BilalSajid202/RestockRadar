from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from src.shelfwatcher.auth.security import enforce_store_access, get_current_user
from src.shelfwatcher.db.models import Camera, Shelf, User
from src.shelfwatcher.db.session import get_db
from src.shelfwatcher.services.analytics_service import (
    compare_shelf_snapshots,
    get_event_analytics,
    get_overview_metrics,
    get_visible_count_history,
)

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/overview")
def analytics_overview(
    store_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_store = store_id if store_id is not None else (current_user.store_id or 1)
    enforce_store_access(current_user, target_store)
    return get_overview_metrics(db=db, store_id=target_store)


@router.get("/history")
def analytics_history(
    shelf_id: Optional[int] = None,
    sku_class: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_store = current_user.store_id or 1
    return get_visible_count_history(
        db=db,
        store_id=target_store,
        shelf_id=shelf_id,
        sku_class=sku_class,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )


@router.get("/events")
def analytics_events(
    shelf_id: Optional[int] = None,
    event_type: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_store = current_user.store_id or 1
    return get_event_analytics(
        db=db,
        store_id=target_store,
        shelf_id=shelf_id,
        event_type=event_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )


@router.get("/compare")
def analytics_compare(
    shelf_id: int = 1,
    snapshot_a_id: Optional[int] = None,
    snapshot_b_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    shelf = db.query(Shelf).filter(Shelf.shelf_id == shelf_id).first()
    if shelf:
        cam = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first()
        if cam:
            enforce_store_access(current_user, cam.store_id)
    return compare_shelf_snapshots(
        db=db,
        shelf_id=shelf_id,
        snapshot_a_id=snapshot_a_id,
        snapshot_b_id=snapshot_b_id,
    )
