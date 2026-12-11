"""The two study documents: Change Order and Formulation Sheet.

Each builder reads Study Radar, Partners, Sales and the Substance Tracker
one way — models only, nothing written — and returns the context the
template is filled with, under the keys in `domain/contract.py` (Odoo's
names, so the uploaded templates keep working).

Ported from the Odoo addon's `study_tracker.py`, with its defects closed:

* Change-order keys were `change_order_line_text{N}{i}`, so change order 1
  line 12 and change order 11 line 2 wrote the same key. The flat keys are
  still emitted for single-digit N and i; a `change_orders` list carries the
  rest for `{% for %}` loops.
* Which change orders print is a decision, not an accident: drafts and
  approved ones, as in Odoo (Nii, SPEC q10, 2026-10-08); cancelled ones
  never. The change-order value and the total are summed from exactly the
  orders printed, so the page adds up.
* The MSA date came from a field Kamilora's Contacts do not have; it is typed at
  export time (decision 10) and prints as the underscore line when blank.
* A study with reagents but no test articles got no Vehicle. It does now.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Session, selectinload

from api.v1.partners.models import Partner
from api.v1.sales.models import SaleOrder
from api.v1.study_radar.models import (
    ChangeOrderStatus,
    Study,
    StudyChangeOrder,
    StudyFinancials,
)
from api.v1.substance_tracker.domain.custody import SubstanceKind
from api.v1.substance_tracker.models import Substance, SubstanceStudyLink

from ..domain import contract
from ..services import safe_download_name

#: Odoo printed the dates on these two documents as `08-Oct-2026`.
DATE_FORMAT = "%d-%b-%Y"
MSA_BLANK = "_______________________"


def format_number(value: Decimal | float | int | None) -> str:
    """Odoo's `format_number`: thousands separators, no decimals for a whole
    number, two otherwise. `1234` → `1,234`; `1234.5` → `1,234.50`."""
    if value is None:
        return ""
    amount = Decimal(str(value))
    if amount == amount.to_integral_value():
        return f"{amount:,.0f}"
    return f"{amount:,.2f}"


def format_date(value: date | None) -> str:
    return value.strftime(DATE_FORMAT) if value else ""


def get_study(db: Session, *, company_id: UUID, study_id: UUID) -> Study:
    study = (
        db.query(Study)
        .options(
            selectinload(Study.change_orders).selectinload(StudyChangeOrder.lines),
            selectinload(Study.financials),
        )
        .filter(Study.id == study_id, Study.company_id == company_id)
        .first()
    )
    if study is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "study.not_found", "message": "Study not found"},
        )
    return study


#: Which change orders the Change Order document prints. Nii, 2026-10-08
#: (SPEC q10): "drafts included for now" — as Odoo did. Cancelled ones never
#: print. Approved-only is one edit here.
PRINTED_CHANGE_ORDER_STATES = frozenset(
    {ChangeOrderStatus.approved, ChangeOrderStatus.draft}
)


def _printed_change_orders(study: Study) -> list[StudyChangeOrder]:
    orders = [
        co for co in study.change_orders if co.status in PRINTED_CHANGE_ORDER_STATES
    ]
    # Numbered in the order they were raised, which is how the document reads
    # ("Change Order 1, Change Order 2"); `created_at` is set by the server.
    return sorted(
        orders,
        key=lambda co: (co.created_at.timestamp() if co.created_at else 0.0, co.name),
    )


def _sponsor(db: Session, study: Study) -> Partner | None:
    partner_id = study.sponsor_id or study.client_id
    if partner_id is None:
        return None
    return db.query(Partner).filter(Partner.id == partner_id).first()


def _order_number(db: Session, study: Study) -> str | None:
    if study.sale_order_id is None:
        return None
    order = db.query(SaleOrder).filter(SaleOrder.id == study.sale_order_id).first()
    return order.name if order else None


def _financials(study: Study) -> StudyFinancials | None:
    return study.financials


# ── Change Order ──────────────────────────────────────────────────────────


def change_order_ctx(
    db: Session, *, company_id: UUID, study_id: UUID, msa_date: date | None
) -> tuple[dict, str]:
    """Returns (context, download filename)."""
    study = get_study(db, company_id=company_id, study_id=study_id)
    sponsor = _sponsor(db, study)
    orders = _printed_change_orders(study)
    financials = _financials(study)

    # The base is the study's own figure. The change-order value and the total
    # are the sum of the change orders this document prints, so the page adds
    # up: Study Radar's stored `change_order_value` counts approved orders only,
    # and with drafts printed it would disagree with the lines above it.
    base_value = financials.base_study_value if financials else Decimal("0")
    change_value = sum((co.total_value for co in orders), Decimal("0"))
    total_value = base_value + change_value

    address = (
        ", ".join(
            part for part in [sponsor.address_line1, sponsor.address_line2] if part
        )
        if sponsor
        else ""
    )

    context: dict = {
        "partner_id_name": sponsor.name if sponsor else "",
        "address": address,
        "city": (sponsor.city or "") if sponsor else "",
        "country": (sponsor.country or "") if sponsor else "",
        "date_of_msa": format_date(msa_date) if msa_date else MSA_BLANK,
        "study_number": study.study_number or "",
        "study_title": study.title,
        "order_number": _order_number(db, study) or "",
        "number_of_change_orders": len(orders),
        "current_date": format_date(date.today()),
        "study_value": format_number(base_value),
        "str_change_order_value": format_number(change_value),
        "total_value": format_number(total_value),
        "change_orders": [],
    }

    for n, order in enumerate(orders, start=1):
        lines = []
        for i, line in enumerate(order.lines, start=1):
            price = f"$ {format_number(line.price)}"
            lines.append({"description": line.description, "price": price})
            # Odoo's flat keys, kept for the uploaded templates. Beyond one
            # digit the keys collided in Odoo; here they are simply not
            # emitted, and the `change_orders` list carries every line.
            if n <= 9 and i <= 9:
                context[f"change_order_line_text{n}{i}"] = line.description
                context[f"change_order_price{n}{i}"] = price
        context["change_orders"].append(
            {
                "number": n,
                "name": order.name,
                "lines": lines,
                "total": f"$ {format_number(order.total_value)}",
            }
        )

    filename = safe_download_name(f"{study.study_number or 'Study'} Change Order")
    return context, filename


# ── Formulation Sheet ─────────────────────────────────────────────────────


def _study_substances(
    db: Session, *, company_id: UUID, study_id: UUID
) -> list[Substance]:
    return (
        db.query(Substance)
        .join(SubstanceStudyLink, SubstanceStudyLink.substance_id == Substance.id)
        .filter(
            SubstanceStudyLink.study_id == study_id,
            Substance.company_id == company_id,
            Substance.is_active.is_(True),
            Substance.kind.in_([SubstanceKind.test_article, SubstanceKind.reagent]),
        )
        .order_by(Substance.number)
        .all()
    )


def formulation_sheet_ctx(
    db: Session, *, company_id: UUID, study_id: UUID
) -> tuple[dict, str]:
    study = get_study(db, company_id=company_id, study_id=study_id)
    substances = _study_substances(db, company_id=company_id, study_id=study_id)
    test_articles = [s for s in substances if s.kind == SubstanceKind.test_article]
    reagents = [s for s in substances if s.kind == SubstanceKind.reagent]

    context: dict = {
        "study_number": study.study_number or "",
        "study_title": study.title,
        "Vehicle": "",
        "solution_id": "",
        "reagent_expiration_date": "",
        "test_substances": [],
        "reagents": [],
    }
    for n, article in enumerate(test_articles, start=1):
        row = {
            "number": n,
            "name": article.name or "",
            "batch": article.batch_lot_number or "",
            "expiration_date": format_date(article.expiration_date),
            "substance_number": article.number,
        }
        context["test_substances"].append(row)
        context[f"test_substance{n}"] = row["name"]
        context[f"test_substance_batch{n}"] = row["batch"]
        context[f"test_substance_exp_date{n}"] = row["expiration_date"]
    for reagent in reagents:
        context["reagents"].append(
            {
                "name": reagent.name or "",
                "substance_number": reagent.number,
                "expiration_date": format_date(reagent.expiration_date),
            }
        )
    if reagents:
        first = reagents[0]
        context["Vehicle"] = first.name or ""
        context["solution_id"] = first.number
        context["reagent_expiration_date"] = format_date(first.expiration_date)

    filename = safe_download_name(f"{study.study_number or 'Study'} Formulation Sheet")
    return context, filename


# ── Summary for the Exports page ─────────────────────────────────────────


def study_summary(
    db: Session,
    *,
    company_id: UUID,
    study_id: UUID,
    uploaded: set[str],
    ready: set[str] = frozenset(),
    on_record: set[str] = frozenset(),
) -> dict:
    study = get_study(db, company_id=company_id, study_id=study_id)
    sponsor = _sponsor(db, study)
    substances = _study_substances(db, company_id=company_id, study_id=study_id)
    orders = study.change_orders
    return {
        "study_id": study.id,
        "study_number": study.study_number,
        "title": study.title,
        "sponsor_name": sponsor.name if sponsor else None,
        "order_number": _order_number(db, study),
        "approved_change_orders": sum(
            1 for co in orders if co.status == ChangeOrderStatus.approved
        ),
        "draft_change_orders": sum(
            1 for co in orders if co.status == ChangeOrderStatus.draft
        ),
        "test_articles": sum(
            1 for s in substances if s.kind == SubstanceKind.test_article
        ),
        "reagents": sum(1 for s in substances if s.kind == SubstanceKind.reagent),
        "templates": [
            {
                "discriminator": spec.code,
                "label": spec.label,
                "uploaded": spec.code in uploaded,
                "ready": spec.code in ready,
                "on_record": spec.code in on_record,
            }
            for spec in contract.discriminators_for(contract.ENTITY_STUDY)
        ],
    }
