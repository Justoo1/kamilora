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


@celery.task(name="app.tasks.tenants.export_school")
def export_school(export_id: str) -> None:
    """A school's full export (``api.v1.tenants.export.write``)."""
    from uuid import UUID

    from api.v1.tenants.export import write

    db = SessionLocal()
    try:
        write(db, UUID(export_id))
    finally:
        db.close()


@celery.task(name="app.tasks.tenants.delete_school")
def delete_school(account_id: str, actor_id: str | None = None) -> bool:
    """A closed school's data, deleted for good
    (``api.v1.tenants.closing.delete_school``)."""
    from uuid import UUID

    from api.v1.tenants.closing import delete_school as run

    db = SessionLocal()
    try:
        return run(db, UUID(account_id), UUID(actor_id) if actor_id else None)
    finally:
        db.close()
