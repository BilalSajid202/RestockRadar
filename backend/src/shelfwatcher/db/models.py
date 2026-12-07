from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from src.shelfwatcher.db.session import Base, UTCDateTime


def utcnow():
    return datetime.now(timezone.utc)


class Store(Base):
    __tablename__ = "stores"

    store_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    timezone = Column(String(100), default="UTC")
    default_language = Column(String(10), default="en")

    cameras = relationship("Camera", back_populates="store")
    users = relationship("User", back_populates="store")


class User(Base):
    __tablename__ = "users"

    user_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=True)
    email = Column(String(255), unique=True, nullable=False)
    role = Column(String(50), nullable=False)  # Admin, Manager, Floor Staff, ML Engineer, Read-only
    language = Column(String(10), default="en")
    password_hash = Column(String(255), nullable=False)
    created_at = Column(UTCDateTime(), default=utcnow)

    store = relationship("Store", back_populates="users")


class Camera(Base):
    __tablename__ = "cameras"

    camera_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False)
    name = Column(String(255), nullable=False)
    source_type = Column(String(50), nullable=False)  # upload, video, replay, camera
    url_enc = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    status = Column(String(50), default="ACTIVE")
    last_seen = Column(UTCDateTime(), nullable=True)

    store = relationship("Store", back_populates="cameras")
    shelves = relationship("Shelf", back_populates="camera")
    frames = relationship("Frame", back_populates="camera")


class Shelf(Base):
    __tablename__ = "shelves"

    shelf_id = Column(Integer, primary_key=True, autoincrement=True)
    camera_id = Column(Integer, ForeignKey("cameras.camera_id"), nullable=False)
    name = Column(String(255), nullable=False)
    location_label = Column(String(255), nullable=True)
    aisle = Column(String(100), nullable=True)
    level = Column(String(50), nullable=True)
    roi_polygon = Column(JSON, nullable=True)  # Optional ROI polygon [[x, y], ...]

    camera = relationship("Camera", back_populates="shelves")
    zones = relationship("ShelfZone", back_populates="shelf")
    snapshots = relationship("ShelfSnapshot", back_populates="shelf")
    events = relationship("ShelfEvent", back_populates="shelf")
    alerts = relationship("Alert", back_populates="shelf")


class ShelfZone(Base):
    __tablename__ = "shelf_zones"

    zone_id = Column(Integer, primary_key=True, autoincrement=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=False)
    name = Column(String(100), nullable=False)
    polygon_json = Column(JSON, nullable=False)
    normalized = Column(Boolean, default=True)

    shelf = relationship("Shelf", back_populates="zones")


class SKU(Base):
    __tablename__ = "skus"

    sku_id = Column(Integer, primary_key=True, autoincrement=True)
    class_name = Column(String(120), unique=True, nullable=False)
    name_en = Column(String(255), nullable=False)
    brand = Column(String(100), nullable=True)
    variant = Column(String(100), nullable=True)
    pack_size = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True)


class Frame(Base):
    __tablename__ = "frames"

    frame_id = Column(Integer, primary_key=True, autoincrement=True)
    camera_id = Column(Integer, ForeignKey("cameras.camera_id"), nullable=False, index=True)
    captured_at = Column(UTCDateTime(), default=utcnow, index=True)
    path = Column(Text, nullable=False)
    sha256 = Column(String(64), nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    valid_flag = Column(Boolean, default=True)
    quality_score = Column(Float, nullable=True)
    quality_json = Column(JSON, nullable=True)
    source = Column(String(50), default="upload")  # upload, video, replay, camera
    data_origin = Column(String(50), default="local_test")  # public_dataset, local_test, real_store

    camera = relationship("Camera", back_populates="frames")
    detections = relationship("Detection", back_populates="frame")


class Detection(Base):
    __tablename__ = "detections"

    detection_id = Column(Integer, primary_key=True, autoincrement=True)
    frame_id = Column(Integer, ForeignKey("frames.frame_id"), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=True)
    zone_id = Column(Integer, ForeignKey("shelf_zones.zone_id"), nullable=True, index=True)
    bbox = Column(JSON, nullable=False)  # [x1, y1, x2, y2] in full-frame pixel coordinates
    bbox_norm = Column(JSON, nullable=True)  # [x1, y1, x2, y2] normalized
    detector_confidence = Column(Float, nullable=False)
    predicted_class = Column(String(120), nullable=False)  # SKU class name or "UNKNOWN"
    sku_id = Column(Integer, ForeignKey("skus.sku_id"), nullable=True, index=True)
    classifier_confidence = Column(Float, nullable=False)
    is_unknown = Column(Boolean, default=False)
    crop_valid = Column(Boolean, default=True)
    crop_reason = Column(Text, nullable=True)
    raw_classifier_class = Column(String(120), nullable=True)
    unknown_reason = Column(Text, nullable=True)
    top_k_json = Column(JSON, nullable=True)
    detector_version = Column(String(50), nullable=True)
    classifier_version = Column(String(50), nullable=True)

    frame = relationship("Frame", back_populates="detections")


class ShelfSnapshot(Base):
    __tablename__ = "shelf_snapshots"

    snapshot_id = Column(Integer, primary_key=True, autoincrement=True)
    frame_id = Column(Integer, ForeignKey("frames.frame_id"), nullable=True, index=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=False, index=True)
    captured_at = Column(UTCDateTime(), default=utcnow, index=True)
    total_detected = Column(Integer, default=0)
    total_classified = Column(Integer, default=0)
    unknown_count = Column(Integer, default=0)
    counts_json = Column(JSON, default=dict)  # {sku_class: visible_count}
    zone_occupancy_json = Column(JSON, default=dict)
    annotated_path = Column(Text, nullable=True)
    detector_version = Column(String(50), nullable=True)
    classifier_version = Column(String(50), nullable=True)
    data_origin = Column(String(50), default="local_test")
    source_type = Column(String(50), nullable=True)  # upload, video, replay, camera
    inference_json = Column(JSON, nullable=True)  # thresholds, device, latency, image size
    comparison_json = Column(JSON, nullable=True)  # comparability verdict vs previous snapshot

    shelf = relationship("Shelf", back_populates="snapshots")


class ShelfEvent(Base):
    __tablename__ = "shelf_events"

    event_id = Column(Integer, primary_key=True, autoincrement=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=False, index=True)
    zone_id = Column(Integer, ForeignKey("shelf_zones.zone_id"), nullable=True, index=True)
    sku_id = Column(Integer, ForeignKey("skus.sku_id"), nullable=True, index=True)
    sku_class = Column(String(120), nullable=True)
    event_type = Column(String(50), nullable=False, index=True)  # possible_addition, possible_removal, count_changed, zone_empty, unknown_detected, low_quality_frame
    before_count = Column(Integer, default=0)
    after_count = Column(Integer, default=0)
    evidence_json = Column(JSON, nullable=True)
    occurred_at = Column(UTCDateTime(), default=utcnow, index=True)

    shelf = relationship("Shelf", back_populates="events")


class Alert(Base):
    __tablename__ = "alerts"

    alert_id = Column(Integer, primary_key=True, autoincrement=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=False, index=True)
    snapshot_id = Column(Integer, ForeignKey("shelf_snapshots.snapshot_id"), nullable=True)
    frame_id = Column(Integer, ForeignKey("frames.frame_id"), nullable=True)
    alert_type = Column(String(50), nullable=False)  # zone_empty, sku_not_visible, high_unknown_rate, low_quality_frame, camera_recheck_failed
    severity = Column(String(20), default="INFO")  # INFO, WARNING
    message = Column(Text, nullable=False)
    evidence_json = Column(JSON, nullable=True)
    acknowledged = Column(Boolean, default=False)
    acknowledged_by = Column(String(120), nullable=True)
    acknowledged_at = Column(UTCDateTime(), nullable=True)
    dismissed = Column(Boolean, default=False)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)

    shelf = relationship("Shelf", back_populates="alerts")


class ModelRegistryEntry(Base):
    __tablename__ = "model_registry"

    id = Column(Integer, primary_key=True, autoincrement=True)
    model_id = Column(String(100), nullable=False)
    model_type = Column(String(50), nullable=False)  # detector | classifier
    version = Column(String(50), nullable=False)
    artifact_path = Column(Text, nullable=False)
    checksum = Column(String(128), nullable=True)
    dataset_info = Column(Text, nullable=True)
    metrics_json = Column(JSON, nullable=True)
    class_map_path = Column(Text, nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow)


class Setting(Base):
    __tablename__ = "settings"

    key = Column(String(100), primary_key=True)
    value = Column(JSON, nullable=False)
    scope = Column(String(50), default="system")
    updated_at = Column(UTCDateTime(), default=utcnow)


class Supplier(Base):
    __tablename__ = "suppliers"

    supplier_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), nullable=False)
    phone = Column(String(50), nullable=True)
    sku_classes_json = Column(JSON, default=list)
    is_authorized = Column(Boolean, default=True)
    created_at = Column(UTCDateTime(), default=utcnow)


class Ticket(Base):
    __tablename__ = "tickets"

    ticket_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=False, index=True)
    zone_id = Column(Integer, ForeignKey("shelf_zones.zone_id"), nullable=True)
    snapshot_id = Column(Integer, ForeignKey("shelf_snapshots.snapshot_id"), nullable=True)
    issue_type = Column(String(80), nullable=False)  # zone_empty, low_visibility, high_unknown_rate, camera_failure
    description = Column(Text, nullable=False)
    priority = Column(String(20), default="MEDIUM")  # LOW, MEDIUM, HIGH, CRITICAL
    status = Column(String(30), default="open", index=True)  # open, in_progress, resolved, closed
    assigned_to_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    dedup_key = Column(String(160), nullable=True, index=True)
    evidence_json = Column(JSON, nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)
    updated_at = Column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class AgentTask(Base):
    __tablename__ = "agent_tasks"

    task_id = Column(String(64), primary_key=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    task_type = Column(String(80), nullable=False)
    status = Column(String(30), default="pending", index=True)  # pending, running, waiting_approval, completed, failed
    input_json = Column(JSON, nullable=True)
    output_json = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    idempotency_key = Column(String(128), unique=True, nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)
    updated_at = Column(UTCDateTime(), default=utcnow, onupdate=utcnow)
    completed_at = Column(UTCDateTime(), nullable=True)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    approval_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    agent_task_id = Column(String(64), ForeignKey("agent_tasks.task_id"), nullable=True, index=True)
    requested_action = Column(String(100), nullable=False)
    action_params_json = Column(JSON, nullable=False)
    evidence_json = Column(JSON, nullable=True)
    requesting_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    approving_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    status = Column(String(30), default="pending", index=True)  # pending, approved, rejected, expired
    decision_comment = Column(Text, nullable=True)
    expires_at = Column(UTCDateTime(), nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)
    decided_at = Column(UTCDateTime(), nullable=True)


class EmailLog(Base):
    __tablename__ = "email_logs"

    email_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    approval_id = Column(Integer, ForeignKey("approval_requests.approval_id"), nullable=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.supplier_id"), nullable=True)
    recipient_email = Column(String(255), nullable=False)
    subject = Column(String(500), nullable=False)
    body = Column(Text, nullable=False)
    status = Column(String(30), default="draft", index=True)  # draft, pending_approval, approved, sent, failed, rejected
    idempotency_key = Column(String(128), unique=True, nullable=True)
    error_message = Column(Text, nullable=True)
    sent_at = Column(UTCDateTime(), nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)


class ScheduledRecheck(Base):
    __tablename__ = "scheduled_rechecks"

    recheck_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    shelf_id = Column(Integer, ForeignKey("shelves.shelf_id"), nullable=False, index=True)
    camera_id = Column(Integer, ForeignKey("cameras.camera_id"), nullable=False)
    celery_task_id = Column(String(128), nullable=True)
    scheduled_for = Column(UTCDateTime(), nullable=False, index=True)
    timezone = Column(String(100), default="UTC")
    status = Column(String(30), default="scheduled", index=True)  # scheduled, running, completed, failed, cancelled
    previous_snapshot_id = Column(Integer, ForeignKey("shelf_snapshots.snapshot_id"), nullable=True)
    result_snapshot_id = Column(Integer, ForeignKey("shelf_snapshots.snapshot_id"), nullable=True)
    comparison_summary_json = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow)
    executed_at = Column(UTCDateTime(), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    audit_id = Column(Integer, primary_key=True, autoincrement=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    actor_type = Column(String(30), default="system")  # user, agent, system, celery
    action = Column(String(120), nullable=False, index=True)
    resource_type = Column(String(80), nullable=True)
    resource_id = Column(String(80), nullable=True)
    details_json = Column(JSON, nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    session_id = Column(String(64), primary_key=True)
    store_id = Column(Integer, ForeignKey("stores.store_id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.user_id"), nullable=True)
    language = Column(String(10), default="en")
    title = Column(String(255), nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow)
    updated_at = Column(UTCDateTime(), default=utcnow, onupdate=utcnow)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    message_id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(String(64), ForeignKey("chat_sessions.session_id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # user, assistant, system
    content = Column(Text, nullable=False)
    language = Column(String(10), default="en")
    sql_query = Column(Text, nullable=True)
    evidence_json = Column(JSON, nullable=True)
    created_at = Column(UTCDateTime(), default=utcnow, index=True)
