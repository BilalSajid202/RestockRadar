import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from src.shelfwatcher.api.routes.admin import router as admin_router
from src.shelfwatcher.api.routes.agents import router as agents_router
from src.shelfwatcher.api.routes.ai import router as ai_router
from src.shelfwatcher.api.routes.analytics import router as analytics_router
from src.shelfwatcher.api.routes.auth import router as auth_router
from src.shelfwatcher.api.routes.media import router as media_router
from src.shelfwatcher.api.routes.monitoring import router as monitoring_router
from src.shelfwatcher.api.routes.replay import router as replay_router
from src.shelfwatcher.api.routes.shelves import router as shelves_router
from src.shelfwatcher.config import settings
from src.shelfwatcher.db.session import engine
from src.shelfwatcher.models.registry import registry_report

logger = logging.getLogger(__name__)


def _log_model_status() -> None:
    try:
        report = registry_report()
    except FileNotFoundError as exc:
        logger.error("Model registry unavailable: %s", exc)
        return
    for issue in report["issues"]:
        logger.error("Model artifact problem: %s", issue)
    if report["ok"]:
        logger.info("Detector and classifier artifacts present and checksums verified.")


@asynccontextmanager
async def lifespan(_: FastAPI):
    _log_model_status()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Restock Radar API",
    description=(
        "Two-stage YOLO visible-shelf monitoring (generic product detector + SKU crop classifier), "
        "with a grounded GenAI assistant and human-approved agent workflows. Visible counts describe "
        "the camera view only; a disappearance is never treated as a sale."
    ),
    version="3.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

for router in (
    auth_router,
    shelves_router,
    monitoring_router,
    replay_router,
    media_router,
    analytics_router,
    admin_router,
    ai_router,
    agents_router,
):
    app.include_router(router)


@app.exception_handler(FileNotFoundError)
async def _missing_artifact(_: Request, exc: FileNotFoundError):
    logger.error("Missing artifact: %s", exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "A required model or data artifact is missing on the server. See server logs and /health."},
    )


@app.get("/")
def root():
    return {
        "status": "online",
        "service": "Restock Radar (visible shelf monitoring)",
        "detector_model_version": settings.detector_model_version,
        "classifier_model_version": settings.classifier_model_version,
        "inference_device": settings.inference_device,
    }


@app.get("/health")
def health():
    """Application health: database reachability and model artifact verification (no paths exposed)."""
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # reported, not hidden
        logger.error("Database health check failed: %s", exc)
        db_ok = False
    try:
        report = registry_report()
        models_ok, model_issues = report["ok"], report["issues"]
    except FileNotFoundError:
        models_ok, model_issues = False, ["model registry missing"]
    return {
        "status": "healthy" if db_ok and models_ok else "degraded",
        "database": "ok" if db_ok else "unreachable",
        "database_backend": "sqlite" if settings.is_sqlite else "postgresql",
        "models": "ok" if models_ok else "problem",
        "model_issues": model_issues,
        "detector_model_version": settings.detector_model_version,
        "classifier_model_version": settings.classifier_model_version,
        "inference_device": settings.inference_device,
    }
