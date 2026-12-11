"""Retention: how long a trashed document is kept before it may be purged.

The periods are the company's to set (team decision 2026-11-17), on
Configuration → Retention (``dl_settings``):

* a document that is not study-related may be purged ``trash_retention_days``
  after it was trashed (default 7);
* a study-related one — in a study's folder, or linked to a record of a
  study — is kept ``study_retention_years`` after its study is completed
  (its schedule's ``date_completed``), and never before it was trashed. With no
  years set it is kept until the study is released for destruction: no
  timer at all, the default.

Nothing is purged automatically; this only says *when* a Document Admin
may. Reads Study Radar's completion date, read-only.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.study_radar.models import StudySchedule
from core.db import safe_commit

from ..models import DlDocument, DlDocumentLink, DlFolder, DlSettings
from ..registry import get_link_target
from ..schemas import RetentionSettingsResponse, RetentionSettingsUpdate
from .access import Viewer
from .common import author_mini, note, users_map

DEFAULT_TRASH_DAYS = 7


# ── Settings ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Periods:
    trash_retention_days: int = DEFAULT_TRASH_DAYS
    study_retention_years: int | None = None


def _row(db: Session, company_id: UUID) -> DlSettings | None:
    return db.query(DlSettings).filter(DlSettings.company_id == company_id).first()


def periods(db: Session, company_id: UUID) -> Periods:
    row = _row(db, company_id)
    if row is None:
        return Periods()
    return Periods(row.trash_retention_days, row.study_retention_years)


def _response(
    db: Session, viewer: Viewer, row: DlSettings | None
) -> RetentionSettingsResponse:
    current = (
        Periods()
        if row is None
        else Periods(row.trash_retention_days, row.study_retention_years)
    )
    updated_by = None
    if row is not None and row.updated_by_id:
        updated_by = author_mini(
            users_map(db, [row.updated_by_id]).get(row.updated_by_id)
        )
    return RetentionSettingsResponse(
        id=row.id if row else None,
        trash_retention_days=current.trash_retention_days,
        study_retention_years=current.study_retention_years,
        can_edit=viewer.can("manage_retention"),
        updated_by=updated_by,
        updated_at=row.updated_at if row else None,
    )


def get_settings(db: Session, viewer: Viewer) -> RetentionSettingsResponse:
    return _response(db, viewer, _row(db, viewer.company_id))


def _study_text(years: int | None) -> str:
    if years is None:
        return "until the study is released"
    return f"{years} year{'s' if years != 1 else ''} after the study is completed"


def update_settings(
    db: Session, viewer: Viewer, data: RetentionSettingsUpdate
) -> RetentionSettingsResponse:
    if not viewer.can("manage_retention"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "You'll need 'manage_retention' access rights: Contact your Administrator",
        )
    row = _row(db, viewer.company_id)
    before = (
        Periods()
        if row is None
        else Periods(row.trash_retention_days, row.study_retention_years)
    )
    if row is None:
        row = DlSettings(company_id=viewer.company_id)
        db.add(row)

    lines = []
    if data.trash_retention_days != before.trash_retention_days:
        lines.append(
            f"Non-study documents in the trash: {before.trash_retention_days} → "
            f"{data.trash_retention_days} days"
        )
    if data.study_retention_years != before.study_retention_years:
        lines.append(
            f"Study documents kept: {_study_text(before.study_retention_years)} → "
            f"{_study_text(data.study_retention_years)}"
        )
    row.trash_retention_days = data.trash_retention_days
    row.study_retention_years = data.study_retention_years
    if lines:
        row.updated_by_id = viewer.user_id
        db.flush()
        note(
            db,
            company_id=viewer.company_id,
            res_model="dl_settings",
            res_id=row.id,
            actor_id=viewer.user_id,
            body="Retention changed.\n" + "\n".join(lines),
        )
    safe_commit(db)
    db.refresh(row)
    return _response(db, viewer, row)


# ── Per document ─────────────────────────────────────────────────────────────


@dataclass
class Context:
    """What working out retention for a page of documents needs, loaded once."""

    periods: Periods
    #: folder id → the study whose folder it is in (nearest above it).
    study_by_folder: dict[UUID, UUID]
    completed: dict[UUID, date | None] = field(default_factory=dict)


def context(db: Session, company_id: UUID) -> Context:
    rows = (
        db.query(DlFolder.id, DlFolder.parent_id, DlFolder.study_id)
        .filter(DlFolder.company_id == company_id)
        .all()
    )
    parent = {r.id: r.parent_id for r in rows}
    own = {r.id: r.study_id for r in rows if r.study_id is not None}
    study_by_folder: dict[UUID, UUID] = {}
    for folder_id in parent:
        current: UUID | None = folder_id
        seen: set[UUID] = set()
        while current is not None and current not in seen:
            if current in own:
                study_by_folder[folder_id] = own[current]
                break
            seen.add(current)
            current = parent.get(current)
    return Context(periods(db, company_id), study_by_folder)


def related_studies(db: Session, document: DlDocument, ctx: Context) -> set[UUID]:
    studies: set[UUID] = set()
    if document.folder_id in ctx.study_by_folder:
        studies.add(ctx.study_by_folder[document.folder_id])
    links: Iterable[DlDocumentLink] = document.links
    for link in links:
        target = get_link_target(link.res_model)
        if target is not None and target.study_of is not None:
            study_id = target.study_of(db, link.res_id)
            if study_id is not None:
                studies.add(study_id)
    return studies


def _completed(
    db: Session, ctx: Context, study_ids: set[UUID]
) -> dict[UUID, date | None]:
    missing = [s for s in study_ids if s not in ctx.completed]
    if missing:
        found = dict(
            db.query(StudySchedule.study_id, StudySchedule.date_completed)
            .filter(StudySchedule.study_id.in_(missing))
            .all()
        )
        for study_id in missing:
            ctx.completed[study_id] = found.get(study_id)
    return {s: ctx.completed[s] for s in study_ids}


def _add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February into a year without one
        return day.replace(year=day.year + years, day=28)


@dataclass(frozen=True)
class Status:
    study_related: bool
    #: When it may be purged once trashed; None while that can't be known.
    purgeable_at: datetime | None
    #: The rule that applies to it, in words, for the screen.
    rule: str
    #: Why it can't be purged yet, when ``purgeable_at`` is None.
    waiting_for: str | None = None


def status_of(db: Session, document: DlDocument, ctx: Context) -> Status:
    studies = related_studies(db, document, ctx)
    trashed_at = document.trashed_at
    if not studies:
        days = ctx.periods.trash_retention_days
        return Status(
            False,
            trashed_at + timedelta(days=days) if trashed_at else None,
            f"Kept {days} day{'s' if days != 1 else ''} in the trash",
        )
    years = ctx.periods.study_retention_years
    if years is None:
        return Status(
            True,
            None,
            "Study record — kept until its study is released for destruction",
            "its study is released for destruction",
        )
    rule = f"Study record — kept {years} year{'s' if years != 1 else ''} after its study is completed"
    completed = _completed(db, ctx, studies)
    if any(day is None for day in completed.values()):
        return Status(True, None, rule, "its study is completed")
    until = max(_add_years(day, years) for day in completed.values() if day is not None)
    until_at = datetime(until.year, until.month, until.day, tzinfo=UTC)
    if trashed_at is None:
        return Status(True, None, rule)
    return Status(True, max(until_at, trashed_at), rule)
