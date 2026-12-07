import json
import logging
import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from src.shelfwatcher.auth.security import hash_password
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.models import (
    SKU,
    Camera,
    ModelRegistryEntry,
    Setting,
    Shelf,
    ShelfZone,
    Store,
    Supplier,
    User,
)
from src.shelfwatcher.db.session import Base, SessionLocal, engine

logger = logging.getLogger(__name__)

# Tables from the retired forecasting / auto-procurement architecture.
LEGACY_TABLES = [
    "agent_logs", "verifications", "outbound_emails", "approvals", "restock_tickets",
    "forecasts", "demand_series", "planogram", "sku_suppliers", "events",
]
LEGACY_VIEWS = ["v_forecasts", "v_tickets", "v_orders", "v_suppliers"]

DEMO_USERS = [
    ("admin@shelfwatcher.local", "Admin", "admin123"),
    ("manager@shelfwatcher.local", "Manager", "manager123"),
    ("staff@shelfwatcher.local", "Floor Staff", "staff123"),
    ("ml@shelfwatcher.local", "ML Engineer", "mlengineer123"),
    ("viewer@shelfwatcher.local", "Read-only", "viewer123"),
]


def _format_sku_display(class_name: str) -> tuple[str, str]:
    """Convert a snake_case class name (e.g. 'barilla_lasagne') into (display name, brand)."""
    parts = class_name.split("_")
    brand = parts[0].capitalize() if parts else ""
    display = " ".join(p.capitalize() for p in parts)
    return display, brand


def _drop_legacy_objects() -> None:
    """Drop tables/views left over from the retired forecasting architecture, if present."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    cascade = "" if settings.is_sqlite else " CASCADE"
    with engine.begin() as conn:
        for view in LEGACY_VIEWS:
            conn.execute(text(f"DROP VIEW IF EXISTS {view}{cascade}"))
        for tbl in LEGACY_TABLES:
            if tbl in existing:
                logger.warning("Dropping legacy table '%s' from retired forecasting scope", tbl)
                conn.execute(text(f"DROP TABLE IF EXISTS {tbl}{cascade}"))


def _apply_views() -> None:
    views_path = os.path.join(os.path.dirname(__file__), "views.sql")
    if not os.path.exists(views_path):
        return
    with open(views_path, "r", encoding="utf-8") as f:
        script = f.read()
    statements = [
        s.strip() for s in script.split(";")
        if s.strip() and not all(line.strip().startswith("--") for line in s.strip().splitlines())
    ]
    with engine.begin() as conn:
        for stmt in statements:
            conn.execute(text(stmt))


def _run_migrations() -> None:
    """Apply Alembic migrations so databases created by earlier versions gain new columns."""
    from alembic.config import Config

    from alembic import command

    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


def init_db(seed: bool = True, run_migrations: bool = True) -> None:
    """Create the schema, apply migrations and views, and optionally seed demo data."""
    _drop_legacy_objects()
    Base.metadata.create_all(bind=engine)
    if run_migrations:
        _run_migrations()
    _apply_views()
    if seed:
        seed_data()


def _ensure_users(db: Session, store: Store) -> None:
    for email, role, password in DEMO_USERS:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            db.add(User(store_id=store.store_id, email=email, role=role, language="en",
                        password_hash=hash_password(password)))
        elif not (user.password_hash or "").startswith("$2"):
            user.password_hash = hash_password(password)


def _ensure_sources_and_shelves(db: Session, store: Store) -> None:
    upload_cam = db.query(Camera).filter(Camera.store_id == store.store_id, Camera.source_type == "upload").first()
    if upload_cam is None:
        upload_cam = Camera(store_id=store.store_id, name="Primary Shelf Camera (Upload / Video)",
                            source_type="upload", is_active=True, status="ACTIVE")
        db.add(upload_cam)
        db.flush()

    if not db.query(Shelf).filter(Shelf.camera_id == upload_cam.camera_id).first():
        shelf = Shelf(camera_id=upload_cam.camera_id, name="Main Monitored Shelf A1",
                      location_label="Aisle 1", aisle="A1", level="Full")
        db.add(shelf)
        db.flush()
        db.add_all([
            ShelfZone(shelf_id=shelf.shelf_id, name="Upper Shelf",
                      polygon_json=[[0.0, 0.0], [1.0, 0.0], [1.0, 0.5], [0.0, 0.5]], normalized=True),
            ShelfZone(shelf_id=shelf.shelf_id, name="Lower Shelf",
                      polygon_json=[[0.0, 0.5], [1.0, 0.5], [1.0, 1.0], [0.0, 1.0]], normalized=True),
        ])

    replay_cam = db.query(Camera).filter(Camera.store_id == store.store_id, Camera.source_type == "replay").first()
    if replay_cam is None:
        replay_cam = Camera(store_id=store.store_id, name="Folder Replay (data/replay, edited demo frames)",
                            source_type="replay", url_enc=settings.replay_dir, is_active=True, status="ACTIVE")
        db.add(replay_cam)
        db.flush()

    if not db.query(Shelf).filter(Shelf.camera_id == replay_cam.camera_id).first():
        shelf = Shelf(camera_id=replay_cam.camera_id, name="Replay Demo Shelf R1",
                      location_label="Edited demo replay sequence", aisle="R1", level="Two-tier")
        db.add(shelf)
        db.flush()
        db.add_all([
            ShelfZone(shelf_id=shelf.shelf_id, name="Top Tier",
                      polygon_json=[[0.0, 0.0], [1.0, 0.0], [1.0, 0.52], [0.0, 0.52]], normalized=True),
            ShelfZone(shelf_id=shelf.shelf_id, name="Bottom Tier",
                      polygon_json=[[0.0, 0.52], [1.0, 0.52], [1.0, 1.0], [0.0, 1.0]], normalized=True),
        ])


def _ensure_skus(db: Session) -> None:
    class_map_path = settings.resolve_path(settings.class_mapping_path)
    if not os.path.exists(class_map_path):
        logger.warning("Class mapping not found at %s; SKU catalog not seeded", class_map_path)
        return
    with open(class_map_path, "r", encoding="utf-8") as f:
        classes = json.load(f).get("classifier_classes", [])
    existing = {s.class_name for s in db.query(SKU).all()}
    for cls_name in classes:
        if cls_name not in existing:
            display_name, brand = _format_sku_display(cls_name)
            db.add(SKU(class_name=cls_name, name_en=display_name, brand=brand, is_active=True))


def _ensure_model_registry(db: Session) -> None:
    reg_path = settings.resolve_path(settings.registry_path)
    if not os.path.exists(reg_path):
        logger.warning("Model registry not found at %s", reg_path)
        return
    with open(reg_path, "r", encoding="utf-8") as f:
        reg_data = json.load(f)
    for kind in ("detector", "classifier"):
        entry = reg_data.get(kind)
        if not entry:
            continue
        model_id = entry.get("model_id", f"{kind}-v1")
        row = db.query(ModelRegistryEntry).filter(ModelRegistryEntry.model_id == model_id).first()
        metrics = {"data_origin": entry.get("data_origin", "public_dataset"), **(entry.get("metrics") or {})}
        if row is None:
            db.add(ModelRegistryEntry(
                model_id=model_id, model_type=kind, version=entry.get("version", "v1"),
                artifact_path=entry.get("weights", ""), checksum=entry.get("checksum_sha256"),
                dataset_info=entry.get("dataset"), metrics_json=metrics,
                class_map_path=entry.get("class_map_path"),
            ))
        else:
            row.metrics_json = metrics


def _ensure_settings(db: Session) -> None:
    defaults = {
        "detector_confidence": settings.detector_confidence,
        "sku_confidence": settings.sku_confidence,
        "unknown_rate_alert_threshold": settings.unknown_rate_alert_threshold,
        "consistency_frames": settings.consistency_frames,
        "count_change_tolerance": settings.count_change_tolerance,
    }
    for key, value in defaults.items():
        if not db.query(Setting).filter(Setting.key == key).first():
            db.add(Setting(key=key, value=value, scope="vision"))


def _ensure_supplier(db: Session, store: Store) -> None:
    if not db.query(Supplier).filter(Supplier.store_id == store.store_id).first():
        db.add(Supplier(
            store_id=store.store_id, name="FreshBev & Grocery Distributors (demo)",
            email="supply@freshbev.example", phone="+1-555-0142",
            sku_classes_json=["nestle_water", "redbull_energydrink", "monster_energydrink", "lays_classic"],
            is_authorized=True,
        ))


def seed_data() -> None:
    """Idempotently ensure the demo store, users, sources, shelves, zones, SKUs, registry, and settings."""
    db = SessionLocal()
    try:
        store = db.query(Store).order_by(Store.store_id).first()
        if store is None:
            store = Store(name="Restock Radar Demo Store", timezone="UTC", default_language="en")
            db.add(store)
            db.flush()
        _ensure_users(db, store)
        _ensure_sources_and_shelves(db, store)
        _ensure_skus(db)
        _ensure_model_registry(db)
        _ensure_settings(db)
        _ensure_supplier(db, store)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db(seed=True)
    logger.info("Database initialised and seeded.")
