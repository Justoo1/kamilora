"""Shared re-sign notification for company-wide org chart signatures.

Both the HR org chart (api.v1.hr) and the Consultant Management org chart
(api.v1.consultant_management) attest to a reporting structure as a whole, not a
single record — so there is no natural per-record Chatter thread to post a
mention into. Instead, whoever holds the `sign_org_chart` permission for the
relevant app is emailed directly whenever the underlying structure changes and
the previous signature is invalidated.
"""

from uuid import UUID

from sqlalchemy.orm import Session
from tasks.email import send_email_task

from api.v1.security_groups.models import SecurityGroup, UserGroup
from api.v1.users.models import User
from core.email_settings import ORG_CHART

SIGN_ORG_CHART_PERMISSION = "sign_org_chart"


def resolve_org_chart_signer_emails(
    db: Session, *, company_id: UUID, app_name: str
) -> list[str]:
    """Emails of users in `company_id` who hold `sign_org_chart` on `app_name`,
    plus company admins (who bypass permission checks everywhere else too)."""
    signer_group_ids = [
        g.id
        for g in db.query(SecurityGroup)
        .filter(SecurityGroup.app_name == app_name)
        .all()
        if SIGN_ORG_CHART_PERMISSION in (g.permissions or "").split(",")
    ]

    user_ids: set[UUID] = set()
    if signer_group_ids:
        rows = (
            db.query(UserGroup.user_id)
            .join(User, User.id == UserGroup.user_id)
            .filter(
                UserGroup.group_id.in_(signer_group_ids),
                User.company_id == company_id,
            )
            .all()
        )
        user_ids.update(r[0] for r in rows)

    admins = (
        db.query(User.id)
        .filter(User.company_id == company_id, User.is_admin.is_(True))
        .all()
    )
    user_ids.update(r[0] for r in admins)

    if not user_ids:
        return []
    rows = (
        db.query(User.email).filter(User.id.in_(user_ids), User.email.isnot(None)).all()
    )
    return [row[0] for row in rows if row[0]]


def notify_org_chart_needs_resign(
    db: Session, *, company_id: UUID, app_name: str, chart_label: str
) -> None:
    """Queue a re-sign email to everyone who can sign `chart_label`'s org chart.

    No-op if nobody currently holds the sign_org_chart permission for this app.
    """
    recipients = resolve_org_chart_signer_emails(
        db, company_id=company_id, app_name=app_name
    )
    if not recipients:
        return
    subject = f"{chart_label} org chart needs re-signing"
    body = (
        f"<p>The reporting structure on the <strong>{chart_label}</strong> org "
        "chart has changed, so its previous sign-off is no longer valid.</p>"
        "<p>Please review and re-sign the chart at your earliest convenience.</p>"
    )
    for email in recipients:
        send_email_task.delay(
            email, subject, body, category=ORG_CHART, company_id=str(company_id)
        )
