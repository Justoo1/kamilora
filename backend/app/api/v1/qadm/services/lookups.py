"""Lightweight cross-module lookups for QADM's pickers.

These used to call Study Radar's / Facility's own list functions, but both
built their filter as a raw ``f"%{q}%"`` — so typing ``%`` or ``_`` in the
picker matched every study (QADM-BUG-21). The query is kept here, small and
read-only, so the search goes through ``core/search.py::ilike_any`` (which
treats ``%``/``_`` literally) without editing those modules. The filters
mirror theirs: active studies that are not archived, and every room.
Gated by QADM's own `read` verb, not Study Radar's or Facility's: a QA
Auditor holding only `qadm` groups must be able to search a study or a room
without also needing an unrelated module's permission.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.search import ilike_any

from ..schemas import ReportOwnerLookupItem, RoomLookupItem, StudyLookupItem


def search_studies(
    db: Session, *, company_id: UUID, q: str | None
) -> list[StudyLookupItem]:
    from api.v1.study_radar.domain.state_machine import StudyState
    from api.v1.study_radar.models import Study

    query = db.query(Study.id, Study.study_number, Study.title).filter(
        Study.company_id == company_id,
        Study.is_active.is_(True),
        Study.state != StudyState.completed,
    )
    cond = ilike_any(q, Study.study_number, Study.title)
    if cond is not None:
        query = query.filter(cond)
    rows = query.order_by(Study.created_at.desc(), Study.id).limit(20).all()
    return [
        StudyLookupItem(id=r.id, study_number=r.study_number, title=r.title)
        for r in rows
    ]


def search_rooms(
    db: Session, *, company_id: UUID, q: str | None
) -> list[RoomLookupItem]:
    from api.v1.facility.models import Room

    query = db.query(Room.id, Room.name).filter(Room.company_id == company_id)
    cond = ilike_any(q, Room.name)
    if cond is not None:
        query = query.filter(cond)
    rows = query.order_by(func.lower(Room.name), Room.id).limit(20).all()
    return [RoomLookupItem(id=r.id, name=r.name) for r in rows]


def get_room(db: Session, *, company_id: UUID, room_id: UUID) -> RoomLookupItem | None:
    """A single room by id — for pre-filling an in-life audit's Room picker
    with a readable label, not just the bare id `Audit.room_id` carries.
    Same "don't require Facility's own permission" reasoning as search_rooms."""
    from api.v1.facility.models import Room

    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None:
        return None
    return RoomLookupItem(id=room.id, name=room.name)


#: Keeps the public API's vocabulary (what a document format actually
#: calls these roles) decoupled from the permission verb names in
#: permissions.py.
_OWNER_ROLE_VERBS = {
    "dm": "report_dm_action",
    "qa": "report_qa_action",
    "sd": "report_sd_action",
}


def search_report_owners(
    db: Session, *, company_id: UUID, role: str
) -> list[ReportOwnerLookupItem]:
    """Users eligible to be a document format's DM/QA/SD owner — i.e. who
    currently hold that role's review permission. See
    ``services/channel_sync.py::users_with_verb`` for why this is
    permission-based rather than tied to one literal group."""
    from .channel_sync import users_with_verb

    verb = _OWNER_ROLE_VERBS.get(role)
    if verb is None:
        return []
    users = users_with_verb(db, company_id=company_id, verb=verb)
    return [
        ReportOwnerLookupItem(
            id=u.id, email=u.email, full_name=u.profile.full_name if u.profile else None
        )
        for u in users
    ]
