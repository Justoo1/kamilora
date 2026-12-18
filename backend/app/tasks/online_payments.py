"""Online payments background work (``api.v1.online_payments``)."""

from app.celery_app import celery
from core.db import SessionLocal


@celery.task(name="app.tasks.online_payments.sweep")
def sweep() -> int:
    """Every ten minutes: ask the gateway about payments left pending (a
    webhook never reaches a development machine, and one can be lost), give
    up on old ones, flag interrupted bookings, follow pending refunds."""
    from api.v1.online_payments.services.confirm import sweep as run

    db = SessionLocal()
    try:
        return run(db)
    finally:
        db.close()
