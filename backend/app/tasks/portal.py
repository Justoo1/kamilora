"""Portal background work: emailing a published announcement to the
families it is for (``api.v1.portal.services.notices``)."""

from uuid import UUID

from app.celery_app import celery
from core.db import SessionLocal


@celery.task(name="app.tasks.portal.email_announcement")
def email_announcement(announcement_id: str, company_id: str) -> int:
    from api.v1.portal.services.notices import email_announcement as send

    db = SessionLocal()
    try:
        return send(db, UUID(announcement_id), UUID(company_id))
    finally:
        db.close()
