from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import desc
from sqlalchemy.orm import Session

from src.shelfwatcher import clock
from src.shelfwatcher.auth.security import enforce_store_access, require_roles
from src.shelfwatcher.db.models import (
    AuditLog,
    Camera,
    Setting,
    Shelf,
    ShelfZone,
    Supplier,
    User,
)
from src.shelfwatcher.db.session import get_db
from src.shelfwatcher.services.audit_service import record_audit_event

router = APIRouter(prefix="/admin", tags=["Administration"])


SOURCE_TYPES = {"upload", "video", "replay", "camera"}

# Runtime-tunable settings: (type, min, max). Anything else is rejected.
SETTING_RULES: Dict[str, tuple] = {
    "detector_confidence": (float, 0.0, 1.0),
    "sku_confidence": (float, 0.0, 1.0),
    "unknown_rate_alert_threshold": (float, 0.0, 1.0),
    "consistency_frames": (int, 1, 20),
    "count_change_tolerance": (int, 0, 1000),
}


def _validate_polygon(polygon: List[List[float]], normalized: bool) -> List[List[float]]:
    if len(polygon) < 3:
        raise ValueError("polygon needs at least 3 points")
    for pt in polygon:
        if len(pt) != 2:
            raise ValueError("each polygon point must be [x, y]")
        if normalized and not all(0.0 <= v <= 1.0 for v in pt):
            raise ValueError("normalized polygon coordinates must be within [0, 1]")
        if not normalized and any(v < 0 for v in pt):
            raise ValueError("pixel polygon coordinates must be non-negative")
    return polygon


class CameraCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    source_type: str = Field(default="upload")  # upload, video, replay, camera
    url_enc: Optional[str] = Field(default=None, max_length=500)
    store_id: Optional[int] = None

    @field_validator("source_type")
    @classmethod
    def _source_type(cls, v: str) -> str:
        if v not in SOURCE_TYPES:
            raise ValueError(f"source_type must be one of {sorted(SOURCE_TYPES)}")
        return v


class ZoneCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    normalized: bool = True  # declared before polygon so the validator can read it
    polygon: List[List[float]]

    @field_validator("polygon")
    @classmethod
    def _poly(cls, v: List[List[float]], info) -> List[List[float]]:
        return _validate_polygon(v, info.data.get("normalized", True))


class ShelfCreateRequest(BaseModel):
    camera_id: int
    name: str = Field(min_length=1, max_length=255)
    location_label: Optional[str] = None
    aisle: Optional[str] = None
    level: Optional[str] = None


class RoiUpdateRequest(BaseModel):
    polygon: Optional[List[List[float]]] = None  # None clears the ROI (whole frame)

    @field_validator("polygon")
    @classmethod
    def _poly(cls, v):
        return None if v is None else _validate_polygon(v, normalized=all(0 <= c <= 1 for p in v for c in p))


class SettingUpdateRequest(BaseModel):
    value: Any
    scope: str = "vision"


class SupplierCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    phone: Optional[str] = None
    sku_classes: List[str] = Field(default_factory=list)
    is_authorized: bool = True


@router.get("/sources")
def list_sources(
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    q = db.query(Camera)
    if current_user.store_id is not None:
        q = q.filter(Camera.store_id == current_user.store_id)
    return [
        {
            "camera_id": c.camera_id,
            "store_id": c.store_id,
            "name": c.name,
            "source_type": c.source_type,
            "is_active": c.is_active,
            "status": c.status,
            "last_seen": c.last_seen.isoformat() if c.last_seen else None,
        }
        for c in q.order_by(Camera.camera_id).all()
    ]


@router.post("/sources", status_code=201)
def create_source(
    req: CameraCreateRequest,
    current_user: User = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
):
    target_store = req.store_id or current_user.store_id or 1
    enforce_store_access(current_user, target_store)
    cam = Camera(
        store_id=target_store,
        name=req.name,
        source_type=req.source_type,
        url_enc=req.url_enc,
        is_active=True,
        status="ACTIVE",
    )
    db.add(cam)
    db.flush()
    record_audit_event(
        db=db,
        action="source_created",
        actor_type="user",
        store_id=target_store,
        user_id=current_user.user_id,
        resource_type="camera",
        resource_id=str(cam.camera_id),
        details={"name": cam.name, "source_type": cam.source_type},
        commit=True,
    )
    return {"camera_id": cam.camera_id, "name": cam.name, "source_type": cam.source_type, "status": cam.status}


@router.post("/shelves/{shelf_id}/zones", status_code=201)
def create_zone(
    shelf_id: int,
    req: ZoneCreateRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    shelf = db.query(Shelf).filter(Shelf.shelf_id == shelf_id).first()
    if not shelf:
        raise HTTPException(status_code=404, detail="Shelf not found")
    cam = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first()
    if cam:
        enforce_store_access(current_user, cam.store_id)
    zone = ShelfZone(
        shelf_id=shelf_id,
        name=req.name,
        polygon_json=req.polygon,
        normalized=req.normalized,
    )
    db.add(zone)
    db.flush()
    record_audit_event(
        db=db,
        action="shelf_zone_created",
        actor_type="user",
        store_id=cam.store_id if cam else None,
        user_id=current_user.user_id,
        resource_type="shelf_zone",
        resource_id=str(zone.zone_id),
        details={"shelf_id": shelf_id, "name": zone.name},
        commit=True,
    )
    return {"zone_id": zone.zone_id, "shelf_id": shelf_id, "name": zone.name, "polygon": zone.polygon_json}


@router.get("/settings")
def list_settings(
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    rows = db.query(Setting).order_by(Setting.key).all()
    return [{"key": r.key, "value": r.value, "scope": r.scope} for r in rows]


@router.put("/settings/{key}")
def update_setting(
    key: str,
    req: SettingUpdateRequest,
    current_user: User = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
):
    rule = SETTING_RULES.get(key)
    if rule is None:
        raise HTTPException(status_code=400, detail=f"Unknown setting '{key}'. Allowed: {sorted(SETTING_RULES)}")
    cast, lo, hi = rule
    try:
        value = cast(req.value)
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail=f"'{key}' must be a {cast.__name__}")
    if isinstance(req.value, bool) or not (lo <= value <= hi):
        raise HTTPException(status_code=422, detail=f"'{key}' must be between {lo} and {hi}")
    req.value = value
    row = db.query(Setting).filter(Setting.key == key).first()
    previous = row.value if row else None
    if row:
        row.value = req.value
        row.scope = req.scope
        row.updated_at = clock.now()
    else:
        row = Setting(key=key, value=req.value, scope=req.scope, updated_at=clock.now())
        db.add(row)
    record_audit_event(
        db=db,
        action="setting_updated",
        actor_type="user",
        store_id=current_user.store_id,
        user_id=current_user.user_id,
        resource_type="setting",
        resource_id=key,
        details={"previous": previous, "value": req.value, "scope": req.scope},
        commit=True,
    )
    return {"key": row.key, "value": row.value, "scope": row.scope}


@router.post("/shelves", status_code=201)
def create_shelf(
    req: ShelfCreateRequest,
    current_user: User = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
):
    cam = db.query(Camera).filter(Camera.camera_id == req.camera_id).first()
    if not cam:
        raise HTTPException(status_code=404, detail="Source not found")
    enforce_store_access(current_user, cam.store_id)
    shelf = Shelf(camera_id=cam.camera_id, name=req.name, location_label=req.location_label,
                  aisle=req.aisle, level=req.level)
    db.add(shelf)
    db.flush()
    record_audit_event(db=db, action="shelf_created", actor_type="user", store_id=cam.store_id,
                       user_id=current_user.user_id, resource_type="shelf", resource_id=str(shelf.shelf_id),
                       details={"name": shelf.name, "camera_id": cam.camera_id}, commit=True)
    return {"shelf_id": shelf.shelf_id, "camera_id": cam.camera_id, "name": shelf.name}


@router.put("/shelves/{shelf_id}/roi")
def update_shelf_roi(
    shelf_id: int,
    req: RoiUpdateRequest,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    """Set or clear the shelf ROI. Changing the ROI invalidates comparisons with earlier snapshots."""
    shelf = db.query(Shelf).filter(Shelf.shelf_id == shelf_id).first()
    if not shelf:
        raise HTTPException(status_code=404, detail="Shelf not found")
    cam = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first()
    if cam:
        enforce_store_access(current_user, cam.store_id)
    previous = shelf.roi_polygon
    shelf.roi_polygon = req.polygon
    record_audit_event(db=db, action="shelf_roi_updated", actor_type="user", store_id=cam.store_id if cam else None,
                       user_id=current_user.user_id, resource_type="shelf", resource_id=str(shelf_id),
                       details={"previous": previous, "polygon": req.polygon}, commit=True)
    return {"shelf_id": shelf_id, "roi_polygon": shelf.roi_polygon}


@router.delete("/zones/{zone_id}")
def delete_zone(
    zone_id: int,
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    zone = db.query(ShelfZone).filter(ShelfZone.zone_id == zone_id).first()
    if not zone:
        raise HTTPException(status_code=404, detail="Zone not found")
    shelf = db.query(Shelf).filter(Shelf.shelf_id == zone.shelf_id).first()
    cam = db.query(Camera).filter(Camera.camera_id == shelf.camera_id).first() if shelf else None
    if cam:
        enforce_store_access(current_user, cam.store_id)
    from src.shelfwatcher.db.models import Detection, ShelfEvent
    if (db.query(Detection).filter(Detection.zone_id == zone_id).first()
            or db.query(ShelfEvent).filter(ShelfEvent.zone_id == zone_id).first()):
        raise HTTPException(status_code=409, detail="Zone is referenced by saved observations and cannot be deleted.")
    db.delete(zone)
    record_audit_event(db=db, action="shelf_zone_deleted", actor_type="user", store_id=cam.store_id if cam else None,
                       user_id=current_user.user_id, resource_type="shelf_zone", resource_id=str(zone_id),
                       details={"name": zone.name}, commit=True)
    return {"zone_id": zone_id, "deleted": True}


@router.get("/suppliers")
def list_suppliers(
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    q = db.query(Supplier)
    if current_user.store_id is not None:
        q = q.filter(Supplier.store_id == current_user.store_id)
    return [
        {
            "supplier_id": s.supplier_id,
            "store_id": s.store_id,
            "name": s.name,
            "email": s.email,
            "phone": s.phone,
            "sku_classes": s.sku_classes_json or [],
            "is_authorized": s.is_authorized,
        }
        for s in q.order_by(Supplier.supplier_id).all()
    ]


@router.post("/suppliers", status_code=201)
def create_supplier(
    req: SupplierCreateRequest,
    current_user: User = Depends(require_roles("Admin")),
    db: Session = Depends(get_db),
):
    store_id = current_user.store_id or 1
    sup = Supplier(
        store_id=store_id,
        name=req.name,
        email=req.email,
        phone=req.phone,
        sku_classes_json=req.sku_classes,
        is_authorized=req.is_authorized,
    )
    db.add(sup)
    db.flush()
    record_audit_event(
        db=db,
        action="supplier_created",
        actor_type="user",
        store_id=store_id,
        user_id=current_user.user_id,
        resource_type="supplier",
        resource_id=str(sup.supplier_id),
        details={"name": sup.name, "email": sup.email, "is_authorized": sup.is_authorized},
        commit=True,
    )
    return {"supplier_id": sup.supplier_id, "name": sup.name, "email": sup.email, "is_authorized": sup.is_authorized}


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(require_roles("Admin", "Manager")),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog)
    if current_user.store_id is not None:
        q = q.filter((AuditLog.store_id == current_user.store_id) | (AuditLog.store_id.is_(None)))
    logs = q.order_by(desc(AuditLog.audit_id)).limit(limit).all()
    return [
        {
            "audit_id": a.audit_id,
            "store_id": a.store_id,
            "user_id": a.user_id,
            "actor_type": a.actor_type,
            "action": a.action,
            "resource_type": a.resource_type,
            "resource_id": a.resource_id,
            "details": a.details_json,
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in logs
    ]
