"""Printable versions of the three inventory reports (NAP-214).

Same three-layer stack the SOP module uses, because that is what the user
pointed at: a pure query function, a context builder that shapes it for print,
and a Jinja template. Nothing here computes stock — it reformats what
``valuation.py`` and ``moves.py`` already return, so the PDF and the screen can
never disagree about a number.

``_company_ctx`` is a local copy rather than a shared helper. Four modules
already carry their own (accounting, sop_tracker, purchase, sales) and
promoting one is a change to ``core`` — out of scope for this module's work.
The duplication is noted here so whoever consolidates them finds all five.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """Letterhead, matching the SOP reports field for field.

    Scoped to the caller's company, unlike the four `.first()` copies elsewhere
    — those predate multi-tenancy in these modules and print the wrong header
    for every tenant but the first.
    """
    from core.report_engine import fetch_logo_as_base64

    company = db.query(Company).filter_by(id=company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    address_parts = filter(
        None,
        [
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        ],
    )
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": (
            company.decimal_accuracy if company.decimal_accuracy is not None else 2
        ),
        "currency": company.default_currency or "USD",
    }


def _money(value) -> str:
    return f"{Decimal(str(value or 0)):,.2f}"


def _qty(value) -> str:
    """Trim the trailing zeros a Numeric(18,6) carries — 10.000000 reads as 10."""
    d = Decimal(str(value or 0)).normalize()
    return f"{d:f}"


def valuation_pdf_ctx(
    db: Session, *, company_id: UUID, category_ids: list[UUID] | None = None
) -> dict:
    """Inventory Valuation, for print.

    Unfiltered, the reconciliation is the company's: total stock value against
    the Stock Valuation balance. Filtered, it is the selection's: the rows'
    value against what those products' movements posted to the account — the
    same figures the screen shows, so a printed copy never disagrees with it.
    """
    from .valuation import valuation_report

    report = valuation_report(db, company_id, category_ids=category_ids)
    filtered = bool(category_ids)

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Inventory Valuation",
            "subtitle": "On-hand stock at current cost",
            "print_date": datetime.now(UTC),
        },
        "meta": {
            "filtered": filtered,
            "categories": ", ".join(
                c.category_name or "Uncategorised" for c in report.by_category
            )
            or "All",
            "reconcilable": report.reconcilable,
            "unsplit_moves": report.selection_unsplit_moves,
        },
        "stats": {
            "products": len(report.lines),
            "selection_value": _money(report.selection_value),
            "total_value": _money(report.total_value),
            "account_balance": _money(
                report.selection_account_balance
                if filtered and report.selection_account_balance is not None
                else report.account_balance
            ),
            "difference": _money(
                report.selection_difference
                if filtered and report.selection_difference is not None
                else report.difference
            ),
        },
        "items": [
            {
                "product_name": line.product_name,
                "category_name": line.category_name or "—",
                "quantity": _qty(line.quantity),
                "unit_cost": _money(line.unit_cost),
                "value": _money(line.value),
            }
            for line in report.lines
        ],
        "by_category": [
            {
                "category_name": c.category_name or "Uncategorised",
                "value": _money(c.value),
            }
            for c in report.by_category
        ],
    }


def reconciliation_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    kind: str | None = None,
    sort=None,
    q: str | None = None,
    partner_id: UUID | None = None,
    no_partner: bool = False,
    min_age_days: int | None = None,
) -> dict:
    """Stock Reconciliation — what moved but has no paperwork against it yet.

    Filtered exactly as the screen is (the same ``reconciliation_rows``), and
    the filters are named in ``meta`` so a printed slice cannot be read as the
    whole balance.

    Note what is absent: stock issued to a study or a facility room. It is
    consumed, not sold, and no invoice is ever coming for it (NAP-213), so
    listing it would be an outstanding balance nobody could clear.
    """
    from api.v1.partners.models import Partner

    from .settlement import (
        ReconciliationSort,
        reconciliation_rows,
        reconciliation_summary,
        sort_reconciliation_rows,
    )

    rows = sort_reconciliation_rows(
        reconciliation_rows(
            db,
            company_id,
            kind=kind,
            q=q,
            partner_id=partner_id,
            no_partner=no_partner,
            min_age_days=min_age_days,
        ),
        sort or ReconciliationSort.age,
    )
    totals = reconciliation_summary(rows)
    report = {
        "input_total": totals["input_total"],
        "output_total": totals["output_total"],
    }

    filters = []
    if kind:
        filters.append(
            {
                "label": "Side",
                "value": "Stock Input (received, not billed)"
                if kind == "input"
                else "Stock Output (delivered, not invoiced)",
            }
        )
    if q and q.strip():
        filters.append({"label": "Search", "value": f"“{q.strip()}”"})
    if partner_id:
        partner = (
            db.query(Partner).filter_by(id=partner_id, company_id=company_id).first()
        )
        filters.append(
            {"label": "Partner", "value": partner.name if partner else "(unknown)"}
        )
    if no_partner:
        filters.append({"label": "Partner", "value": "None named"})
    if min_age_days:
        filters.append({"label": "Age", "value": f"{min_age_days}+ days"})

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Stock Reconciliation",
            "subtitle": "Goods moved, not yet invoiced",
            "print_date": datetime.now(UTC),
        },
        "meta": {
            "input_total": _money(report.get("input_total")),
            "output_total": _money(report.get("output_total")),
            "filters": filters,
        },
        "stats": {
            "movements": len(rows),
            "input_total": _money(report.get("input_total")),
            "output_total": _money(report.get("output_total")),
        },
        "items": [
            {
                "picking_name": r.get("picking_name") or "—",
                "kind": (
                    ("Returned to vendor" if r.get("is_return") else "Received")
                    if r.get("kind") == "input"
                    else ("Returned by customer" if r.get("is_return") else "Delivered")
                ),
                "partner_name": r.get("partner_name") or "—",
                "product_name": r.get("product_name") or "—",
                "quantity_moved": _qty(r.get("quantity_moved")),
                "quantity_settled": _qty(r.get("quantity_settled")),
                "quantity_outstanding": _qty(r.get("quantity_outstanding")),
                "value_outstanding": _money(r.get("value_outstanding")),
            }
            for r in rows
        ],
    }


#: How a movement's state reads on paper — the screen's badge names.
_MOVE_STATE_LABELS = {
    "draft": "Draft",
    "confirmed": "Ready",
    "in_transit": "In transit",
    "done": "Done",
    "cancel": "Cancelled",
}


def _move_filter_lines(
    db: Session,
    company_id: UUID,
    *,
    q=None,
    product_id=None,
    location_id=None,
    location_dest_id=None,
    picking_type_id=None,
    states=None,
) -> list[dict]:
    """Every filter the screen had on, by name, for the top of the printout.

    Names rather than ids: "From: WH/Stock/Aisle B" is something a reader can
    check against the shelf; a UUID is not. A filter whose id no longer
    resolves still gets a line, so a printout never looks less filtered than
    it was.
    """
    from api.v1.products.models import ProductVariant
    from api.v1.products.services import _variant_display_name

    from .models import StockLocation, StockPickingType

    lines = []
    if q and q.strip():
        lines.append({"label": "Search", "value": f"“{q.strip()}”"})
    if product_id:
        variant = (
            db.query(ProductVariant)
            .filter_by(id=product_id, company_id=company_id)
            .first()
        )
        lines.append(
            {
                "label": "Product",
                "value": _variant_display_name(variant.template, variant)
                if variant
                else "(unknown product)",
            }
        )
    for label, loc_id in (("From", location_id), ("To", location_dest_id)):
        if not loc_id:
            continue
        # Shared virtual ends (Vendors, Customers) have no company.
        loc = (
            db.query(StockLocation)
            .filter(
                StockLocation.id == loc_id,
                (StockLocation.company_id == company_id)
                | StockLocation.company_id.is_(None),
            )
            .first()
        )
        lines.append(
            {"label": label, "value": loc.complete_name if loc else "(unknown)"}
        )
    if picking_type_id:
        kind = (
            db.query(StockPickingType)
            .filter_by(id=picking_type_id, company_id=company_id)
            .first()
        )
        lines.append(
            {"label": "Operation", "value": kind.name if kind else "(unknown)"}
        )
    if states:
        names = [_MOVE_STATE_LABELS.get(getattr(s, "value", s), str(s)) for s in states]
        lines.append({"label": "Status", "value": ", ".join(names)})
    return lines


def product_moves_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    product_id: UUID | None = None,
    location_id: UUID | None = None,
    location_dest_id: UUID | None = None,
    picking_type_id: UUID | None = None,
    states=None,
    date_from=None,
    date_to=None,
) -> dict:
    """Product Moves — every movement, with who and when.

    Takes every filter the screen offers, so Print prints what is on screen
    (every page of it) rather than the tenant's whole history. The filters are
    echoed into ``meta`` so a printed copy says what it was filtered by. A
    report that does not is one somebody will read as the whole picture six
    months from now.
    """
    from .moves import build_move_rows, moves_query

    # `moves_query` returns a Select and takes company_id positionally; the
    # screen runs it through the paginator, so the print path executes it and
    # uses the same row builder — one shape, two outputs, one set of filters.
    filters = {
        "q": q,
        "product_id": product_id,
        "location_id": location_id,
        "location_dest_id": location_dest_id,
        "picking_type_id": picking_type_id,
        "states": states,
    }
    stmt = moves_query(company_id, date_from=date_from, date_to=date_to, **filters)
    rows = build_move_rows(list(db.execute(stmt).scalars().all()))
    lines = _move_filter_lines(db, company_id, **filters)

    return {
        "company": _company_ctx(db, company_id),
        "report": {
            "title": "Product Moves",
            "subtitle": "Stock movement history",
            "print_date": datetime.now(UTC),
        },
        "meta": {
            "date_from": date_from,
            "date_to": date_to,
            "filters": lines,
            "filtered": bool(lines) or any([date_from, date_to]),
        },
        "stats": {"movements": len(rows)},
        "items": [
            {
                "date": r.get("date"),
                "reference": r.get("reference") or "—",
                "product_name": r.get("product_name") or "—",
                "quantity": _qty(r.get("quantity")),
                "location_name": r.get("location_name") or "—",
                "location_dest_name": r.get("location_dest_name") or "—",
                # Who each end is, when it is not one of our shelves — printed
                # above the location, the same as the screen.
                "location_party": r.get("location_party"),
                "location_dest_party": r.get("location_dest_party"),
                "user_name": r.get("user_name") or "—",
            }
            for r in rows
        ],
    }
