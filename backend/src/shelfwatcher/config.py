import os
from typing import List, Optional

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

_DEFAULT_JWT_SECRET = "dev-restock-radar-secret-key-change-in-prod"


class Settings(BaseSettings):
    # Application
    app_env: str = "development"
    sim_now: Optional[str] = None
    default_language: str = "en"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Database (PostgreSQL recommended; SQLite supported for local demos and tests)
    database_url: str = "postgresql://postgres:postgres@localhost:5432/shelfwatcher"

    # Two-stage YOLO model artifacts (relative to backend/ or absolute)
    detector_weights: str = "models/detector/v1/best.pt"
    classifier_weights: str = "models/classifier/v1/best.pt"
    class_mapping_path: str = "models/class_names.json"
    registry_path: str = "models/registry.json"
    detector_model_version: str = "detector-v1"
    classifier_model_version: str = "classifier-v1"

    # Inference defaults (starter values, not validated production thresholds).
    # Admins can override detector_confidence / sku_confidence at runtime via the settings table.
    detector_confidence: float = 0.25
    sku_confidence: float = 0.60
    detector_image_size: int = 640
    classifier_image_size: int = 224
    inference_device: str = "cpu"
    iou_nms: float = 0.50
    min_crop_size: int = 16
    crop_padding: float = 0.02

    # Ingestion and output paths
    annotated_output_dir: str = "data/annotated"
    raw_output_dir: str = "data/raw"
    crops_output_dir: str = "data/crops"
    replay_dir: str = "data/replay"
    frame_sample_interval_seconds: float = 1.0
    max_upload_mb: int = 100
    max_video_frames: int = 30
    save_crops: bool = False
    save_annotated_frames: bool = True
    enable_tracking: bool = False  # Tracking is not implemented; see docs/DECISIONS.md.
    local_camera_index: int = 0

    # Frame comparison and observational alerts
    count_change_tolerance: int = 0
    consistency_frames: int = 2
    unknown_rate_alert_threshold: float = 0.50

    # Auth and security
    jwt_secret_key: str = _DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480

    # Generative AI layer
    llm_provider: str = "gemini"  # gemini | mock (mock is also used when no API key is set)
    llm_model: str = "gemini-2.5-flash"
    llm_api_key: Optional[str] = None
    read_only_database_url: Optional[str] = None
    sql_max_rows: int = 50
    sql_timeout_seconds: int = 5

    # Agentic and email layer (human approval is always required before sending)
    smtp_enabled: bool = False
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from: str = "restockradar@local.store"
    approval_expiry_hours: int = 24

    # Celery background tasks (SQLAlchemy DB broker by default; no Redis required)
    celery_broker_url: Optional[str] = None
    celery_result_backend: Optional[str] = None
    daily_monitoring_hour_utc: int = 6

    model_config = SettingsConfigDict(
        env_file=(os.path.join(BACKEND_DIR, ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("detector_confidence", "sku_confidence", "iou_nms", "unknown_rate_alert_threshold")
    @classmethod
    def _unit_interval(cls, v: float) -> float:
        if not 0.0 <= v <= 1.0:
            raise ValueError("must be between 0.0 and 1.0")
        return v

    @field_validator("detector_image_size", "classifier_image_size", "min_crop_size", "max_upload_mb")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("must be a positive integer")
        return v

    @field_validator("consistency_frames")
    @classmethod
    def _at_least_one(cls, v: int) -> int:
        if v < 1:
            raise ValueError("must be >= 1")
        return v

    @model_validator(mode="after")
    def _production_secret(self) -> "Settings":
        if self.app_env.lower() == "production" and (
            self.jwt_secret_key == _DEFAULT_JWT_SECRET or len(self.jwt_secret_key) < 32
        ):
            raise ValueError("JWT_SECRET_KEY must be set to a unique 32+ character secret in production.")
        return self

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def resolve_path(self, path_value: str) -> str:
        """Resolve a configured path relative to backend/ if not already absolute."""
        if os.path.isabs(path_value):
            return path_value
        return os.path.abspath(os.path.join(BACKEND_DIR, path_value))


settings = Settings()
