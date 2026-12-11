"""Seed Study Radar's configuration, one set per company.

The values below are transcribed from the legacy Odoo module's
``data/study_data.xml``, ``study_data_activities.xml``, ``study_data_site.xml``,
``study_data_species.xml`` and ``study_data_duration.xml``. Two deliberate
departures:

* **Every record gains a stable ``code``.** The legacy data keyed business rules
  off display names (``status.name like 'Experimental'``), which breaks on a
  rename or a translation (spec 9.5). The codes here are what
  ``domain/revenue.py`` and ``domain/state_machine.py`` match on.
* **Retired values are not seeded.** The legacy species file keeps seven retired
  species commented out; historic studies that reference them will come across
  with the ETL, which can create them as inactive rows then.

Idempotent and additive: an existing code is left exactly as it is, so a tenant
that has renamed a status or adjusted a percentage keeps both.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from .models import (
    InvoiceScheduleTemplate,
    MilestoneTemplate,
    MilestoneTemplateLine,
    ReferenceDomain,
    ReferenceValue,
    StatusOperation,
    StudyActivity,
    StudyStatus,
)

logger = logging.getLogger(__name__)


# ── The status ladder ─────────────────────────────────────────────────────────
#
# (code, name, sequence, percentage, operation, state_association)
#
# The percentages sum to 100 across uninitiated -> draft_report_delivered, which
# is the property `/statuses/ladder-check` reports on.
#
# Two corrections to the legacy ladder, both forced by making state and status
# line up one-to-one (the legacy `state_association` was a free-text char field
# that simply had no row for two of the states):
#
#   * `blue_sky` and `won` are added at 0%. The legacy data has no status for
#     either, yet `state` has both, so a study in those states derived no status
#     at all and therefore no percentage.
#   * "Advanced Negotiation" is dropped. Its state was already commented out of
#     the legacy selection list, so nothing could reach it.
#
# "Terminated" carries 100% with no state of its own: the legacy data uses it to
# recognise a study's full value when work stops early. It is seeded inactive so
# it stays out of the ladder total until a tenant deliberately turns it on.
STATUSES: list[tuple[str, str, int, str, StatusOperation, str | None, bool]] = [
    ("new", "New", 1, "0", StatusOperation.sales, "new", True),
    ("negotiation", "Negotiation", 2, "0", StatusOperation.sales, "negotiation", True),
    ("blue_sky", "Blue Sky", 3, "0", StatusOperation.sales, "blue_sky", True),
    ("won", "Won", 4, "0", StatusOperation.sales, "won", True),
    (
        "uninitiated",
        "Uninitiated",
        5,
        "10",
        StatusOperation.operational,
        "uninitiated",
        True,
    ),
    (
        "protocol_issued",
        "Protocol Issued",
        6,
        "30",
        StatusOperation.operational,
        "protocol_issued",
        True,
    ),
    (
        "experimental",
        "Experimental",
        7,
        "35",
        StatusOperation.operational,
        "experimental",
        True,
    ),
    (
        "report_typing",
        "Report Typing",
        8,
        "10",
        StatusOperation.operational,
        "report_typing",
        True,
    ),
    (
        "unaudited_draft_report_delivered",
        "Unaudited Draft Report Delivered",
        9,
        "10",
        StatusOperation.operational,
        "unaudited_draft_report_delivered",
        True,
    ),
    (
        "draft_report_delivered",
        "Draft Report Delivered",
        10,
        "5",
        StatusOperation.operational,
        "draft_report_delivered",
        True,
    ),
    (
        "final_report_delivered",
        "Final Report Delivered",
        11,
        "0",
        StatusOperation.operational,
        "final_report_delivered",
        True,
    ),
    (
        "archived",
        "Archived",
        12,
        "0",
        StatusOperation.post_operational,
        "completed",
        True,
    ),
    (
        "cancelled",
        "Cancelled",
        13,
        "0",
        StatusOperation.post_operational,
        "cancelled",
        True,
    ),
    (
        "terminated",
        "Terminated",
        14,
        "100",
        StatusOperation.post_operational,
        None,
        False,
    ),
]


# ── Activities ────────────────────────────────────────────────────────────────
#
# (code, name, status_code, sequence, is_default, include_on_email, is_core)
#
# `include_on_email` reproduces the legacy flag marking the activities that
# appear on the milestone notification digest.
ACTIVITIES: list[tuple[str, str, str, int, bool, bool, bool]] = [
    # Uninitiated
    ("order_test_system", "Order Test System", "uninitiated", 10, True, True, True),
    ("assign_room", "Assign Room", "uninitiated", 20, True, False, False),
    ("create_protocol", "Create Protocol", "uninitiated", 30, True, False, True),
    ("protocol_review", "Protocol Review", "uninitiated", 40, True, False, False),
    (
        "send_protocol_to_client",
        "Send Protocol to Client",
        "uninitiated",
        50,
        True,
        False,
        True,
    ),
    (
        "test_system_arrival",
        "Test System Arrival",
        "uninitiated",
        60,
        True,
        True,
        True,
    ),
    (
        "test_system_released",
        "Test System Released/Randomized",
        "uninitiated",
        70,
        True,
        True,
        False,
    ),
    # Protocol Issued
    (
        "client_signs_protocol",
        "Client Signs Protocol",
        "protocol_issued",
        10,
        True,
        False,
        True,
    ),
    (
        "study_director_signs_protocol",
        "Study Director Signs Protocol",
        "protocol_issued",
        20,
        True,
        True,
        True,
    ),
    # Experimental
    ("dosing", "Dosing", "experimental", 10, True, True, True),
    ("necropsy", "Necropsy", "experimental", 20, True, True, True),
    (
        "data_collection_review",
        "Data Collection/Review",
        "experimental",
        30,
        True,
        False,
        False,
    ),
    ("type_reports", "Type Report(s)", "experimental", 40, True, False, False),
    ("ship_samples", "Ship Samples", "experimental", 50, True, True, False),
    # Report Typing
    ("format_reports", "Format Report(s)", "report_typing", 10, True, False, False),
    (
        "send_unaudited_draft",
        "Send Unaudited Draft",
        "report_typing",
        20,
        True,
        True,
        True,
    ),
    # Unaudited Draft Report Delivered
    (
        "review_respond_unaudited_draft",
        "Review/Respond to Unaudited Draft",
        "unaudited_draft_report_delivered",
        10,
        True,
        True,
        False,
    ),
    (
        "qa_reports",
        "QA Report(s)",
        "unaudited_draft_report_delivered",
        20,
        True,
        False,
        True,
    ),
    (
        "send_draft",
        "Send Draft",
        "unaudited_draft_report_delivered",
        30,
        True,
        False,
        True,
    ),
    # Draft Report Delivered
    (
        "review_respond_draft",
        "Review/Respond to Draft",
        "draft_report_delivered",
        10,
        True,
        False,
        False,
    ),
    (
        "finalize_report",
        "Finalize Report",
        "draft_report_delivered",
        20,
        True,
        True,
        True,
    ),
    (
        "send_final_report",
        "Send Final Report",
        "draft_report_delivered",
        30,
        True,
        False,
        True,
    ),
    # Final Report Delivered
    ("archive_study", "Archive Study", "final_report_delivered", 10, True, False, True),
    # Archived
    ("notify_accounting", "Notify Accounting", "archived", 10, True, False, False),
]


# ── Reference values ──────────────────────────────────────────────────────────
#
# domain -> [(code, label, sequence, extra)]
#
# `number_value` in `extra` is what study-number composition reads (spec 5.2);
# only study_code, site and species carry one.
REFERENCE_VALUES: dict[ReferenceDomain, list[tuple[str, str, int, dict[str, Any]]]] = {
    ReferenceDomain.study_code: [
        ("non_glp", "Non GLP", 10, {"number_value": 1}),
        ("glp", "GLP", 20, {"number_value": 2}),
        ("colonies", "Colonies", 30, {"number_value": 3}),
        ("validation", "Validation", 40, {"number_value": 4}),
    ],
    ReferenceDomain.site: [
        ("kansas", "Kansas", 10, {"number_value": 1}),
        ("outsourced", "Outsourced", 20, {"number_value": 2}),
    ],
    ReferenceDomain.species: [
        ("mouse", "Mouse", 10, {"number_value": 0}),
        ("rat", "Rat", 20, {"number_value": 1}),
        ("rabbit", "Rabbit", 30, {"number_value": 2}),
        ("cat", "Cat", 40, {"number_value": 3}),
        ("dog", "Dog", 50, {"number_value": 4}),
        ("minipig", "Minipig", 60, {"number_value": 5}),
        ("nhp", "Non Human Primate", 70, {"number_value": 6}),
        ("in_vitro", "In-Vitro", 80, {"number_value": 7}),
        ("other", "Other", 90, {"number_value": 8}),
    ],
    ReferenceDomain.category: [
        ("pharmaceutical", "Pharmaceutical", 10, {}),
        ("chemical", "Chemical", 20, {}),
    ],
    ReferenceDomain.study_type: [
        ("toxicology", "Toxicology", 10, {}),
        ("pharmacokinetics", "Pharmacokinetics", 20, {}),
        ("pharmacology", "Pharmacology", 30, {}),
        ("analytical", "Analytical", 40, {}),
        ("facility", "Facility", 50, {}),
        ("undefined", "Undefined", 60, {}),
    ],
    ReferenceDomain.study_subtype: [
        ("in_vivo_dermal", "In-vivo dermal", 10, {}),
        ("in_vivo_ocular", "In-vivo ocular", 20, {}),
        ("in_vivo_sensitization", "In-vivo sensitization", 30, {}),
        ("in_vitro_dermal", "In-vitro dermal", 40, {}),
        ("in_vitro_ocular", "In-vitro ocular", 50, {}),
        ("in_vitro_sensitization", "In-vitro sensitization", 60, {}),
    ],
    ReferenceDomain.functional_endpoint: [
        ("cardiovascular", "Cardiovascular", 10, {}),
        ("cns", "CNS", 20, {}),
        ("respiratory", "Respiratory", 30, {}),
        ("combination", "Combination", 40, {}),
        ("gi_tract", "GI Tract", 50, {}),
        ("renal", "Renal", 60, {}),
        ("other", "Other", 70, {}),
    ],
    ReferenceDomain.guideline: [
        ("oecd_414", "OECD 414", 10, {}),
        ("oecd_415", "OECD 415", 20, {}),
        ("oecd_416", "OECD 416", 30, {}),
        ("oecd_421", "OECD 421", 40, {}),
        ("oecd_422", "OECD 422", 50, {}),
        ("oecd_443", "OECD 443", 60, {}),
    ],
    ReferenceDomain.dose_route_complexity: [
        ("basic", "Basic", 10, {}),
        ("complex_1", "Complex 1", 20, {}),
        ("complex_2", "Complex 2", 30, {}),
    ],
    ReferenceDomain.recovery: [
        ("none", "None", 10, {}),
        ("up_to_2_weeks", "Up to 2 weeks", 20, {}),
        ("up_to_4_weeks", "Up to 4 weeks", 30, {}),
        ("over_4_weeks", "> 4 Weeks", 40, {}),
    ],
    ReferenceDomain.frequency_of_administration: [
        ("single", "Single Admin", 10, {}),
        ("3x_4x_daily", "3X-4X Daily", 20, {}),
        ("2x_daily", "2X Daily", 30, {}),
        ("daily", "Daily", 40, {}),
        ("2x_3x_weekly", "2X-3X Weekly", 50, {}),
        ("weekly", "Weekly", 60, {}),
        ("monthly", "Monthly", 70, {}),
    ],
    ReferenceDomain.duration: [
        ("up_to_1_week", "Up to 1 week", 10, {}),
        ("up_to_2_weeks", "Up to 2 weeks", 20, {}),
        ("up_to_4_weeks", "Up to 4 weeks", 30, {}),
        ("up_to_6_weeks", "Up to 6 weeks", 40, {}),
        ("up_to_10_weeks", "Up to 10 weeks", 50, {}),
        ("up_to_13_weeks", "Up to 13 weeks", 60, {}),
        ("up_to_3_months", "Up to 3 months", 70, {}),
        ("up_to_6_months", "Up to 6 months", 80, {}),
        ("up_to_9_months", "Up to 9 months", 90, {}),
        ("up_to_1_year", "Up to 1 year", 100, {}),
        ("up_to_18_months", "Up to 1.5 years", 110, {}),
        ("up_to_2_years", "Up to 2 years", 120, {}),
    ],
    ReferenceDomain.post_in_life_duration: [
        ("6_weeks", "6 Weeks", 10, {}),
        ("7_weeks", "7 Weeks", 20, {}),
        ("8_weeks", "8 Weeks", 30, {}),
        ("9_weeks", "9 Weeks", 40, {}),
        ("6_weeks_glp", "6 Weeks (GLP)", 50, {}),
        ("7_weeks_glp", "7 Weeks (GLP)", 60, {}),
        ("8_weeks_glp", "8 Weeks (GLP)", 70, {}),
        ("9_weeks_glp", "9 Weeks (GLP)", 80, {}),
        ("10_weeks_glp", "10 Weeks (GLP)", 90, {}),
        ("12_weeks_glp", "12 Weeks (GLP)", 100, {}),
    ],
    ReferenceDomain.contributor_type: [
        ("principal_investigator", "Principal Investigator", 10, {}),
        ("co_investigator", "Co-Investigator", 20, {}),
        ("technician", "Technician", 30, {}),
        ("consultant", "Consultant", 40, {}),
    ],
}

# Dose routes, tagged with their complexity. Split out because they are the one
# domain whose rows carry a parent, and inlining the parent lookup above would
# obscure the shape of every other domain.
DOSE_ROUTES: list[tuple[str, str, int, str]] = [
    ("oral_gavage", "Oral (Gavage/Pilling)", 10, "basic"),
    ("diet", "Diet", 20, "basic"),
    ("intramuscular", "Intramuscular", 30, "basic"),
    ("subcutaneous", "Subcutaneous", 40, "basic"),
    ("iv_bolus", "IV Bolus", 50, "basic"),
    ("dermal_without_occlusion", "Dermal (without occlusion)", 60, "basic"),
    ("intraperitoneal", "Intraperitoneal", 70, "basic"),
    ("none", "None", 80, "basic"),
    ("dermal_with_occlusion", "Dermal (with occlusion)", 90, "complex_1"),
    ("infusion", "Infusion", 100, "complex_1"),
    ("intrarticular", "Intrarticular", 110, "complex_1"),
    ("intracutaneous", "Intracutaneous", 120, "complex_1"),
    ("intra_duodenal", "Intra-duodenal", 130, "complex_1"),
    ("intranasal", "Intranasal", 140, "complex_1"),
    ("intravesical", "Intravesical", 150, "complex_1"),
    ("ocular_topical", "Ocular (topical)", 160, "complex_1"),
    ("rectal", "Rectal", 170, "complex_1"),
    ("vaginal", "Vaginal", 180, "complex_1"),
    ("inhalation", "Inhalation", 190, "complex_2"),
    ("intracerebral", "Intracerebral", 200, "complex_2"),
    ("intravitreal", "Intravitreal", 210, "complex_2"),
    ("surgical", "Surgical", 220, "complex_2"),
    ("multiroute", "Multiroute", 230, "complex_2"),
    ("other", "Other", 240, "complex_2"),
]

#: The default milestone template, built from every activity flagged is_default.
#: One template per study type is the legacy arrangement; a single "standard"
#: template is the honest starting point until the business supplies per-type
#: offsets, which the legacy data never carried either.
DEFAULT_TEMPLATE_CODE = "standard"


def _existing_codes(db: Session, model, company_id: UUID) -> set[str]:
    return {
        code for (code,) in db.query(model.code).filter(model.company_id == company_id)
    }


def _seed_statuses(db: Session, company_id: UUID) -> int:
    existing = _existing_codes(db, StudyStatus, company_id)
    created = 0
    for code, name, sequence, pct, operation, state, is_active in STATUSES:
        if code in existing:
            continue
        db.add(
            StudyStatus(
                company_id=company_id,
                code=code,
                name=name,
                sequence=sequence,
                percentage=pct,
                operation=operation.value,
                state_association=state,
                valid_for_reporting=True,
                is_active=is_active,
            )
        )
        created += 1
    if created:
        # Flush rather than commit: activities below need the status ids, and
        # the caller still owns the transaction.
        db.flush()
    return created


def _seed_reference_values(db: Session, company_id: UUID) -> int:
    existing = {
        (domain, code)
        for (domain, code) in db.query(
            ReferenceValue.domain, ReferenceValue.code
        ).filter(ReferenceValue.company_id == company_id)
    }

    created = 0
    for domain, rows in REFERENCE_VALUES.items():
        for code, label, sequence, extra in rows:
            if (domain.value, code) in existing:
                continue
            db.add(
                ReferenceValue(
                    company_id=company_id,
                    domain=domain.value,
                    code=code,
                    label=label,
                    sequence=sequence,
                    extra=extra,
                    is_active=True,
                )
            )
            created += 1
    if created:
        db.flush()

    # Dose routes, once their complexities exist.
    complexities = {
        row.code: row.id
        for row in db.query(ReferenceValue).filter(
            ReferenceValue.company_id == company_id,
            ReferenceValue.domain == ReferenceDomain.dose_route_complexity.value,
        )
    }
    for code, label, sequence, complexity_code in DOSE_ROUTES:
        if (ReferenceDomain.dose_route.value, code) in existing:
            continue
        db.add(
            ReferenceValue(
                company_id=company_id,
                domain=ReferenceDomain.dose_route.value,
                code=code,
                label=label,
                sequence=sequence,
                parent_id=complexities.get(complexity_code),
                extra={},
                is_active=True,
            )
        )
        created += 1
    if created:
        db.flush()
    return created


def _seed_activities(db: Session, company_id: UUID) -> int:
    status_ids = {
        row.code: row.id
        for row in db.query(StudyStatus).filter(StudyStatus.company_id == company_id)
    }
    existing = _existing_codes(db, StudyActivity, company_id)

    created = 0
    for code, name, status_code, seq, is_default, on_email, is_core in ACTIVITIES:
        if code in existing:
            continue
        status_id = status_ids.get(status_code)
        if status_id is None:
            # A tenant that deleted a seeded status should not block the rest of
            # the catalogue from seeding.
            logger.warning(
                "study_radar seed: activity %s skipped, status %s missing",
                code,
                status_code,
            )
            continue
        db.add(
            StudyActivity(
                company_id=company_id,
                code=code,
                name=name,
                status_id=status_id,
                sequence=seq,
                is_default=is_default,
                is_core_milestone=is_core,
                include_on_email=on_email,
                is_active=True,
            )
        )
        created += 1
    if created:
        db.flush()
    return created


def _seed_default_template(db: Session, company_id: UUID) -> int:
    existing = (
        db.query(MilestoneTemplate)
        .filter(
            MilestoneTemplate.company_id == company_id,
            MilestoneTemplate.code == DEFAULT_TEMPLATE_CODE,
        )
        .first()
    )
    if existing is not None:
        return 0

    activities = (
        db.query(StudyActivity)
        .join(StudyStatus, StudyActivity.status_id == StudyStatus.id)
        .filter(
            StudyActivity.company_id == company_id,
            StudyActivity.is_default.is_(True),
        )
        .order_by(StudyStatus.sequence, StudyActivity.sequence)
        .all()
    )
    if not activities:
        return 0

    template = MilestoneTemplate(
        company_id=company_id,
        code=DEFAULT_TEMPLATE_CODE,
        name="Standard Study",
        is_default_for_type=False,
        is_active=True,
    )
    # Chain each line to its predecessor so the date cascade has something to
    # walk. Offsets stay at zero: the legacy templates carried no durations
    # either, and inventing them would quietly fabricate a schedule.
    previous_id = None
    for index, activity in enumerate(activities, start=1):
        template.lines.append(
            MilestoneTemplateLine(
                company_id=company_id,
                activity_id=activity.id,
                previous_activity_id=previous_id,
                sequence=index * 10,
                offset_days_from_previous=0,
                duration_days=0,
                is_core_milestone=activity.is_core_milestone,
            )
        )
        previous_id = activity.id

    db.add(template)
    db.flush()
    return 1


#: The billing ladder, as percentages of the base study value against the status
#: whose arrival makes each stage billable. They sum to 100 -- the data-quality
#: check (spec 9.10) says so out loud, and a ladder that does not either leaves
#: part of every study unbilled or over-bills it.
#:
#: The legacy module carried six stages with no percentages attached at all;
#: what was actually billed came from matching invoice line subtotals after the
#: fact. These are the shape the business described, and are meant to be edited
#: from the config screen rather than treated as fixed.
INVOICE_SCHEDULE_TEMPLATES: list[tuple[str, str, str, int, str]] = [
    ("award", "On Award", "20.00", 10, "won"),
    ("study_set_up", "Study Set-Up", "15.00", 20, "uninitiated"),
    ("protocol_issued", "Protocol Issued", "20.00", 30, "protocol_issued"),
    ("in_life_start", "In-Life Start", "25.00", 40, "experimental"),
    ("report_typing", "Report Typing", "10.00", 50, "report_typing"),
    (
        "draft_report",
        "Draft Report Delivered",
        "10.00",
        60,
        "draft_report_delivered",
    ),
]


def _seed_invoice_schedule_templates(db: Session, company_id: UUID) -> int:
    existing = _existing_codes(db, InvoiceScheduleTemplate, company_id)
    statuses = {
        code: status_id
        for code, status_id in db.query(StudyStatus.code, StudyStatus.id).filter(
            StudyStatus.company_id == company_id
        )
    }

    created = 0
    for code, name, percentage, sequence, status_code in INVOICE_SCHEDULE_TEMPLATES:
        if code in existing:
            continue
        db.add(
            InvoiceScheduleTemplate(
                company_id=company_id,
                code=code,
                name=name,
                percentage=Decimal(percentage),
                sequence=sequence,
                status_to_invoice_at_id=statuses.get(status_code),
                is_default=True,
                is_active=True,
            )
        )
        created += 1
    if created:
        db.flush()
    return created


def seed_study_radar_for_company(db: Session, company_id: UUID) -> dict[str, int]:
    """Give one company any configuration it is missing.

    Idempotent and additive. Does not commit — the caller owns the transaction,
    matching ``sequences/seed.py``.
    """
    return {
        "statuses": _seed_statuses(db, company_id),
        "reference_values": _seed_reference_values(db, company_id),
        "activities": _seed_activities(db, company_id),
        "templates": _seed_default_template(db, company_id),
        "invoice_schedule_templates": _seed_invoice_schedule_templates(db, company_id),
    }


def seed_study_radar_defaults(db: Session) -> None:
    """Entry point — top up every company. Safe to run repeatedly."""
    from api.v1.company.models import Company

    for company in db.query(Company).all():
        seed_study_radar_for_company(db, company.id)
    db.commit()
