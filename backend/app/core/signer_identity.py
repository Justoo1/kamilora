"""Resolve a display name + job title for an e-signature, from the signer's
linked HR employee record where one exists.

Shared by every org-chart signature endpoint (hr, consultant_management) so a
signed PDF export can show "Name: ... / Title: ..." the way the old system
did (Odoo's `create_uid.employee_id.job_id.name`), without each module
reimplementing the Employee lookup.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.hr.models import Employee
from api.v1.users.models import User


def resolve_signer_identity(
    db: Session, *, user_id: UUID, company_id: UUID
) -> tuple[str, str | None]:
    """Returns (display_name, job_title). Falls back to the user's email with
    no title when they have no linked employee record in this tenant."""
    employee = (
        db.query(Employee)
        .filter(Employee.user_id == user_id, Employee.company_id == company_id)
        .first()
    )
    if employee:
        name = (
            employee.preferred_name or f"{employee.first_name} {employee.last_name}"
        ).strip()
        return name, employee.job_title

    user = db.query(User).filter(User.id == user_id).first()
    return (user.email if user else None), None
