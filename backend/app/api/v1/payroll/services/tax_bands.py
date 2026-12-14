"""PAYE tax band sets: dated tables of monthly bands.

A run uses the newest set effective on or before the first day of its
month. A set is saved whole (its bands replace the old ones), with one audit
entry listing the bands as they were and as they are. Bands are widths of
income ("the next 110.00") in order, so they ascend with no gaps by
construction; only the last is open-ended (schema rule).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.validators import field_error, normalize_name

from ..calculation import Band
from ..models import PayRun, PayTaxBand, PayTaxBandSet
from ..schemas import BandOut, BandSetIn, BandSetOut
from .common import day_label, get_or_404, money, post_note, rate_text
from .settings import get_settings_row

RES_MODEL = PayTaxBandSet.__chatter_model__


def get_set(db: Session, set_id: UUID, *, company_id: UUID) -> PayTaxBandSet:
    return get_or_404(
        db, PayTaxBandSet, set_id, company_id=company_id, label="Tax band set"
    )


def set_for(db: Session, company_id: UUID, period: date) -> PayTaxBandSet | None:
    """The newest set effective on or before ``period``."""
    return (
        db.query(PayTaxBandSet)
        .filter(
            PayTaxBandSet.company_id == company_id,
            PayTaxBandSet.effective_from <= period,
        )
        .order_by(PayTaxBandSet.effective_from.desc())
        .first()
    )


def bands_of(band_set: PayTaxBandSet) -> list[Band]:
    return [
        Band(
            width=Decimal(b.width) if b.width is not None else None,
            rate=Decimal(b.rate),
        )
        for b in sorted(band_set.bands, key=lambda b: b.sequence)
    ]


def band_rows(band_set: PayTaxBandSet) -> list[BandOut]:
    out: list[BandOut] = []
    lower = Decimal("0")
    for b in sorted(band_set.bands, key=lambda b: b.sequence):
        width = Decimal(b.width) if b.width is not None else None
        upper = lower + width if width is not None else None
        out.append(
            BandOut(
                sequence=b.sequence,
                width=float(width) if width is not None else None,
                rate=float(b.rate),
                lower=float(lower),
                upper=float(upper) if upper is not None else None,
            )
        )
        if upper is not None:
            lower = upper
    return out


def describe(bands: list[Band]) -> str:
    """ "first 490.00 at 0%; next 110.00 at 5%; the rest at 35%"."""
    parts = []
    for index, b in enumerate(bands):
        if b.width is None:
            parts.append(f"the rest at {rate_text(b.rate)}")
        else:
            word = "first" if index == 0 else "next"
            parts.append(f"{word} {money(b.width)} at {rate_text(b.rate)}")
    return "; ".join(parts)


def _out(
    db: Session, band_set: PayTaxBandSet, *, current_id: UUID | None, runs: int
) -> BandSetOut:
    return BandSetOut(
        id=band_set.id,
        name=band_set.name,
        effective_from=band_set.effective_from,
        notes=band_set.notes,
        bands=band_rows(band_set),
        runs=runs,
        is_current=band_set.id == current_id,
    )


def _run_counts(db: Session, company_id: UUID) -> dict[UUID, int]:
    return dict(
        db.query(PayRun.tax_band_set_id, func.count(PayRun.id))
        .filter(PayRun.company_id == company_id, PayRun.tax_band_set_id.isnot(None))
        .group_by(PayRun.tax_band_set_id)
        .all()
    )


def list_sets(db: Session, *, company_id: UUID, today: date) -> list[BandSetOut]:
    get_settings_row(db, company_id)  # seeds the 2024 bands for a new company
    rows = (
        db.query(PayTaxBandSet)
        .filter(PayTaxBandSet.company_id == company_id)
        .order_by(PayTaxBandSet.effective_from.desc(), PayTaxBandSet.id)
        .all()
    )
    current = set_for(db, company_id, today.replace(day=1))
    counts = _run_counts(db, company_id)
    return [
        _out(
            db,
            r,
            current_id=current.id if current else None,
            runs=counts.get(r.id, 0),
        )
        for r in rows
    ]


def get_set_out(
    db: Session, set_id: UUID, *, company_id: UUID, today: date
) -> BandSetOut:
    band_set = get_set(db, set_id, company_id=company_id)
    current = set_for(db, company_id, today.replace(day=1))
    return _out(
        db,
        band_set,
        current_id=current.id if current else None,
        runs=_run_counts(db, company_id).get(band_set.id, 0),
    )


def _check_date(
    db: Session, company_id: UUID, effective_from: date, exclude: UUID | None
) -> None:
    query = db.query(PayTaxBandSet).filter(
        PayTaxBandSet.company_id == company_id,
        PayTaxBandSet.effective_from == effective_from,
    )
    if exclude is not None:
        query = query.filter(PayTaxBandSet.id != exclude)
    other = query.first()
    if other is not None:
        raise field_error(
            "effective_from",
            f"'{other.name}' is already effective from {day_label(effective_from)}.",
        )


def _replace_bands(db: Session, band_set: PayTaxBandSet, data: BandSetIn) -> None:
    if band_set.bands:
        # Delete the old rows first: the unit of work would otherwise insert
        # the new ones before deleting, tripping (band_set_id, sequence).
        band_set.bands.clear()
        safe_flush(db)
    for index, band in enumerate(data.bands):
        band_set.bands.append(
            PayTaxBand(
                company_id=band_set.company_id,
                sequence=index,
                width=band.width,
                rate=band.rate,
            )
        )


def _input_bands(data: BandSetIn) -> list[Band]:
    return [Band(width=b.width, rate=b.rate) for b in data.bands]


def create_set(
    db: Session,
    data: BandSetIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    today: date,
) -> BandSetOut:
    # A new company's 2024 bands first, so the set added here isn't taken
    # for "the company already has bands" by the seed.
    get_settings_row(db, company_id)
    _check_date(db, company_id, data.effective_from, None)
    band_set = PayTaxBandSet(
        company_id=company_id,
        name=normalize_name(data.name),
        effective_from=data.effective_from,
        notes=data.notes,
    )
    db.add(band_set)
    safe_flush(db)
    _replace_bands(db, band_set, data)
    safe_flush(db)
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=band_set.id,
        company_id=company_id,
        actor_id=actor_id,
        body=(
            f"Tax bands created, effective from {day_label(data.effective_from)}: "
            f"{describe(_input_bands(data))}."
        ),
    )
    db.expire_all()
    return get_set_out(db, band_set.id, company_id=company_id, today=today)


def update_set(
    db: Session,
    set_id: UUID,
    data: BandSetIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
    today: date,
) -> BandSetOut:
    band_set = get_set(db, set_id, company_id=company_id)
    _check_date(db, company_id, data.effective_from, band_set.id)
    changes: list[str] = []
    name = normalize_name(data.name)
    if band_set.name != name:
        changes.append(f"Name: {band_set.name} → {name}")
        band_set.name = name
    if band_set.effective_from != data.effective_from:
        changes.append(
            f"Effective from: {day_label(band_set.effective_from)} → "
            f"{day_label(data.effective_from)}"
        )
        band_set.effective_from = data.effective_from
    if (band_set.notes or None) != (data.notes or None):
        changes.append(f"Notes: {band_set.notes or '—'} → {data.notes or '—'}")
        band_set.notes = data.notes
    old_bands = bands_of(band_set)
    new_bands = _input_bands(data)
    if old_bands != new_bands:
        changes.append(f"Bands: {describe(old_bands)} → {describe(new_bands)}")
        _replace_bands(db, band_set, data)
    if changes:
        safe_flush(db)
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=band_set.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Tax bands changed:\n" + "\n".join(changes),
        )
    else:
        safe_commit(db)
    db.expire_all()
    return get_set_out(db, band_set.id, company_id=company_id, today=today)


def delete_set(
    db: Session, set_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> None:
    """A set no run was computed with. Runs keep their figures either way,
    but the run page names the set it used. The deletion is noted on the
    payroll settings' audit trail, since the set's own goes with it."""
    band_set = get_set(db, set_id, company_id=company_id)
    runs = _run_counts(db, company_id).get(band_set.id, 0)
    if runs:
        from .common import conflict

        raise conflict(
            f"'{band_set.name}' was used by {runs} pay run{'s' if runs != 1 else ''} "
            "and can't be deleted. Add a newer set instead."
        )
    text = (
        f"Tax bands '{band_set.name}' (effective from "
        f"{day_label(band_set.effective_from)}) deleted: "
        f"{describe(bands_of(band_set))}."
    )
    db.delete(band_set)
    safe_flush(db)
    settings = get_settings_row(db, company_id)
    post_note(
        db,
        res_model=settings.__chatter_model__,
        res_id=settings.id,
        company_id=company_id,
        actor_id=actor_id,
        body=text,
    )
