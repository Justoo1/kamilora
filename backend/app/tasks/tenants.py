"""Many schools on one server (Phase 15): the hourly lifecycle job
(``api.v1.tenants.lifecycle``)."""

from app.celery_app import celery
from core.db import SessionLocal


@celery.task(name="app.tasks.tenants.lifecycle")
def lifecycle() -> int:
    from api.v1.tenants.lifecycle import run

    db = SessionLocal()
    try:
        return run(db)
    finally:
        db.close()
