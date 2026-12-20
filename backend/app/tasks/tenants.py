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


@celery.task(name="app.tasks.tenants.email_invoice")
def email_invoice(tnt_invoice_id: str) -> int:
    """A school's subscription invoice, with its PDF, to its administrators
    (``api.v1.tenants.billing.send_invoice_email``)."""
    from uuid import UUID

    from api.v1.tenants.billing import send_invoice_email

    db = SessionLocal()
    try:
        return send_invoice_email(db, UUID(tnt_invoice_id))
    finally:
        db.close()
