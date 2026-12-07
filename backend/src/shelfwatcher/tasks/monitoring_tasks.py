from src.shelfwatcher.agents.workflows.daily_monitoring import (
    run_daily_monitoring_workflow,
)
from src.shelfwatcher.db.session import SessionLocal
from src.shelfwatcher.tasks.celery_app import celery_app


@celery_app.task(bind=True, max_retries=2, default_retry_delay=60)
def run_daily_monitoring_task(self, store_id: int = 1):
    db = SessionLocal()
    try:
        return run_daily_monitoring_workflow(db=db, store_id=store_id)
    except Exception as exc:
        raise self.retry(exc=exc)
    finally:
        db.close()
