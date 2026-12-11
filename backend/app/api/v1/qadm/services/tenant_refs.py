"""Company-scoped existence checks for client-supplied foreign keys into
other tenants' rows (``users``, ``sr_study``, ``facility_rooms``) or into
QADM's own tables via a self-referential id (e.g. ``Deviation.recurrence_of_id``).

Every ``create_*``/``update_*`` across this module used to store these ids
via a bare constructor call or generic ``setattr`` loop with no check that
the referenced row actually belongs to the caller's own company — the same
gap found and fixed in the standalone ``deviation_tracker`` module (see its
``services/deviations.py::_validate_company_scoped_refs`` for the sibling
fix and the concrete harm: a cross-tenant id surviving into a notification/
auto-follow feature would silently tell a stranger in another company about
this one's data).

Lazy, function-local imports for the cross-module models (``Study``,
``Room``), matching this module's own ``services/lookups.py`` convention —
avoids a hard import-time dependency on Study Radar/Facility from every
caller of this file.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session


def require_company_scoped(
    db: Session, model: type, value: UUID | None, *, company_id: UUID, label: str
) -> None:
    """Raise 422 unless ``value`` is ``None`` or names a row of ``model``
    that belongs to ``company_id`` — a wrong-tenant id is indistinguishable
    from a nonexistent one, same as every other 404 in this module."""
    if value is None:
        return
    exists = (
        db.query(model.id)
        .filter(model.id == value, model.company_id == company_id)
        .first()
    )
    if exists is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "reference.not_found",
                "message": f"No {label} with that id exists in this company.",
            },
        )


def require_user_in_company(
    db: Session, user_id: UUID | None, *, company_id: UUID
) -> None:
    from api.v1.users.models import User

    require_company_scoped(db, User, user_id, company_id=company_id, label="user")


def require_study_in_company(
    db: Session, study_id: UUID | None, *, company_id: UUID
) -> None:
    from api.v1.study_radar.models import Study

    require_company_scoped(db, Study, study_id, company_id=company_id, label="study")


def require_room_in_company(
    db: Session, room_id: UUID | None, *, company_id: UUID
) -> None:
    from api.v1.facility.models import Room

    require_company_scoped(db, Room, room_id, company_id=company_id, label="room")


def require_deviation_in_company(
    db: Session, deviation_id: UUID | None, *, company_id: UUID
) -> None:
    from ..models import Deviation

    require_company_scoped(
        db, Deviation, deviation_id, company_id=company_id, label="deviation"
    )
