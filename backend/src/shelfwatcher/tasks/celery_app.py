"""
Celery application. Uses the SQLAlchemy/database broker by default so no Redis is required.

Windows (no fork):
    celery -A src.shelfwatcher.tasks.celery_app worker --pool=solo --loglevel=info
    celery -A src.shelfwatcher.tasks.celery_app beat --loglevel=info
"""
from celery import Celery
from celery.schedules import crontab

from src.shelfwatcher.config import settings

broker_url = settings.celery_broker_url or f"sqla+{settings.database_url}"
result_backend = settings.celery_result_backend or f"db+{settings.database_url}"

celery_app = Celery(
    "restock_radar",
    broker=broker_url,
    backend=result_backend,
    include=[
        "src.shelfwatcher.tasks.camera_tasks",
        "src.shelfwatcher.tasks.monitoring_tasks",
        "src.shelfwatcher.tasks.summary_tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=120,
    task_time_limit=180,
    beat_schedule={
        "run-due-camera-rechecks": {
            "task": "src.shelfwatcher.tasks.camera_tasks.run_due_rechecks_task",
            "schedule": 60.0,
        },
        "daily-monitoring": {
            "task": "src.shelfwatcher.tasks.monitoring_tasks.run_daily_monitoring_task",
            "schedule": crontab(hour=settings.daily_monitoring_hour_utc, minute=0),
            "kwargs": {"store_id": 1},
        },
        "daily-summary": {
            "task": "src.shelfwatcher.tasks.summary_tasks.generate_scheduled_summary_task",
            "schedule": crontab(hour=settings.daily_monitoring_hour_utc, minute=15),
            "kwargs": {"store_id": 1, "period": "daily", "language": "en"},
        },
    },
)
