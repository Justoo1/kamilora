"""CRUD + seeding for the Audit Type / In-Life Audit Type catalogs.

Replaces the hardcoded ``AuditType`` enum Phase 1 shipped with. Both
catalogs are addressed by a stable ``code`` — the same code-addressed
contract ``sequences/seed.py`` uses for its rows — so the API (and the data
that existed before this conversion) never breaks when a tenant renames a
``name``, resequences, or deactivates an entry.

The two catalogs are deliberately uncoupled (no FK from one to the other),
matching the legacy Odoo module's own shape: ``study.audit.type`` (top-level,
with an ``is_in_life`` flag) and a separate ``study.in.life.audit.type``
sub-catalog, used only when the chosen Audit Type's ``is_in_life`` is true.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.search import ilike_any
from core.validators import field_error, name_taken

from ..models import Audit, AuditType, InLifeAuditType

# code, name, sequence, is_in_life — mirrors the legacy's four
# ``study.audit.type`` seed records (``qadm/data/audit_types_data.xml``),
# collapsing its separate "In-Life Audit" top type (legacy had facility/
# procedure/etc. as *sub*-types of one top type, not as top types
# themselves) onto a single ``in_life`` code.
AUDIT_TYPE_DEFAULTS: list[tuple[str, str, int, bool]] = [
    ("protocol", "Protocol Audit", 10, False),
    ("draft_report", "Draft Report Audit", 20, False),
    ("final_report", "Final Report Audit", 30, False),
    ("in_life", "In-Life Audit", 40, True),
]

# code, name, sequence — mirrors the legacy's four
# ``study.in.life.audit.type`` seed records exactly.
IN_LIFE_AUDIT_TYPE_DEFAULTS: list[tuple[str, str, int]] = [
    ("facility_inspection", "Facility Inspection", 10),
    ("procedure_review", "Procedure Review", 20),
    ("data_integrity_check", "Data Integrity Check", 30),
    ("training_verification", "Training Verification", 40),
]


# ── Shared catalog rules ─────────────────────────────────────────────────


def _check_unique(
    db: Session,
    model,
    *,
    company_id: UUID,
    noun: str,
    code: str | None = None,
    name: str | None = None,
    exclude_id: UUID | None = None,
) -> None:
    """Codes compare case-insensitively; names ignoring case and extra
    spaces (CB-13). Checked before the write so the message can name the
    clash instead of a generic conflict."""
    scope = (model.company_id == company_id,)
    if code is not None:
        query = db.query(model.id).filter(
            func.lower(model.code) == code.lower(), *scope
        )
        if exclude_id is not None:
            query = query.filter(model.id != exclude_id)
        if query.first() is not None:
            raise field_error(
                "code", f"An {noun} with the code '{code}' already exists.", 409
            )
    if name is not None and name_taken(
        db, model.name, name, scope=scope, exclude_id=exclude_id, id_column=model.id
    ):
        raise field_error("name", f"An {noun} named '{name}' already exists.", 409)


def _check_code_change(
    db: Session, row, new_code: str, *, used_by_column, noun: str
) -> None:
    """A code is the stable key audits point at — changing it is allowed
    only while nothing uses it, so a typo is not locked in forever
    (QADM-BUG-10) but an in-use key never moves under existing records."""
    if new_code == row.code:
        return
    in_use = db.query(func.count(Audit.id)).filter(used_by_column == row.id).scalar()
    if in_use:
        plural = "audit" if in_use == 1 else "audits"
        raise field_error(
            "code",
            f"The code can't be changed: this {noun} is used by {in_use} {plural}.",
            409,
        )


# ── Audit Type ────────────────────────────────────────────────────────────


def list_audit_types(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[AuditType]:
    query = db.query(AuditType).filter(AuditType.company_id == company_id)
    if not include_inactive:
        query = query.filter(AuditType.is_active.is_(True))
    cond = ilike_any(q, AuditType.name, AuditType.code, AuditType.description)
    if cond is not None:
        query = query.filter(cond)
    return query.order_by(
        AuditType.sequence.asc(), AuditType.name.asc(), AuditType.id
    ).all()


def get_audit_type(db: Session, audit_type_id: UUID, *, company_id: UUID) -> AuditType:
    row = (
        db.query(AuditType)
        .filter(AuditType.id == audit_type_id, AuditType.company_id == company_id)
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Audit type not found")
    return row


def get_audit_type_by_code(
    db: Session, code: str, *, company_id: UUID, required: bool = True
) -> AuditType | None:
    row = (
        db.query(AuditType)
        .filter(
            func.lower(AuditType.code) == code.strip().lower(),
            AuditType.company_id == company_id,
        )
        .first()
    )
    if row is None and required:
        raise field_error("audit_type", f"Audit type '{code}' doesn't exist.")
    return row


def create_audit_type(
    db: Session,
    *,
    company_id: UUID,
    code: str,
    name: str,
    sequence: int = 0,
    description: str | None = None,
    is_in_life: bool = False,
) -> AuditType:
    _check_unique(
        db, AuditType, company_id=company_id, noun="audit type", code=code, name=name
    )
    row = AuditType(
        company_id=company_id,
        code=code,
        name=name,
        sequence=sequence,
        description=description,
        is_in_life=is_in_life,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_audit_type(
    db: Session, audit_type_id: UUID, *, company_id: UUID, **fields
) -> AuditType:
    row = get_audit_type(db, audit_type_id, company_id=company_id)
    if fields.get("code") is not None:
        _check_code_change(
            db,
            row,
            fields["code"],
            used_by_column=Audit.audit_type_id,
            noun="audit type",
        )
    _check_unique(
        db,
        AuditType,
        company_id=company_id,
        noun="audit type",
        code=fields.get("code"),
        name=fields.get("name"),
        exclude_id=row.id,
    )
    for key, value in fields.items():
        if value is None and key in ("code", "name", "sequence"):
            continue
        setattr(row, key, value)
    safe_commit(db)
    return row


# ── In-Life Audit Type ─────────────────────────────────────────────────────


def list_in_life_audit_types(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[InLifeAuditType]:
    query = db.query(InLifeAuditType).filter(InLifeAuditType.company_id == company_id)
    if not include_inactive:
        query = query.filter(InLifeAuditType.is_active.is_(True))
    cond = ilike_any(
        q, InLifeAuditType.name, InLifeAuditType.code, InLifeAuditType.description
    )
    if cond is not None:
        query = query.filter(cond)
    return query.order_by(
        InLifeAuditType.sequence.asc(), InLifeAuditType.name.asc(), InLifeAuditType.id
    ).all()


def get_in_life_audit_type(
    db: Session, in_life_audit_type_id: UUID, *, company_id: UUID
) -> InLifeAuditType:
    row = (
        db.query(InLifeAuditType)
        .filter(
            InLifeAuditType.id == in_life_audit_type_id,
            InLifeAuditType.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="In-life audit type not found")
    return row


def get_in_life_audit_type_by_code(
    db: Session, code: str, *, company_id: UUID, required: bool = True
) -> InLifeAuditType | None:
    row = (
        db.query(InLifeAuditType)
        .filter(
            func.lower(InLifeAuditType.code) == code.strip().lower(),
            InLifeAuditType.company_id == company_id,
        )
        .first()
    )
    if row is None and required:
        raise field_error(
            "in_life_audit_type", f"In-life audit type '{code}' doesn't exist."
        )
    return row


def create_in_life_audit_type(
    db: Session,
    *,
    company_id: UUID,
    code: str,
    name: str,
    sequence: int = 0,
    description: str | None = None,
) -> InLifeAuditType:
    _check_unique(
        db,
        InLifeAuditType,
        company_id=company_id,
        noun="in-life audit type",
        code=code,
        name=name,
    )
    row = InLifeAuditType(
        company_id=company_id,
        code=code,
        name=name,
        sequence=sequence,
        description=description,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_in_life_audit_type(
    db: Session, in_life_audit_type_id: UUID, *, company_id: UUID, **fields
) -> InLifeAuditType:
    row = get_in_life_audit_type(db, in_life_audit_type_id, company_id=company_id)
    if fields.get("code") is not None:
        _check_code_change(
            db,
            row,
            fields["code"],
            used_by_column=Audit.in_life_audit_type_id,
            noun="in-life audit type",
        )
    _check_unique(
        db,
        InLifeAuditType,
        company_id=company_id,
        noun="in-life audit type",
        code=fields.get("code"),
        name=fields.get("name"),
        exclude_id=row.id,
    )
    for key, value in fields.items():
        if value is None and key in ("code", "name", "sequence"):
            continue
        setattr(row, key, value)
    safe_commit(db)
    return row


# ── Seeding ────────────────────────────────────────────────────────────────


def seed_audit_types_for_company(db: Session, company_id: UUID) -> None:
    """Idempotent — give a company the same default catalog the old enum
    implied, if it doesn't already have one. Mirrors
    ``sequences.seed.seed_sequences_for_company``: called for every newly
    created company (``company/services.py::get_or_create``) so a tenant
    born after the conversion migration still gets a usable catalog, and
    from the conversion migration itself to backfill companies that already
    existed. Does not call ``safe_commit`` — the caller commits.
    """
    if not db.query(AuditType.id).filter(AuditType.company_id == company_id).first():
        for code, name, sequence, is_in_life in AUDIT_TYPE_DEFAULTS:
            db.add(
                AuditType(
                    company_id=company_id,
                    code=code,
                    name=name,
                    sequence=sequence,
                    is_in_life=is_in_life,
                )
            )

    if not (
        db.query(InLifeAuditType.id)
        .filter(InLifeAuditType.company_id == company_id)
        .first()
    ):
        for code, name, sequence in IN_LIFE_AUDIT_TYPE_DEFAULTS:
            db.add(
                InLifeAuditType(
                    company_id=company_id, code=code, name=name, sequence=sequence
                )
            )


def seed_audit_type_defaults(db: Session) -> None:
    """Entry point — top up every company's Audit Type / In-Life Audit Type
    catalogs. Safe to run repeatedly. Same shape as
    ``sequences.seed.seed_sequence_defaults``: the conversion migration
    already backfills every company that exists at migration time; this is
    the startup-time top-up for one created afterward on an environment that
    was never migrated forward (or seeded a second time defensively)."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_audit_types_for_company(db, company.id)
    db.commit()
