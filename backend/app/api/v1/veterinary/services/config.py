"""Configuration: settings, care types, clinical signs, round rooms, and the
small option lists the forms pick from."""

from __future__ import annotations

import re
from datetime import time
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import register_constraint_message, safe_commit
from core.validators import field_error, name_taken, normalize_name

from ..models import (
    VetCareType,
    VetCase,
    VetClinicalSign,
    VetObservationSign,
    VetRoundRoom,
    VetSettings,
)
from ..schemas import (
    CareTypeCreate,
    CareTypeUpdate,
    ClinicalSignBase,
    ClinicalSignUpdate,
    MedicineOption,
    NamedRef,
    RoundRoomCreate,
    RoundRoomResponse,
    RoundRoomUpdate,
    SettingsResponse,
    SettingsUpdate,
)
from .common import (
    get_scoped,
    ilike_any,
    named,
    resolve_company_user,
    user_ref,
)

# The DB backstops behind the service checks below (CB-19): if two saves race
# past the check, the 409 still says what to fix.
register_constraint_message(
    "uq_vet_care_type_code", "A care type with this code already exists."
)
register_constraint_message(
    "uq_vet_clinical_sign_name", "A clinical sign with this name already exists."
)
register_constraint_message("uq_vet_round_room", "This room already has daily rounds.")

DEFAULT_ROUND_TIME = time(10, 0)


class EffectiveSettings:
    """Settings with defaults filled in, whether or not a row exists."""

    def __init__(self, row: VetSettings | None):
        self.endpoint_warn_score = row.endpoint_warn_score if row else 6
        self.endpoint_critical_score = row.endpoint_critical_score if row else 10
        self.weight_loss_warn_pct = (
            Decimal(row.weight_loss_warn_pct) if row else Decimal(15)
        )
        self.weight_loss_critical_pct = (
            Decimal(row.weight_loss_critical_pct) if row else Decimal(20)
        )
        self.round_due_time = (
            row.round_due_time if row else None
        ) or DEFAULT_ROUND_TIME
        self.notify_study_director = row.notify_study_director if row else True
        self.default_assignee_id = row.default_assignee_id if row else None


def _settings_row(db: Session, company_id: UUID) -> VetSettings | None:
    return db.query(VetSettings).filter(VetSettings.company_id == company_id).first()


def get_settings(db: Session, *, company_id: UUID) -> EffectiveSettings:
    return EffectiveSettings(_settings_row(db, company_id))


def settings_response(db: Session, *, company_id: UUID) -> SettingsResponse:
    s = get_settings(db, company_id=company_id)
    assignee = None
    if s.default_assignee_id:
        from api.v1.users.models import User

        assignee = user_ref(
            db.query(User).filter(User.id == s.default_assignee_id).first()
        )
    return SettingsResponse(
        endpoint_warn_score=s.endpoint_warn_score,
        endpoint_critical_score=s.endpoint_critical_score,
        weight_loss_warn_pct=s.weight_loss_warn_pct,
        weight_loss_critical_pct=s.weight_loss_critical_pct,
        round_due_time=s.round_due_time,
        notify_study_director=s.notify_study_director,
        default_assignee=assignee,
    )


def update_settings(
    db: Session, data: SettingsUpdate, *, company_id: UUID
) -> SettingsResponse:
    row = _settings_row(db, company_id)
    if row is None:
        row = VetSettings(company_id=company_id)
        db.add(row)
    current = EffectiveSettings(row if row.id else None)
    values = data.model_dump(exclude_unset=True)
    if "default_assignee_id" in values:
        resolve_company_user(db, values["default_assignee_id"], company_id=company_id)

    warn = values.get("endpoint_warn_score", current.endpoint_warn_score)
    critical = values.get("endpoint_critical_score", current.endpoint_critical_score)
    if critical <= warn:
        raise field_error(
            "endpoint_critical_score",
            "Critical score must be higher than the watch score.",
        )
    w_warn = values.get("weight_loss_warn_pct", current.weight_loss_warn_pct)
    w_crit = values.get("weight_loss_critical_pct", current.weight_loss_critical_pct)
    if w_crit <= w_warn:
        raise field_error(
            "weight_loss_critical_pct",
            "Critical weight loss must be higher than the watch weight loss.",
        )

    row.endpoint_warn_score = warn
    row.endpoint_critical_score = critical
    row.weight_loss_warn_pct = w_warn
    row.weight_loss_critical_pct = w_crit
    row.round_due_time = values.get("round_due_time", current.round_due_time)
    row.notify_study_director = values.get(
        "notify_study_director", current.notify_study_director
    )
    if "default_assignee_id" in values:
        row.default_assignee_id = values["default_assignee_id"]
    elif row.default_assignee_id is None:
        row.default_assignee_id = current.default_assignee_id
    safe_commit(db)
    return settings_response(db, company_id=company_id)


# ── Care types ───────────────────────────────────────────────────────────


def list_care_types(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[VetCareType]:
    query = db.query(VetCareType).filter(VetCareType.company_id == company_id)
    if not include_inactive:
        query = query.filter(VetCareType.active.is_(True))
    match = ilike_any(q, VetCareType.name, VetCareType.code)
    if match is not None:
        query = query.filter(match)
    return query.order_by(VetCareType.sequence, VetCareType.name, VetCareType.id).all()


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "type"


def _check_care_type_name(
    db: Session, name: str, *, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    """Names that differ only by case or spacing are the same name (CB-13)."""
    if name_taken(
        db,
        VetCareType.name,
        name,
        scope=(VetCareType.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=VetCareType.id,
    ):
        raise field_error(
            "name", f"A care type named '{name}' already exists.", status_code=409
        )


def create_care_type(
    db: Session, data: CareTypeCreate, *, company_id: UUID
) -> VetCareType:
    name = normalize_name(data.name) or ""
    _check_care_type_name(db, name, company_id=company_id)
    code = _slug(data.code or name)
    holder = (
        db.query(VetCareType)
        .filter(VetCareType.company_id == company_id, VetCareType.code == code)
        .first()
    )
    if holder is not None:
        raise field_error(
            "code" if data.code else "name",
            f"Code '{code}' is already used by the care type '{holder.name}'.",
            status_code=409,
        )
    row = VetCareType(
        company_id=company_id,
        code=code,
        **{**data.model_dump(exclude={"code"}), "name": name},
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_care_type(
    db: Session, care_type_id: UUID, data: CareTypeUpdate, *, company_id: UUID
) -> VetCareType:
    row = get_scoped(
        db, VetCareType, care_type_id, company_id=company_id, label="Care type"
    )
    values = data.model_dump(exclude_unset=True)
    if "name" in values:
        values["name"] = normalize_name(values["name"])
        if not values["name"]:
            raise field_error("name", "Name is required.")
        _check_care_type_name(
            db, values["name"], company_id=company_id, exclude_id=row.id
        )
    for key in ("default_priority", "is_clinical", "sequence", "active"):
        if key in values and values[key] is None:
            raise field_error(key, f"{key.replace('_', ' ').capitalize()} is required.")
    for key, value in values.items():
        setattr(row, key, value)
    safe_commit(db)
    db.refresh(row)
    return row


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def delete_care_type(db: Session, care_type_id: UUID, *, company_id: UUID) -> None:
    row = get_scoped(
        db, VetCareType, care_type_id, company_id=company_id, label="Care type"
    )
    used = (
        db.query(func.count(VetCase.id)).filter(VetCase.care_type_id == row.id).scalar()
    )
    if used:
        raise HTTPException(
            status_code=409,
            detail=(
                f"'{row.name}' is used by {_plural(used, 'case')} and can't be "
                "deleted."
                + (" Deactivate it instead." if row.active else " It stays inactive.")
            ),
        )
    db.delete(row)
    safe_commit(db)


# ── Clinical signs ───────────────────────────────────────────────────────


def list_signs(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[VetClinicalSign]:
    query = db.query(VetClinicalSign).filter(VetClinicalSign.company_id == company_id)
    if not include_inactive:
        query = query.filter(VetClinicalSign.active.is_(True))
    match = ilike_any(q, VetClinicalSign.name, VetClinicalSign.category)
    if match is not None:
        query = query.filter(match)
    return query.order_by(
        VetClinicalSign.sequence, VetClinicalSign.name, VetClinicalSign.id
    ).all()


def _check_sign_name(
    db: Session, name: str, *, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        VetClinicalSign.name,
        name,
        scope=(VetClinicalSign.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=VetClinicalSign.id,
    ):
        raise field_error(
            "name", f"A clinical sign named '{name}' already exists.", status_code=409
        )


def create_sign(
    db: Session, data: ClinicalSignBase, *, company_id: UUID
) -> VetClinicalSign:
    name = normalize_name(data.name) or ""
    _check_sign_name(db, name, company_id=company_id)
    row = VetClinicalSign(company_id=company_id, **{**data.model_dump(), "name": name})
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_sign(
    db: Session, sign_id: UUID, data: ClinicalSignUpdate, *, company_id: UUID
) -> VetClinicalSign:
    row = get_scoped(
        db, VetClinicalSign, sign_id, company_id=company_id, label="Clinical sign"
    )
    values = data.model_dump(exclude_unset=True)
    if "name" in values:
        values["name"] = normalize_name(values["name"])
        if not values["name"]:
            raise field_error("name", "Name is required.")
        _check_sign_name(db, values["name"], company_id=company_id, exclude_id=row.id)
    for key in ("category", "default_severity", "is_critical", "sequence", "active"):
        if key in values and values[key] is None:
            raise field_error(key, f"{key.replace('_', ' ').capitalize()} is required.")
    for key, value in values.items():
        setattr(row, key, value)
    safe_commit(db)
    db.refresh(row)
    return row


def delete_sign(db: Session, sign_id: UUID, *, company_id: UUID) -> None:
    row = get_scoped(
        db, VetClinicalSign, sign_id, company_id=company_id, label="Clinical sign"
    )
    used = (
        db.query(func.count(VetObservationSign.id))
        .filter(VetObservationSign.sign_id == row.id)
        .scalar()
    )
    if used:
        raise HTTPException(
            status_code=409,
            detail=(
                f"'{row.name}' is recorded on {_plural(used, 'report')} and can't "
                "be deleted."
                + (" Deactivate it instead." if row.active else " It stays inactive.")
            ),
        )
    db.delete(row)
    safe_commit(db)


# ── Round rooms ──────────────────────────────────────────────────────────


def _room_animal_counts(
    db: Session, company_id: UUID, room_ids: list[UUID]
) -> dict[UUID, int]:
    from api.v1.test_management.models import Location, TestSystem

    if not room_ids:
        return {}
    rows = (
        db.query(Location.room_id, func.count(TestSystem.id))
        .join(TestSystem, TestSystem.location_id == Location.id)
        .filter(
            TestSystem.company_id == company_id,
            TestSystem.is_active.is_(True),
            TestSystem.date_of_death.is_(None),
            Location.room_id.in_(room_ids),
        )
        .group_by(Location.room_id)
        .all()
    )
    return {room_id: count for room_id, count in rows}


def list_round_rooms(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[RoundRoomResponse]:
    from api.v1.facility.models import Room

    query = db.query(VetRoundRoom).filter(VetRoundRoom.company_id == company_id)
    match = ilike_any(q, Room.name)
    if match is not None:
        query = query.join(Room, Room.id == VetRoundRoom.room_id).filter(match)
    rows = query.all()
    counts = _room_animal_counts(db, company_id, [r.room_id for r in rows])
    out = [
        RoundRoomResponse(
            id=r.id,
            room=named(r.room) or NamedRef(id=r.room_id, name="—"),
            due_time=r.due_time,
            active=r.active,
            animal_count=counts.get(r.room_id, 0),
        )
        for r in rows
    ]
    return sorted(out, key=lambda r: r.room.name.lower())


def _resolve_room(db: Session, room_id: UUID, *, company_id: UUID):
    from api.v1.facility.models import Room

    return get_scoped(db, Room, room_id, company_id=company_id, label="Room")


def create_round_room(
    db: Session, data: RoundRoomCreate, *, company_id: UUID
) -> VetRoundRoom:
    _resolve_room(db, data.room_id, company_id=company_id)
    taken = (
        db.query(VetRoundRoom.id)
        .filter(
            VetRoundRoom.company_id == company_id, VetRoundRoom.room_id == data.room_id
        )
        .first()
    )
    if taken is not None:
        raise field_error(
            "room_id", "This room already has daily rounds.", status_code=409
        )
    row = VetRoundRoom(
        company_id=company_id, room_id=data.room_id, due_time=data.due_time
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_round_room(
    db: Session, row_id: UUID, data: RoundRoomUpdate, *, company_id: UUID
) -> VetRoundRoom:
    row = get_scoped(
        db, VetRoundRoom, row_id, company_id=company_id, label="Round room"
    )
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    safe_commit(db)
    return row


def delete_round_room(db: Session, row_id: UUID, *, company_id: UUID) -> None:
    row = get_scoped(
        db, VetRoundRoom, row_id, company_id=company_id, label="Round room"
    )
    db.delete(row)
    safe_commit(db)


# ── Option lists ─────────────────────────────────────────────────────────


def room_options(db: Session, *, company_id: UUID) -> list[NamedRef]:
    from api.v1.facility.models import Room

    rows = (
        db.query(Room)
        .filter(Room.company_id == company_id, Room.is_active.is_(True))
        .order_by(Room.name)
        .all()
    )
    return [NamedRef(id=r.id, name=r.name) for r in rows]


def vet_options(db: Session, *, company_id: UUID) -> list[NamedRef]:
    """Who a case can be assigned to: holders of `treat` first, then every
    other veterinary user (the addon's domain was "any Veterinary User")."""
    from api.v1.users.models import User

    from ..dependencies import APP
    from .common import user_label

    users = (
        db.query(User)
        .filter(User.company_id == company_id, User.active.is_(True))
        .all()
    )
    vets: list[NamedRef] = []
    others: list[NamedRef] = []
    for user in users:
        verbs: set[str] = set()
        for group in user.groups:
            if group.app_name == APP:
                verbs |= set(group.permissions.split(","))
        if not verbs and not user.is_admin:
            continue
        ref = NamedRef(id=user.id, name=user_label(user) or user.email)
        (vets if "treat" in verbs or user.is_admin else others).append(ref)
    vets.sort(key=lambda r: r.name.lower())
    others.sort(key=lambda r: r.name.lower())
    return vets + others


def medicine_options(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[MedicineOption]:
    from api.v1.substance_tracker.domain.custody import SubstanceKind
    from api.v1.substance_tracker.models import Substance

    query = db.query(Substance).filter(
        Substance.company_id == company_id,
        Substance.kind == SubstanceKind.veterinary,
        Substance.is_active.is_(True),
    )
    match = ilike_any(q, Substance.name, Substance.number)
    if match is not None:
        query = query.filter(match)
    rows = query.order_by(Substance.name).limit(50).all()
    return [
        MedicineOption(id=r.id, name=r.name or r.number, number=r.number) for r in rows
    ]


def study_options(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[NamedRef]:
    from api.v1.study_radar.models import Study

    from .common import study_ref

    query = db.query(Study).filter(Study.company_id == company_id)
    match = ilike_any(q, Study.study_number, Study.title)
    if match is not None:
        query = query.filter(match)
    rows = query.order_by(Study.study_number.desc().nulls_last()).limit(50).all()
    return [ref for ref in (study_ref(s) for s in rows) if ref]
