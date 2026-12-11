"""Celery beat jobs for Maintenance (spec §3.3): daily preventive-request
generation, daily due-date notifications, weekly overdue reminders.

Each owns its own DB session (background jobs, no FastAPI request to hang a
`Depends` off) and loops every company, mirroring
`sequences/seed.py::seed_sequence_defaults`'s own per-company loop.
"""

from celery import shared_task

from core.db import SessionLocal


@shared_task(name="maintenance.generate_preventive_requests")
def generate_preventive_requests() -> dict:
    from api.v1.company.models import Company

    from .models import MtEquipment
    from .services.requests import generate_preventive_request_if_due

    db = SessionLocal()
    created = 0
    try:
        for (company_id,) in db.query(Company.id).all():
            equipment_rows = (
                db.query(MtEquipment)
                .filter(
                    MtEquipment.company_id == company_id,
                    MtEquipment.active.is_(True),
                    MtEquipment.period > 0,
                )
                .all()
            )
            for equipment in equipment_rows:
                if generate_preventive_request_if_due(
                    db, equipment, company_id=company_id
                ):
                    created += 1
    finally:
        db.close()
    return {"created": created}


@shared_task(name="maintenance.send_due_date_notifications")
def send_due_date_notifications() -> dict:
    from api.v1.company.models import Company

    from .services.notifications import run_due_date_notifications

    db = SessionLocal()
    sent = 0
    try:
        for (company_id,) in db.query(Company.id).all():
            sent += run_due_date_notifications(db, company_id=company_id)
    finally:
        db.close()
    return {"sent": sent}


@shared_task(name="maintenance.send_overdue_reminders")
def send_overdue_reminders() -> dict:
    from api.v1.company.models import Company

    from .services.notifications import run_overdue_reminders

    db = SessionLocal()
    sent = 0
    try:
        for (company_id,) in db.query(Company.id).all():
            sent += run_overdue_reminders(db, company_id=company_id)
    finally:
        db.close()
    return {"sent": sent}
