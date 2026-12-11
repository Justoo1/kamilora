"""The eight deviation reports, over develop's `deviation_tracker` module.

Read-only: `dvt_deviation`, `dvt_glp_subsection`, `dvt_signature` and the
study's director are queried; nothing in the Deviation Tracker is changed or
imported from here into it. (The rebuild plan first aimed this at QADM; the
merged module is what exists, so it is what the documents read — tracker
finding of 2026-10-08.)

Ported from the Odoo addon's `deviation_tracker.py`, with its defects closed:

* Facility reports overwrote `Responsible_Party` with the director's name, so
  the person who raised the deviation vanished from the facility forms.
  `Responsible_Party` is always the reporter; `Facility_Director` is its own
  key.
* `Date_of_Occurrence` was passed raw (a string in Odoo, a date here); it is
  formatted like every other date on the form.
* Four of the shipped templates carried tags that were not identifiers
  (`{{Study_Director_(SD)}}`, `{{Study_Day(s)}}`, …). The keys here are the
  spellings the Odoo code's own comments asked for; the upload check reports
  the old ones, and the migration script rewrites them.

The three signature images are the latest `dvt_signature` of each meaning:
the author's own signature, the study director's final signature, and the
reviewer's acknowledgement.
"""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session

from api.v1.deviation_tracker.domain.state_machine import (
    DeviationTrackerSignatureMeaning,
)
from api.v1.deviation_tracker.models import (
    Deviation,
    DeviationResponsible,
    DeviationTrackerSignature,
    GlpSubsection,
)
from api.v1.study_radar.models import Study
from api.v1.users.models import User

from ..domain import contract
from ..services import safe_download_name, user_display_name

#: Odoo printed deviation dates as `08 Oct 2026`.
DATE_FORMAT = "%d %b %Y"

#: Template key stem → the signature meaning behind it, in the order the
#: forms list them: author, study director, SD acknowledgement (reviewer).
SIGNATURES = (
    ("Author", DeviationTrackerSignatureMeaning.deviation_author_sign, "Author"),
    (
        "Study_Director",
        DeviationTrackerSignatureMeaning.deviation_final_sign,
        "Study Director",
    ),
    (
        "SD_Acknowledgement",
        DeviationTrackerSignatureMeaning.deviation_review,
        "Study Director acknowledgement (review)",
    ),
)
_SECONDARY_LABELS = {
    "sop": "SOP",
    "protocol": "Protocol",
    "glp": "GLP",
    "method": "Method",
}


def _label(value) -> str:
    if value is None:
        return ""
    raw = value.value if hasattr(value, "value") else str(value)
    return raw.replace("_", " ").title()


def format_date(value: date | datetime | None) -> str:
    return value.strftime(DATE_FORMAT) if value else ""


def get_deviation(db: Session, *, company_id: UUID, deviation_id: UUID) -> Deviation:
    deviation = (
        db.query(Deviation)
        .filter(Deviation.id == deviation_id, Deviation.company_id == company_id)
        .first()
    )
    if deviation is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "deviation.not_found", "message": "Deviation not found"},
        )
    return deviation


def discriminator_for(deviation: Deviation) -> str | None:
    if deviation.classification is None or deviation.secondary_classification is None:
        return None
    return contract.deviation_discriminator(
        deviation.classification.value, deviation.secondary_classification.value
    )


def _latest_signatures(
    db: Session, *, company_id: UUID, deviation_id: UUID
) -> dict[DeviationTrackerSignatureMeaning, DeviationTrackerSignature]:
    rows = (
        db.query(DeviationTrackerSignature)
        .filter(
            DeviationTrackerSignature.company_id == company_id,
            DeviationTrackerSignature.entity_type == "dvt_deviation",
            DeviationTrackerSignature.entity_id == deviation_id,
        )
        .order_by(DeviationTrackerSignature.signed_at.asc())
        .all()
    )
    latest: dict = {}
    for row in rows:
        latest[row.meaning] = row  # ascending order, so the last one wins
    return latest


def _user_names(db: Session, ids: set[UUID | None]) -> dict[UUID, str]:
    wanted = [i for i in ids if i is not None]
    if not wanted:
        return {}
    users = db.query(User).filter(User.id.in_(wanted)).all()
    return {u.id: user_display_name(u) or "" for u in users}


def _study_director_name(db: Session, deviation: Deviation, names: dict) -> str:
    if deviation.study_director_id and names.get(deviation.study_director_id):
        return names[deviation.study_director_id]
    if deviation.external_study_director:
        return deviation.external_study_director
    if deviation.study_id is None:
        return ""
    study = db.query(Study).filter(Study.id == deviation.study_id).first()
    if study is None:
        return ""
    if study.study_director_id and study.study_director_id in names:
        return names[study.study_director_id]
    if study.study_director_id:
        return _user_names(db, {study.study_director_id}).get(
            study.study_director_id, ""
        )
    return study.external_study_director or ""


def deviation_ctx(
    db: Session, *, company_id: UUID, deviation_id: UUID
) -> tuple[str, dict, str]:
    """Returns (discriminator, context, download filename)."""
    deviation = get_deviation(db, company_id=company_id, deviation_id=deviation_id)
    discriminator = discriminator_for(deviation)
    if discriminator is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "deviation.unclassified",
                "message": (
                    "The deviation needs a classification (study or facility) and a "
                    "secondary classification (SOP, protocol, GLP or method) before "
                    "a report can be exported."
                ),
            },
        )
    spec = contract.get_discriminator(discriminator)

    signatures = _latest_signatures(
        db, company_id=company_id, deviation_id=deviation.id
    )
    responsible_ids = [
        row.user_id
        for row in db.query(DeviationResponsible)
        .filter(DeviationResponsible.deviation_id == deviation.id)
        .order_by(DeviationResponsible.created_at)
        .all()
    ]
    names = _user_names(
        db,
        {
            deviation.reported_by_id,
            deviation.study_director_id,
            deviation.responsible_party_id,
            *responsible_ids,
            *(s.signer_id for s in signatures.values()),
        },
    )
    reporter = (
        names.get(deviation.reported_by_id, "") if deviation.reported_by_id else ""
    )

    context: dict = {
        "deviation_number": deviation.deviation_number,
        "Author": reporter,
        "Responsible_Party": reporter,
        "Date_of_Occurrence": format_date(deviation.date_of_occurrence),
        "Description_of_Deviation_Event": deviation.description or "",
        "Directive_Deviated_From": deviation.directive or "",
        "Impact_Assessment": deviation.impact_note or "",
        "Secondary_Classification": _SECONDARY_LABELS.get(
            deviation.secondary_classification.value,
            _label(deviation.secondary_classification),
        ),
        "Severity": _label(deviation.severity),
        "Affected_Animals": deviation.affected_animal or "",
    }
    for stem, meaning, _ in SIGNATURES:
        row = signatures.get(meaning)
        # The templates spell the acknowledgement date without "Signed":
        # `SD_Acknowledgement_Date` beside `Author_Signed_Date`.
        date_key = (
            "SD_Acknowledgement_Date"
            if stem == "SD_Acknowledgement"
            else f"{stem}_Signed_Date"
        )
        context[date_key] = format_date(row.signed_at) if row else ""
        context[f"{stem}_Signature"] = row.signature_image_base64 if row else ""

    if deviation.classification.value == "study":
        context.update(
            {
                "Study_Deviation_Number": deviation.protocol_deviation_number or "",
                # A study not in Study Radar yet is named by its number.
                "Study_Number": deviation.study_number or "",
                "Study_Director_SD": _study_director_name(db, deviation, names),
                "Study_Days": deviation.study_day or "",
            }
        )
        if deviation.study_id:
            study = db.query(Study).filter(Study.id == deviation.study_id).first()
            context["Study_Number"] = (study.study_number or "") if study else ""
    else:
        context.update(
            {
                "Facility_Deviation_Number": deviation.facility_deviation_number or "",
                "Functional_Area": _label(deviation.functional_area),
                # The deviation's Responsible Party (legacy's `director`);
                # rows from before it existed fall back to the first
                # individual responsible.
                "Facility_Director": names.get(deviation.responsible_party_id, "")
                if deviation.responsible_party_id
                else names.get(responsible_ids[0], "")
                if responsible_ids
                else "",
            }
        )

    secondary = deviation.secondary_classification.value
    if secondary in ("sop", "protocol"):
        context.update(
            {
                "SOP_Number": deviation.sop_number or "",
                "SOP_Section_Number": deviation.sop_section or "",
                "SOP_Section_Title": deviation.sop_section_title or "",
            }
        )
    if secondary == "protocol":
        context.update(
            {
                "Protocol_Section_Number": deviation.protocol_section or "",
                "Protocol_Section_Title": deviation.protocol_section_title or "",
            }
        )
    elif secondary == "glp":
        subsection = (
            db.query(GlpSubsection)
            .filter(GlpSubsection.id == deviation.glp_subsection_id)
            .first()
            if deviation.glp_subsection_id
            else None
        )
        glp_name = subsection.name if subsection else ""
        context["GLP_Subsection"] = glp_name
        context["FDA_GLP_Subsection"] = glp_name
    elif secondary == "method":
        context.update(
            {
                "Method_Number": deviation.method_number or "",
                "Method_Section_Number": deviation.method_section or "",
                "Sequence": deviation.method_sequence or "",
            }
        )

    filename = safe_download_name(f"{deviation.deviation_number} {spec.label}")
    return discriminator, context, filename


def deviation_summary(
    db: Session,
    *,
    company_id: UUID,
    deviation_id: UUID,
    uploaded: set[str],
    ready: set[str] = frozenset(),
    on_record: set[str] = frozenset(),
) -> dict:
    deviation = get_deviation(db, company_id=company_id, deviation_id=deviation_id)
    discriminator = discriminator_for(deviation)
    spec = contract.get_discriminator(discriminator) if discriminator else None
    signatures = _latest_signatures(
        db, company_id=company_id, deviation_id=deviation.id
    )
    names = _user_names(db, {s.signer_id for s in signatures.values()})
    return {
        "deviation_id": deviation.id,
        "deviation_number": deviation.deviation_number,
        "state": deviation.state.value,
        "discriminator": discriminator,
        "label": spec.label if spec else None,
        "template_uploaded": discriminator in uploaded if discriminator else False,
        "template_ready": discriminator in ready if discriminator else False,
        "template_on_record": discriminator in on_record if discriminator else False,
        "signatures": [
            {
                "meaning": meaning.value,
                "label": label,
                "signed": meaning in signatures,
                "signed_at": signatures[meaning].signed_at
                if meaning in signatures
                else None,
                "signer_name": names.get(signatures[meaning].signer_id)
                if meaning in signatures
                else None,
                "has_image": bool(signatures[meaning].signature_image_base64)
                if meaning in signatures
                else False,
            }
            for _, meaning, label in SIGNATURES
        ],
    }
