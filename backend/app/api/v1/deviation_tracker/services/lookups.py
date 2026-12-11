"""CRUD + seeding for the Category / GLP Subsection catalogs (ERP-602).

Same shape as ``qadm.services.audit_types``: both catalogs are addressed by a
stable ``code`` so a tenant renaming or resequencing a row never breaks a
``Deviation``'s reference.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit
from core.search import ilike_any
from core.validators import field_error, name_taken

from ..models import DeviationCategory, GlpSubsection


def _ensure_unique(
    db: Session,
    model: type[DeviationCategory] | type[GlpSubsection],
    *,
    company_id: UUID,
    thing: str,
    code: str | None = None,
    name: str | None = None,
    exclude_id: Any = None,
) -> None:
    """Codes compare case-insensitively and names ignoring case and extra
    spaces, so "Equipment  failure" is the same category as "equipment
    failure" (CB-13, DEV-BUG-08). Checked before the write so the message can
    name the clash; the code's unique index is the backstop."""
    if code is not None:
        clash = (
            db.query(model.id)
            .filter(
                model.company_id == company_id,
                func.upper(func.trim(model.code)) == code.strip().upper(),
            )
            .first()
        )
        if clash is not None:
            raise field_error(
                "code", f"{thing} code {code} is already used.", status_code=409
            )
    if name is not None and name_taken(
        db,
        model.name,
        name,
        scope=(model.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=model.id,
    ):
        raise field_error(
            "name", f"A {thing.lower()} named '{name}' already exists.", status_code=409
        )


# code, name, sequence — ported from the legacy module's
# ``data/glp_subsection_data.xml`` (30 entries), the 21 CFR Part 58 subsection
# reference list.
GLP_SUBSECTION_DEFAULTS: list[tuple[str, str, int]] = [
    ("58.1", "General provisions", 10),
    ("58.3", "Definitions", 20),
    ("58.10", "Applicability to studies performed under grants and contracts", 30),
    ("58.15", "Inspection of a testing facility", 40),
    ("58.29", "Personnel", 50),
    ("58.31", "Testing facility management", 60),
    ("58.33", "Study director", 70),
    ("58.35", "Quality assurance unit", 80),
    ("58.41", "General", 90),
    ("58.43", "Animal care facilities", 100),
    ("58.45", "Animal supply facilities", 110),
    ("58.47", "Facilities for handling test, control, and reference substances", 120),
    ("58.49", "Laboratory operation areas", 130),
    ("58.51", "Specimen and data storage facilities", 140),
    ("58.61", "Equipment design", 150),
    ("58.63", "Maintenance and calibration of equipment", 160),
    ("58.81", "Standard operating procedures", 170),
    ("58.83", "Reagents and solutions", 180),
    ("58.90", "Animal care", 190),
    ("58.105", "Test, control, and reference substance characterization", 200),
    ("58.107", "Test, control, and reference substance handling", 210),
    ("58.113", "Mixtures of substances with carriers", 220),
    ("58.120", "Protocol", 230),
    ("58.130", "Conduct of a nonclinical laboratory study", 240),
    ("58.185", "Reporting of study results", 250),
    ("58.190", "Storage and retrieval of records and data", 260),
    ("58.195", "Retention of records", 270),
    ("58.202", "Compliance with this part", 280),
    ("58.204", "Statements to study sponsors", 290),
    ("58.219", "Disqualification of testing facilities", 300),
]


# ── Category ─────────────────────────────────────────────────────────────


def list_categories(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[DeviationCategory]:
    query = db.query(DeviationCategory).filter(
        DeviationCategory.company_id == company_id
    )
    if not include_inactive:
        query = query.filter(DeviationCategory.is_active.is_(True))
    match = ilike_any(
        q,
        DeviationCategory.code,
        DeviationCategory.name,
        DeviationCategory.description,
    )
    if match is not None:
        query = query.filter(match)
    return query.order_by(
        DeviationCategory.sequence.asc(), DeviationCategory.name.asc()
    ).all()


def get_category(
    db: Session, category_id: UUID, *, company_id: UUID
) -> DeviationCategory:
    row = (
        db.query(DeviationCategory)
        .filter(
            DeviationCategory.id == category_id,
            DeviationCategory.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return row


def create_category(
    db: Session,
    *,
    company_id: UUID,
    code: str,
    name: str,
    description: str | None = None,
    sequence: int = 10,
) -> DeviationCategory:
    _ensure_unique(
        db,
        DeviationCategory,
        company_id=company_id,
        thing="Category",
        code=code,
        name=name,
    )
    row = DeviationCategory(
        company_id=company_id,
        code=code,
        name=name,
        description=description,
        sequence=sequence,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_category(
    db: Session, category_id: UUID, *, company_id: UUID, **fields
) -> DeviationCategory:
    row = get_category(db, category_id, company_id=company_id)
    if fields.get("name") is not None:
        _ensure_unique(
            db,
            DeviationCategory,
            company_id=company_id,
            thing="Category",
            name=fields["name"],
            exclude_id=row.id,
        )
    for key, value in fields.items():
        setattr(row, key, value)
    safe_commit(db)
    return row


# ── GLP Subsection ───────────────────────────────────────────────────────


def list_glp_subsections(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[GlpSubsection]:
    query = db.query(GlpSubsection).filter(GlpSubsection.company_id == company_id)
    if not include_inactive:
        query = query.filter(GlpSubsection.is_active.is_(True))
    match = ilike_any(
        q, GlpSubsection.code, GlpSubsection.name, GlpSubsection.description
    )
    if match is not None:
        query = query.filter(match)
    return query.order_by(GlpSubsection.sequence.asc(), GlpSubsection.name.asc()).all()


def get_glp_subsection(
    db: Session, glp_subsection_id: UUID, *, company_id: UUID
) -> GlpSubsection:
    row = (
        db.query(GlpSubsection)
        .filter(
            GlpSubsection.id == glp_subsection_id,
            GlpSubsection.company_id == company_id,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="GLP subsection not found")
    return row


def create_glp_subsection(
    db: Session,
    *,
    company_id: UUID,
    code: str,
    name: str,
    description: str | None = None,
    sequence: int = 10,
) -> GlpSubsection:
    _ensure_unique(
        db,
        GlpSubsection,
        company_id=company_id,
        thing="GLP subsection",
        code=code,
        name=name,
    )
    row = GlpSubsection(
        company_id=company_id,
        code=code,
        name=name,
        description=description,
        sequence=sequence,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return row


def update_glp_subsection(
    db: Session, glp_subsection_id: UUID, *, company_id: UUID, **fields
) -> GlpSubsection:
    row = get_glp_subsection(db, glp_subsection_id, company_id=company_id)
    if fields.get("name") is not None:
        _ensure_unique(
            db,
            GlpSubsection,
            company_id=company_id,
            thing="GLP subsection",
            name=fields["name"],
            exclude_id=row.id,
        )
    for key, value in fields.items():
        setattr(row, key, value)
    safe_commit(db)
    return row


# ── Seeding ──────────────────────────────────────────────────────────────


def seed_glp_subsections_for_company(db: Session, company_id: UUID) -> None:
    """Idempotent — give a company the 21 CFR Part 58 reference list if it
    doesn't already have one. Does not call ``safe_commit`` — the caller
    commits (same contract as ``qadm.seed_audit_types_for_company``)."""
    if (
        db.query(GlpSubsection.id)
        .filter(GlpSubsection.company_id == company_id)
        .first()
    ):
        return
    for code, name, sequence in GLP_SUBSECTION_DEFAULTS:
        db.add(
            GlpSubsection(
                company_id=company_id, code=code, name=name, sequence=sequence
            )
        )


def seed_glp_subsection_defaults(db: Session) -> None:
    """Entry point — top up every company's GLP Subsection catalog. Safe to
    run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_glp_subsections_for_company(db, company.id)
    db.commit()
