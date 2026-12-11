"""Due-date / overdue equipment notifications (spec §3.3).

Odoo defects fixed here: the recipient lookup is not re-run against an empty
record (so technicians actually receive notices), there is no stray
hard-coded debug block, and overdue equipment gets a weekly notice instead of
being silently ignored forever once its window has passed.
"""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from core.cache import publish_to_user
from core.db import safe_commit

from ..models import MtEquipment, MtNotificationLog, MtSettings

#: d = next_action_date - today, in days. 0 means "due today".
DEFAULT_NOTIFICATION_THRESHOLDS: list[int] = [60, 30, 7, 6, 5, 4, 3, 2, 1, 0]


def get_notification_thresholds(db: Session, *, company_id: UUID) -> list[int]:
    settings = db.query(MtSettings).filter(MtSettings.company_id == company_id).first()
    if settings is None or not settings.notification_thresholds:
        return list(DEFAULT_NOTIFICATION_THRESHOLDS)
    return [int(x) for x in settings.notification_thresholds.split(",") if x]


def update_notification_thresholds(
    db: Session, thresholds: list[int], *, company_id: UUID
) -> list[int]:
    settings = db.query(MtSettings).filter(MtSettings.company_id == company_id).first()
    value = ",".join(str(t) for t in sorted(set(thresholds), reverse=True))
    if settings is None:
        settings = MtSettings(company_id=company_id, notification_thresholds=value)
        db.add(settings)
    else:
        settings.notification_thresholds = value
    safe_commit(db)
    return get_notification_thresholds(db, company_id=company_id)


def _recipient_ids(db: Session, equipment: MtEquipment) -> set[UUID]:
    from api.v1.users.models import User

    from ..dependencies import user_has_permission

    recipients = {
        uid
        for uid in (equipment.technician_user_id, equipment.owner_user_id)
        if uid is not None
    }
    users = (
        db.query(User)
        .filter(User.company_id == equipment.company_id, User.active.is_(True))
        .all()
    )
    recipients |= {u.id for u in users if user_has_permission(db, u.id, "notify")}
    return recipients


def _notify(db: Session, equipment: MtEquipment, message: str) -> None:
    for user_id in _recipient_ids(db, equipment):
        publish_to_user(
            user_id,
            "notification",
            {
                "res_model": "maintenance_equipment",
                "res_id": str(equipment.id),
                "title": equipment.asset_number or equipment.name,
                "body": message,
            },
        )


def _already_sent(
    db: Session,
    equipment_id: UUID,
    *,
    kind: str,
    threshold_days: int | None,
    due_date: date,
) -> bool:
    return (
        db.query(MtNotificationLog.id)
        .filter(
            MtNotificationLog.equipment_id == equipment_id,
            MtNotificationLog.kind == kind,
            MtNotificationLog.threshold_days == threshold_days,
            MtNotificationLog.due_date == due_date,
        )
        .first()
        is not None
    )


def run_due_date_notifications(db: Session, *, company_id: UUID) -> int:
    """One company's worth of the daily due-date job. Returns how many
    notices were sent. Idempotent via `mt_notification_log`."""
    today = date.today()
    thresholds = set(get_notification_thresholds(db, company_id=company_id))
    sent = 0

    equipment_rows = (
        db.query(MtEquipment)
        .filter(
            MtEquipment.company_id == company_id,
            MtEquipment.active.is_(True),
            MtEquipment.next_action_date.isnot(None),
        )
        .all()
    )
    for equipment in equipment_rows:
        d = (equipment.next_action_date - today).days
        if d not in thresholds:
            continue
        if _already_sent(
            db,
            equipment.id,
            kind="due",
            threshold_days=d,
            due_date=equipment.next_action_date,
        ):
            continue

        label = equipment.asset_number or equipment.name
        if d == 1:
            message = (
                f"We have only 1 day left for Maintenance / service of {label}. "
                "Get a move on and make sure this is completed"
            )
        else:
            message = (
                f"Attention: Maintenance / service required for {label} in {d} "
                "days from today"
            )
        _notify(db, equipment, message)
        db.add(
            MtNotificationLog(
                equipment_id=equipment.id,
                kind="due",
                threshold_days=d,
                due_date=equipment.next_action_date,
                sent_on=today,
                company_id=company_id,
            )
        )
        sent += 1
    safe_commit(db)
    return sent


def run_overdue_reminders(db: Session, *, company_id: UUID) -> int:
    """Weekly sweep: equipment whose `next_action_date` has already passed.
    One notice per equipment per week (de-duped by ISO week via `due_date` +
    the current date rolled back to the Monday of this week)."""
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    sent = 0

    overdue = (
        db.query(MtEquipment)
        .filter(
            MtEquipment.company_id == company_id,
            MtEquipment.active.is_(True),
            MtEquipment.next_action_date.isnot(None),
            MtEquipment.next_action_date < today,
        )
        .all()
    )
    for equipment in overdue:
        if _already_sent(
            db, equipment.id, kind="overdue", threshold_days=None, due_date=week_start
        ):
            continue
        label = equipment.asset_number or equipment.name
        days_overdue = (today - equipment.next_action_date).days
        _notify(
            db,
            equipment,
            f"Overdue: {label} needed maintenance {days_overdue} day(s) ago.",
        )
        db.add(
            MtNotificationLog(
                equipment_id=equipment.id,
                kind="overdue",
                threshold_days=None,
                due_date=week_start,
                sent_on=today,
                company_id=company_id,
            )
        )
        sent += 1
    safe_commit(db)
    return sent
