from src.shelfwatcher.agents.tools.camera_tools import (
    execute_recheck_by_id,
    run_due_rechecks,
)
from src.shelfwatcher.db.session import SessionLocal
from src.shelfwatcher.tasks.celery_app import celery_app


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30)
def execute_camera_recheck(self, recheck_id: int):
    db = SessionLocal()
    try:
        return execute_recheck_by_id(db=db, recheck_id=recheck_id)
    except Exception as exc:
        raise self.retry(exc=exc)
    finally:
        db.close()


@celery_app.task
def run_due_rechecks_task():
    """Beat task: execute every scheduled recheck whose time has passed (idempotent per recheck)."""
    db = SessionLocal()
    try:
        return run_due_rechecks(db=db)
    finally:
        db.close()
