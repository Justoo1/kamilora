"""Seed the four request stages and the default team, one set per company.

Mirrors `sequences/seed.py`'s shape: idempotent (existing rows are left
alone), called from `company/services.py::get_or_create` so a company born
after this module shipped still gets usable defaults, not an empty
Configuration screen.
"""

from sqlalchemy.orm import Session

# name -> (sequence, fold, done)
STAGE_DEFAULTS: list[tuple[str, int, bool, bool]] = [
    ("New Request", 1, False, False),
    ("In Progress", 2, False, False),
    ("Repaired", 3, True, True),
    ("Scrap", 4, True, True),
]

DEFAULT_TEAM_NAME = "Internal Maintenance"


def seed_maintenance_for_company(db: Session, company_id) -> None:
    """Give one company its four stages and default team if it has none yet.

    Does not commit — the caller owns the transaction.
    """
    from .models import MtStage, MtTeam

    has_stages = (
        db.query(MtStage.id).filter(MtStage.company_id == company_id).first()
        is not None
    )
    if not has_stages:
        for name, sequence, fold, done in STAGE_DEFAULTS:
            db.add(
                MtStage(
                    name=name,
                    sequence=sequence,
                    fold=fold,
                    done=done,
                    company_id=company_id,
                )
            )

    has_team = (
        db.query(MtTeam.id)
        .filter(MtTeam.company_id == company_id, MtTeam.name == DEFAULT_TEAM_NAME)
        .first()
        is not None
    )
    if not has_team:
        db.add(MtTeam(name=DEFAULT_TEAM_NAME, active=True, company_id=company_id))
