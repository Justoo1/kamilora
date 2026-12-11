"""The record a template is tried against: which one may be picked, how it
reads in the picker, and what each of its fields would print.

The template form picks a study (Change Order, Formulation Sheet) or a
deviation (the eight deviation reports) after the model (Nii, 2026-10-16).
The values come from the exports' own context builders, so the Variables
panel shows exactly what the document would print.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.deviation_tracker.models import Deviation
from api.v1.study_radar.models import Study

from . import engine
from .contexts import deviation as deviation_ctx
from .contexts import study as study_ctx
from .domain import contract

#: The panel shows a value, not a page of it.
VALUE_LIMIT = 300


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def check_record(
    db: Session, *, company_id: UUID, spec: contract.Discriminator, record_id: UUID
) -> UUID:
    """`record_id` if it can stand for `spec`'s document in this company: a
    study for a study document, a deviation of the same kind for a
    deviation report."""
    if spec.entity == contract.ENTITY_STUDY:
        found = (
            db.query(Study.id)
            .filter(Study.id == record_id, Study.company_id == company_id)
            .first()
        )
        if found is None:
            raise _error(
                http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                "template.record_unknown",
                "That study is not in this company.",
            )
        return record_id
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == record_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.record_unknown",
            "That deviation is not in this company.",
        )
    kind = deviation_ctx.discriminator_for(deviation)
    if kind != spec.code:
        found_spec = contract.get_discriminator(kind) if kind else None
        what = f"a {found_spec.label}" if found_spec else "not classified yet"
        raise _error(
            http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            "template.record_mismatch",
            f"{deviation.deviation_number} is {what}; this template is for a "
            f"{spec.label}.",
        )
    return record_id


def record_option(
    db: Session, *, company_id: UUID, entity: str, record_id: UUID | None
) -> dict | None:
    """The record as the picker shows it, or None if it is gone."""
    if record_id is None:
        return None
    if entity == contract.ENTITY_STUDY:
        study = (
            db.query(Study)
            .filter(Study.id == record_id, Study.company_id == company_id)
            .first()
        )
        if study is None:
            return None
        return {
            "id": study.id,
            "label": study.study_number or "(no number)",
            "detail": study.title,
        }
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == record_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        return None
    kind = deviation_ctx.discriminator_for(deviation)
    spec = contract.get_discriminator(kind) if kind else None
    return {
        "id": deviation.id,
        "label": deviation.deviation_number,
        "detail": spec.label if spec else "unclassified",
    }


def record_options_for(db: Session, *, company_id: UUID, templates) -> dict:
    """{template id: its record as the picker shows it} for a list of
    templates, in two queries whatever the list's length."""
    study_ids = {
        t.sample_record_id
        for t in templates
        if t.sample_record_id and t.entity.value == contract.ENTITY_STUDY
    }
    deviation_ids = {
        t.sample_record_id
        for t in templates
        if t.sample_record_id and t.entity.value == contract.ENTITY_DEVIATION
    }
    options = {}
    if study_ids:
        for study in db.query(Study).filter(
            Study.company_id == company_id, Study.id.in_(study_ids)
        ):
            options[study.id] = {
                "id": study.id,
                "label": study.study_number or "(no number)",
                "detail": study.title,
            }
    if deviation_ids:
        for deviation in db.query(Deviation).filter(
            Deviation.company_id == company_id, Deviation.id.in_(deviation_ids)
        ):
            kind = deviation_ctx.discriminator_for(deviation)
            spec = contract.get_discriminator(kind) if kind else None
            options[deviation.id] = {
                "id": deviation.id,
                "label": deviation.deviation_number,
                "detail": spec.label if spec else "unclassified",
            }
    return {
        t.id: options.get(t.sample_record_id) for t in templates if t.sample_record_id
    }


def _display(spec: contract.Discriminator, key: str, value) -> str:
    if key in spec.image_keys:
        return "Signature on file" if value else ""
    if key in spec.html_keys:
        text = engine.html_to_text(value)
    elif isinstance(value, list):
        return f"{len(value)} row{'' if len(value) == 1 else 's'}"
    elif value is None:
        return ""
    else:
        text = str(value)
    return text if len(text) <= VALUE_LIMIT else text[: VALUE_LIMIT - 1] + "…"


def sample_values(
    db: Session, *, company_id: UUID, spec: contract.Discriminator, record_id: UUID
) -> dict:
    """{record, values}: what each of `spec`'s fields prints for the record.
    The Change Order's MSA date is the blank line its export prints when no
    date is given."""
    check_record(db, company_id=company_id, spec=spec, record_id=record_id)
    if spec.code == contract.CHANGE_ORDER:
        context, _ = study_ctx.change_order_ctx(
            db, company_id=company_id, study_id=record_id, msa_date=None
        )
    elif spec.code == contract.FORMULATION_SHEET:
        context, _ = study_ctx.formulation_sheet_ctx(
            db, company_id=company_id, study_id=record_id
        )
    else:
        _, context, _ = deviation_ctx.deviation_ctx(
            db, company_id=company_id, deviation_id=record_id
        )
    values = {key: "" for key in spec.keys}
    values.update(
        {
            key: _display(spec, key, value)
            for key, value in context.items()
            if spec.known(key)
        }
    )
    return {
        "record": record_option(
            db, company_id=company_id, entity=spec.entity, record_id=record_id
        ),
        "values": values,
    }
