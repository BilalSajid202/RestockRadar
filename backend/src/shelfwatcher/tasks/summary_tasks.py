from src.shelfwatcher.ai.summary_service import generate_operational_summary
from src.shelfwatcher.db.session import SessionLocal
from src.shelfwatcher.tasks.celery_app import celery_app


@celery_app.task(bind=True, max_retries=2, default_retry_delay=60)
def generate_scheduled_summary_task(self, store_id: int = 1, period: str = "daily", language: str = "en"):
    db = SessionLocal()
    try:
        return generate_operational_summary(
            db=db,
            store_id=store_id,
            period="weekly" if period == "weekly" else "daily",
            language="ur" if language == "ur" else "en",
        )
    except Exception as exc:
        raise self.retry(exc=exc)
    finally:
        db.close()
