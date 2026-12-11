"""Settings → Technical → Email Configuration: an administrator switches each
kind of notification email on or off for the company. The kinds and the check
every sender makes live in core/email_settings.py; this is the page's read and
save. Each save is one ``email_settings_changed`` auth event, old → new."""

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.auth.audit import EventType, log_auth_event
from api.v1.users.models import User
from core import email_settings
from core.db import safe_commit
from core.validators import field_error

from .models import EmailNotificationSetting
from .schemas import EmailKindSetting, EmailSettingsResponse, EmailSettingsUpdate


def _display_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    return (profile.full_name if profile and profile.full_name else None) or user.email


def _rows(db: Session, company_id: UUID) -> dict[str, EmailNotificationSetting]:
    rows = (
        db.query(EmailNotificationSetting)
        .filter(EmailNotificationSetting.company_id == company_id)
        .all()
    )
    return {r.category: r for r in rows}


def get_email_settings(db: Session, *, company_id: UUID) -> EmailSettingsResponse:
    rows = _rows(db, company_id)
    default = email_settings.default_enabled()
    latest = max(
        (r for r in rows.values() if r.updated_by_id is not None),
        key=lambda r: r.updated_at,
        default=None,
    )
    return EmailSettingsResponse(
        default_enabled=default,
        kinds=[
            EmailKindSetting(
                key=kind.key,
                area=kind.area,
                label=kind.label,
                description=kind.description,
                enabled=rows[kind.key].enabled if kind.key in rows else default,
                customized=kind.key in rows,
            )
            for kind in email_settings.KINDS
        ],
        updated_by_name=_display_name(db.get(User, latest.updated_by_id))
        if latest
        else None,
        updated_at=latest.updated_at if latest else None,
    )


def _on_off(enabled: bool) -> str:
    return "On" if enabled else "Off"


def update_email_settings(
    db: Session,
    *,
    company_id: UUID,
    payload: EmailSettingsUpdate,
    actor_id: UUID,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> EmailSettingsResponse:
    unknown = [k for k in payload.settings if k not in email_settings.KINDS_BY_KEY]
    if unknown:
        raise field_error("settings", f"Unknown email kind '{unknown[0]}'.")

    rows = _rows(db, company_id)
    default = email_settings.default_enabled()
    changes = []
    for kind in email_settings.KINDS:  # page order, so the audit reads the same
        if kind.key not in payload.settings:
            continue
        enabled = payload.settings[kind.key]
        row = rows.get(kind.key)
        before = row.enabled if row is not None else default
        if row is not None and row.enabled == enabled:
            continue
        if row is None:
            row = EmailNotificationSetting(company_id=company_id, category=kind.key)
            db.add(row)
        row.enabled = enabled
        row.updated_by_id = actor_id
        if before != enabled:
            changes.append(
                {
                    "field": f"{kind.area} — {kind.label}",
                    "from": _on_off(before),
                    "to": _on_off(enabled),
                }
            )
    if changes:
        log_auth_event(
            db,
            EventType.email_settings_changed,
            user_id=actor_id,
            ip_address=ip_address,
            user_agent=user_agent,
            detail={"changes": changes},
        )
    safe_commit(db)
    return get_email_settings(db, company_id=company_id)
