"""Seed the CRM configuration a company starts with.

Stages: the five the live Odoo board shows (ATTSMAIN export, 2026-10-07),
with the probabilities their opportunities actually carried — New 10,
Qualified 30, Quotation Sent 70, Won 100, Lost 0. The two change-order
stages (CO Sent / CO Received) are not seeded: change orders live on the
study in Kamilora. Team: the single "Sales" team every exported row belongs to.

Seeded only while a company has *no* stages / teams at all, for the same
reason as ``sales/seed.py``: a manager who renames or removes one must not
find it back the next morning.
"""

from uuid import UUID

from sqlalchemy.orm import Session

from .models import CrmStage, CrmStageKind, CrmTeam

#: (name, sequence, kind, probability, fold, on_quotation_sent)
STAGE_DEFAULTS: tuple[tuple[str, int, CrmStageKind, int, bool, bool], ...] = (
    ("New", 0, CrmStageKind.open, 10, False, False),
    ("Qualified", 1, CrmStageKind.open, 30, False, False),
    ("Quotation Sent", 2, CrmStageKind.open, 70, False, True),
    ("Won", 3, CrmStageKind.won, 100, True, False),
    ("Lost", 4, CrmStageKind.lost, 0, True, False),
)

TEAM_DEFAULTS: tuple[str, ...] = ("Sales",)


def _seed_stages(db: Session, company_id: UUID) -> int:
    if db.query(CrmStage.id).filter(CrmStage.company_id == company_id).first():
        return 0
    for name, sequence, kind, probability, fold, on_sent in STAGE_DEFAULTS:
        db.add(
            CrmStage(
                company_id=company_id,
                name=name,
                sequence=sequence,
                kind=kind,
                probability=probability,
                fold=fold,
                on_quotation_sent=on_sent,
                is_active=True,
            )
        )
    return len(STAGE_DEFAULTS)


def _seed_teams(db: Session, company_id: UUID) -> int:
    if db.query(CrmTeam.id).filter(CrmTeam.company_id == company_id).first():
        return 0
    for name in TEAM_DEFAULTS:
        db.add(CrmTeam(company_id=company_id, name=name, is_active=True))
    return len(TEAM_DEFAULTS)


def seed_crm_for_company(db: Session, company_id: UUID) -> dict[str, int]:
    """Does not commit — the caller owns the transaction."""
    return {
        "stages": _seed_stages(db, company_id),
        "teams": _seed_teams(db, company_id),
    }


def seed_crm_defaults(db: Session) -> None:
    """Entry point for startup — every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_crm_for_company(db, company.id)
    db.commit()
