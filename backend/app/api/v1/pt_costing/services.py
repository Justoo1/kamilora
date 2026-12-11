"""Cost Estimate — catalogue CRUD, the estimate lifecycle (build, price,
quote, revise), and the breakdown popup's numbers.

Reuses, one-way: `products` (reading/creating products), `sales` (creating
and rewriting the linked quotation), `sequences` (the `EST/00042` counter),
`partners`. None of those import from here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import TypeVar
from uuid import UUID

from fastapi import HTTPException
from fastapi import status as http_status
from sqlalchemy.orm import Query, Session, selectinload

from api.v1.partners.models import Partner
from api.v1.products import services as products_services
from api.v1.products.models import ProductTemplate, ProductVariant
from api.v1.products.schemas import ProductTemplateCreate
from api.v1.sales import services as sales_services
from api.v1.sales.schemas import (
    SaleOrderCreate,
    SaleOrderLineCreate,
    SaleOrderLineUpdate,
)
from api.v1.sequences import services as sequences_services
from core.db import safe_commit
from core.delete_guard import assert_not_referenced
from core.model import BaseModel

from .models import (
    CostDirectLine,
    CostEstimate,
    CostEstimateState,
    CostingSettings,
    CostKind,
    CostPkExpenseLine,
    CostPkModelLine,
    CostPkProductionLine,
    CostPkSampleLine,
    CostTask,
    CostTaskLine,
    CostType,
    DirectCost,
    LineDisplayType,
    PkExpense,
    PkModel,
    PkProduction,
    PkSample,
    TaskPhase,
)
from .schemas import AnalyticTotals

ENTITY = "cost_estimate"
SEQUENCE_CODE = "est"

T = TypeVar("T", bound=BaseModel)

#: Fixed iteration order for the Build Costing direct-line sections —
#: alphabetical by Odoo's own raw type key (animal, consu, courier, product,
#: service, study), carried over to this port's renamed equivalents.
_COST_KIND_ORDER: tuple[CostKind, ...] = (
    CostKind.animal,
    CostKind.consumable,
    CostKind.courier,
    CostKind.product,
    CostKind.service,
    CostKind.study,
)
_COST_KIND_LABELS: dict[CostKind, str] = {
    CostKind.product: "Product",
    CostKind.consumable: "Consumable",
    CostKind.service: "Service",
    CostKind.animal: "Animal",
    CostKind.study: "Study-specific",
    CostKind.courier: "Courier",
}


# ── Company scoping ──────────────────────────────────────────────────────────


def scoped(db: Session, model: type[T], company_id: UUID) -> Query[T]:
    return db.query(model).filter(model.company_id == company_id)


def get_or_404(
    db: Session,
    model: type[T],
    record_id: UUID,
    company_id: UUID,
    *,
    label: str | None = None,
) -> T:
    record = scoped(db, model, company_id).filter(model.id == record_id).first()
    if record is None:
        name = label or model.__name__
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": f"{name} not found"},
        )
    return record


# ── Catalogue: one generic CRUD for the plain name-based lists ─────────────


def list_lookup(db: Session, model: type[T], *, company_id: UUID) -> list[T]:
    return scoped(db, model, company_id).order_by(model.name).all()


def create_lookup(db: Session, model: type[T], data, *, company_id: UUID) -> T:
    record = model(company_id=company_id, **data.model_dump())
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_lookup(
    db: Session, model: type[T], record_id: UUID, data, *, company_id: UUID
) -> T:
    record = get_or_404(db, model, record_id, company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def _guard_lookup_in_use(model: type[T], record_id: UUID, db: Session) -> None:
    # `DirectCost` is the one lookup in this family where the line table's FK
    # (`cost_direct_lines.direct_cost_id`) is ON DELETE CASCADE rather than
    # RESTRICT like its siblings (`CostType`, `TaskPhase`, `PkModel`, ...) — so
    # deleting one here would silently delete that line out of every estimate
    # that uses it, locked/quoted ones included, with no error at all.
    if model is DirectCost:
        assert_not_referenced(
            db,
            "direct_costs",
            record_id,
            label="This direct cost",
            include_cascade=("cost_direct_lines",),
        )


def delete_lookup(
    db: Session, model: type[T], record_id: UUID, *, company_id: UUID
) -> None:
    record = get_or_404(db, model, record_id, company_id)
    _guard_lookup_in_use(model, record.id, db)
    db.delete(record)
    safe_commit(db)


def bulk_delete_lookup(
    db: Session, model: type[T], ids: list[UUID], *, company_id: UUID
) -> int:
    records = scoped(db, model, company_id).filter(model.id.in_(ids)).all()
    missing = set(ids) - {r.id for r in records}
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "not_found",
                "message": f"{len(missing)} of the selected rows no longer exist",
            },
        )
    for record in records:
        _guard_lookup_in_use(model, record.id, db)
    for record in records:
        db.delete(record)
    safe_commit(db)
    return len(records)


#: `PkModel`/`PkSample`/`PkProduction`/`PkExpense` are all plain enough
#: (`list_lookup`/`create_lookup`/etc. above) to share this registry with
#: `CostType` and `TaskPhase` — only `CostTask` and `DirectCost` need their
#: own validation and get dedicated functions below.
SIMPLE_LOOKUPS: dict[str, type[BaseModel]] = {
    "cost_types": CostType,
    "task_phases": TaskPhase,
    "pk_models": PkModel,
    "pk_samples": PkSample,
    "pk_productions": PkProduction,
    "pk_expenses": PkExpense,
}


# ── Cost Task (needs its phase to exist) ─────────────────────────────────────


def create_cost_task(db: Session, data, *, company_id: UUID) -> CostTask:
    get_or_404(db, TaskPhase, data.phase_id, company_id, label="Phase")
    task = CostTask(company_id=company_id, **data.model_dump())
    db.add(task)
    safe_commit(db)
    db.refresh(task)
    return task


def update_cost_task(db: Session, task_id: UUID, data, *, company_id: UUID) -> CostTask:
    task = get_or_404(db, CostTask, task_id, company_id)
    payload = data.model_dump(exclude_unset=True)
    if "phase_id" in payload:
        get_or_404(db, TaskPhase, payload["phase_id"], company_id, label="Phase")
    for field, value in payload.items():
        setattr(task, field, value)
    safe_commit(db)
    db.refresh(task)
    return task


# ── Direct Cost (defaults from the product, snapshot category) ─────────────


def _product_variant_and_template(
    db: Session, variant_id: UUID, company_id: UUID, *, label: str
) -> tuple[ProductVariant, ProductTemplate]:
    variant = (
        db.query(ProductVariant)
        .join(ProductTemplate, ProductVariant.product_tmpl_id == ProductTemplate.id)
        .filter(
            ProductVariant.id == variant_id, ProductTemplate.company_id == company_id
        )
        .first()
    )
    if variant is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": f"{label} not found"},
        )
    return variant, variant.template


def list_direct_costs(db: Session, *, company_id: UUID) -> list[DirectCost]:
    """Not `list_lookup` — that orders by `model.name`, which `DirectCost`
    doesn't have (its closest analog is `description`, not a real name)."""
    return scoped(db, DirectCost, company_id).order_by(DirectCost.description).all()


def create_direct_cost(db: Session, data, *, company_id: UUID) -> DirectCost:
    variant, template = _product_variant_and_template(
        db, data.product_id, company_id, label="Product"
    )
    if not template.purchase_ok:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "direct_cost.not_purchasable",
                "message": "Only purchasable products can be added as a direct cost.",
            },
        )
    existing = (
        scoped(db, DirectCost, company_id)
        .filter(DirectCost.product_id == variant.id)
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "direct_cost.duplicate_product",
                "message": "This product is already a direct-cost catalogue item.",
            },
        )

    record = DirectCost(
        company_id=company_id,
        product_id=variant.id,
        category_id=data.category_id
        if data.category_id is not None
        else template.categ_id,
        cost_kind=data.cost_kind,
        cost=data.cost if data.cost is not None else variant.standard_price,
        description=data.description
        if data.description is not None
        else template.description_purchase,
        is_default=data.is_default,
    )
    db.add(record)
    safe_commit(db)
    db.refresh(record)
    return record


def update_direct_cost(
    db: Session, record_id: UUID, data, *, company_id: UUID
) -> DirectCost:
    record = get_or_404(db, DirectCost, record_id, company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(record, field, value)
    safe_commit(db)
    db.refresh(record)
    return record


def direct_cost_response_extra(db: Session, record: DirectCost) -> str | None:
    if record.product_id is None:
        return None
    variant = (
        db.query(ProductVariant).filter(ProductVariant.id == record.product_id).first()
    )
    return variant.template.name if variant else None


# ── Settings ─────────────────────────────────────────────────────────────────


def get_or_create_settings(db: Session, company_id: UUID) -> CostingSettings:
    row = scoped(db, CostingSettings, company_id).first()
    if row is None:
        row = CostingSettings(company_id=company_id)
        db.add(row)
        db.flush()
    return row


def update_settings(db: Session, data, *, company_id: UUID) -> CostingSettings:
    row = get_or_create_settings(db, company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    return row


# ── Estimate creation ────────────────────────────────────────────────────────


def _draw_estimate_number(db: Session, *, company_id: UUID) -> str:
    draw = sequences_services.next_by_code(db, company_id, SEQUENCE_CODE)
    if draw is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No sequence configured for cost estimates. "
                "Please configure EST numbering in settings."
            ),
        )
    return draw.formatted


def _create_service_product(
    db: Session, *, company_id: UUID, estimate_name: str, quotation_name: str
) -> UUID:
    """The per-estimate product the quotation line will reference (§Create).

    `insert_product_template` (not the committing `create_product_template`)
    so this lands in the same transaction as the estimate itself — a rollback
    on either side leaves neither behind.
    """
    template = products_services.insert_product_template(
        db,
        company_id,
        ProductTemplateCreate(
            name=quotation_name,
            type="service",
            sale_ok=False,
            purchase_ok=False,
            description_sale=f"Service product for Cost Estimate {estimate_name}.",
        ),
    )
    db.flush()
    variant = next((v for v in template.variants if v.active), None)
    if variant is None:
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create the estimate's service product.",
        )
    return variant.id


def create_cost_estimate(
    db: Session, data, *, company_id: UUID, user_id: UUID | None
) -> CostEstimate:
    cost_type = get_or_404(
        db, CostType, data.cost_type_id, company_id, label="Study Type"
    )
    _variant, template = _product_variant_and_template(
        db, data.quotation_product_id, company_id, label="Quotation Product"
    )
    if not template.use_in_quotation:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "estimate.product_not_quotable",
                "message": "That product is not flagged for quotation use.",
            },
        )
    if data.partner_id is not None:
        get_or_404(db, Partner, data.partner_id, company_id, label="Partner")

    name = _draw_estimate_number(db, company_id=company_id)
    settings = get_or_create_settings(db, company_id)

    from api.v1.company.models import Company

    company = db.query(Company).filter(Company.id == company_id).first()
    currency = (company.default_currency if company else None) or "USD"

    rel_product_id = _create_service_product(
        db, company_id=company_id, estimate_name=name, quotation_name=template.name
    )

    estimate = CostEstimate(
        company_id=company_id,
        name=name,
        unrevisioned_name=name,
        description=data.description,
        partner_id=data.partner_id,
        cost_type_id=cost_type.id,
        quotation_product_id=data.quotation_product_id,
        rel_product_id=rel_product_id,
        user_id=user_id,
        man_hour_rate=settings.cost_per_man_hour,
        margin_percentage=settings.margin_percentage,
        currency=currency,
    )
    db.add(estimate)
    safe_commit(db)
    db.refresh(estimate)
    return estimate


# ── Reading an estimate ──────────────────────────────────────────────────────


def _with_lines(db: Session, company_id: UUID):
    return scoped(db, CostEstimate, company_id).options(
        selectinload(CostEstimate.cost_type),
        selectinload(CostEstimate.task_lines),
        selectinload(CostEstimate.direct_lines).selectinload(
            CostDirectLine.direct_cost
        ),
        selectinload(CostEstimate.pk_model_lines),
        selectinload(CostEstimate.pk_expense_lines),
        selectinload(CostEstimate.pk_sample_lines),
        selectinload(CostEstimate.pk_production_lines),
    )


def get_cost_estimate(
    db: Session, estimate_id: UUID, *, company_id: UUID
) -> CostEstimate:
    estimate = (
        _with_lines(db, company_id).filter(CostEstimate.id == estimate_id).first()
    )
    if estimate is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={"code": "not_found", "message": "Cost estimate not found"},
        )
    return estimate


def list_cost_estimates(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    state: CostEstimateState | None = None,
    cost_type_id: UUID | None = None,
):
    # Eager-loaded like a detail read: the list shows each row's net total,
    # which needs every line table to compute (§Calculations).
    query = _with_lines(db, company_id)
    if state is not None:
        query = query.filter(CostEstimate.state == state)
    else:
        # Default view: a cancelled row is a historical revision copy, only
        # ever reached through its parent's own Revisions tab (§Revisions).
        query = query.filter(
            CostEstimate.state.in_([CostEstimateState.draft, CostEstimateState.locked])
        )
    if cost_type_id is not None:
        query = query.filter(CostEstimate.cost_type_id == cost_type_id)
    if search:
        needle = f"%{search.strip()}%"
        query = query.outerjoin(Partner, CostEstimate.partner_id == Partner.id).filter(
            CostEstimate.name.ilike(needle)
            | CostEstimate.description.ilike(needle)
            | Partner.name.ilike(needle)
        )
    return query.order_by(CostEstimate.created_at.desc())


# ── Computations (§Calculations) ────────────────────────────────────────────


def _is_section(line) -> bool:
    return line.display_type is not None


def task_line_total_hours(line: CostTaskLine) -> Decimal:
    if _is_section(line) or not line.repeat or not line.hour_per_repeat:
        return Decimal("0")
    return Decimal(line.repeat) * line.hour_per_repeat


def task_line_total_cost(line: CostTaskLine, man_hour_rate: Decimal) -> Decimal:
    hours = task_line_total_hours(line)
    if hours == 0 or not line.num_of_workers:
        return Decimal("0")
    return man_hour_rate * hours * line.num_of_workers


def direct_line_cost(line: CostDirectLine) -> Decimal:
    if _is_section(line) or line.direct_cost is None:
        return Decimal("0")
    return line.direct_cost.cost


def direct_line_total(line: CostDirectLine) -> Decimal:
    if _is_section(line) or not line.units:
        return Decimal("0")
    return direct_line_cost(line) * line.units


def pk_model_sub_total(line: CostPkModelLine) -> Decimal:
    if not line.cost_per_animal:
        return Decimal("0")
    animals = (line.num_animals or 0) + (line.num_spares or 0)
    return line.cost_per_animal * animals


def pk_expense_sub_total(line: CostPkExpenseLine) -> Decimal:
    if not line.unit_cost or not line.units:
        return Decimal("0")
    return line.unit_cost * line.units


def pk_sample_subtotal_sample(line: CostPkSampleLine) -> Decimal:
    if not line.num_samples or not line.time_per_sample:
        return Decimal("0")
    return Decimal(line.num_samples) * line.time_per_sample


def pk_sample_sub_total(line: CostPkSampleLine, man_hour_rate: Decimal) -> Decimal:
    return pk_sample_subtotal_sample(line) * man_hour_rate


def pk_production_sub_total(line: CostPkProductionLine) -> Decimal:
    if not line.est_hours or not line.labor_rate:
        return Decimal("0")
    return line.est_hours * line.labor_rate


def compute_totals(estimate: CostEstimate, *, is_pk: bool) -> AnalyticTotals:
    total_directs = sum(
        (direct_line_total(line) for line in estimate.direct_lines), Decimal("0")
    )
    total_labour = sum(
        (
            task_line_total_cost(line, estimate.man_hour_rate)
            for line in estimate.task_lines
        ),
        Decimal("0"),
    )
    sub_total = total_labour + total_directs
    margin_value = sub_total * estimate.margin_percentage / 100
    adjustment = sub_total * estimate.adj_percentage / 100
    net_total = sub_total + margin_value + adjustment

    study_subtotal = None
    study_total_cost = None
    if is_pk:
        study_subtotal = (
            sum(
                (pk_model_sub_total(line) for line in estimate.pk_model_lines),
                Decimal("0"),
            )
            + sum(
                (pk_expense_sub_total(line) for line in estimate.pk_expense_lines),
                Decimal("0"),
            )
            + sum(
                (
                    pk_sample_sub_total(line, estimate.man_hour_rate)
                    for line in estimate.pk_sample_lines
                ),
                Decimal("0"),
            )
            + sum(
                (
                    pk_production_sub_total(line)
                    for line in estimate.pk_production_lines
                ),
                Decimal("0"),
            )
        )
        pk_amount = estimate.pk or Decimal("0")
        if not estimate.profit_margin:
            study_total_cost = study_subtotal + pk_amount
        else:
            study_total_cost = estimate.profit_margin * study_subtotal + pk_amount

    return AnalyticTotals(
        total_directs=total_directs,
        total_labour=total_labour,
        sub_total=sub_total,
        margin_value=margin_value,
        adjustment=adjustment,
        net_total=net_total,
        study_subtotal=study_subtotal,
        study_total_cost=study_total_cost,
    )


def quotation_price(totals: AnalyticTotals, *, is_pk: bool) -> Decimal:
    """The figure the quotation line is priced at — `net_total` for a
    standard estimate, `study_total_cost` for PK (§Quirks: the form header
    always shows `net_total`, but PK quotes on the PK total)."""
    if is_pk and totals.study_total_cost is not None:
        return totals.study_total_cost
    return totals.net_total


# ── Response assembly ────────────────────────────────────────────────────────


def estimate_response_data(db: Session, estimate: CostEstimate) -> dict:
    """Everything `CostEstimateResponse` needs beyond a plain attribute copy:
    the derived totals and each line's own derived figures. A dict, not the
    schema itself, so controllers can decide whether to mask `man_hour_rate`
    (§Permissions) before constructing the response."""
    cost_type = estimate.cost_type or get_or_404(
        db, CostType, estimate.cost_type_id, estimate.company_id
    )
    totals = compute_totals(estimate, is_pk=cost_type.is_pk)

    task_lines = [
        {
            "id": line.id,
            "sequence": line.sequence,
            "display_type": line.display_type,
            "name": line.name,
            "phase_id": line.phase_id,
            "task_id": line.task_id,
            "repeat": line.repeat,
            "hour_per_repeat": line.hour_per_repeat,
            "num_of_workers": line.num_of_workers,
            "total_hours": task_line_total_hours(line),
            "current_cost_per_man_hour": estimate.man_hour_rate,
            "total_cost": task_line_total_cost(line, estimate.man_hour_rate),
        }
        for line in estimate.task_lines
    ]
    direct_lines = [
        {
            "id": line.id,
            "sequence": line.sequence,
            "display_type": line.display_type,
            "name": line.name,
            "direct_cost_id": line.direct_cost_id,
            "units": line.units,
            "category_id": line.direct_cost.category_id if line.direct_cost else None,
            "description": line.direct_cost.description if line.direct_cost else None,
            "cost": direct_line_cost(line),
            "total": direct_line_total(line),
        }
        for line in estimate.direct_lines
    ]
    pk_model_lines = [
        {
            "id": line.id,
            "model_id": line.model_id,
            "cost_per_animal": line.cost_per_animal,
            "num_animals": line.num_animals,
            "num_spares": line.num_spares,
            "sub_total": pk_model_sub_total(line),
        }
        for line in estimate.pk_model_lines
    ]
    pk_expense_lines = [
        {
            "id": line.id,
            "expense_id": line.expense_id,
            "unit_cost": line.unit_cost,
            "units": line.units,
            "sub_total": pk_expense_sub_total(line),
        }
        for line in estimate.pk_expense_lines
    ]
    pk_sample_lines = [
        {
            "id": line.id,
            "sample_id": line.sample_id,
            "num_samples": line.num_samples,
            "time_per_sample": line.time_per_sample,
            "subtotal_sample": pk_sample_subtotal_sample(line),
            "sub_total": pk_sample_sub_total(line, estimate.man_hour_rate),
        }
        for line in estimate.pk_sample_lines
    ]
    pk_production_lines = [
        {
            "id": line.id,
            "production_id": line.production_id,
            "est_hours": line.est_hours,
            "labor_rate": line.labor_rate,
            "sub_total": pk_production_sub_total(line),
        }
        for line in estimate.pk_production_lines
    ]

    return {
        "id": estimate.id,
        "name": estimate.name,
        "unrevisioned_name": estimate.unrevisioned_name,
        "description": estimate.description,
        "comments": estimate.comments,
        "partner_id": estimate.partner_id,
        "cost_type_id": estimate.cost_type_id,
        "quotation_product_id": estimate.quotation_product_id,
        "rel_product_id": estimate.rel_product_id,
        "rel_sale_order_id": estimate.rel_sale_order_id,
        "state": estimate.state,
        "is_generated": estimate.is_generated,
        "is_quoted": estimate.is_quoted,
        "revised": estimate.revised,
        "is_revised": estimate.is_revised,
        "revision_number": estimate.revision_number,
        "revised_date": estimate.revised_date,
        "parent_id": estimate.parent_id,
        "active": estimate.active,
        "user_id": estimate.user_id,
        "man_hour_rate": estimate.man_hour_rate,
        "margin_percentage": estimate.margin_percentage,
        "adj_percentage": estimate.adj_percentage,
        "profit_margin": estimate.profit_margin,
        "pk": estimate.pk,
        "currency": estimate.currency,
        "version": estimate.version,
        "created_at": estimate.created_at,
        "totals": totals,
        "task_lines": task_lines,
        "direct_lines": direct_lines,
        "pk_model_lines": pk_model_lines,
        "pk_expense_lines": pk_expense_lines,
        "pk_sample_lines": pk_sample_lines,
        "pk_production_lines": pk_production_lines,
    }


# ── Updating the header ──────────────────────────────────────────────────────

#: Fields only editable while the estimate is still `draft` (§State machine).
_DRAFT_ONLY_FIELDS = (
    "description",
    "comments",
    "partner_id",
    "cost_type_id",
    "quotation_product_id",
)


def update_cost_estimate(
    db: Session,
    estimate_id: UUID,
    data,
    *,
    company_id: UUID,
    can_configure: bool,
    can_adjust: bool,
) -> CostEstimate:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    payload = data.model_dump(exclude_unset=True)

    expected_version = payload.pop("expected_version", None)
    if expected_version is not None and estimate.version != expected_version:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail={
                "code": "estimate.version_conflict",
                "message": (
                    "This estimate was changed by someone else while you were "
                    "editing. Reload and reapply your changes."
                ),
                "your_version": expected_version,
                "current_version": estimate.version,
            },
        )

    locked_fields = [f for f in _DRAFT_ONLY_FIELDS if f in payload]
    if locked_fields and estimate.state != CostEstimateState.draft:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "estimate.locked",
                "message": f"Not editable once {estimate.state.value}: "
                + ", ".join(locked_fields),
            },
        )

    if "man_hour_rate" in payload and not can_configure:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="You'll need 'configure' access rights to change the man-hour rate.",
        )
    if "adj_percentage" in payload and not can_adjust:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="You'll need 'adjust' access rights to change the adjustment percentage.",
        )

    if "cost_type_id" in payload:
        get_or_404(
            db, CostType, payload["cost_type_id"], company_id, label="Study Type"
        )
    if "quotation_product_id" in payload:
        _variant, template = _product_variant_and_template(
            db, payload["quotation_product_id"], company_id, label="Quotation Product"
        )
        if not template.use_in_quotation:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That product is not flagged for quotation use.",
            )
    if "partner_id" in payload and payload["partner_id"] is not None:
        get_or_404(db, Partner, payload["partner_id"], company_id, label="Partner")

    changes: dict[str, tuple[object, object]] = {}
    for field, new in payload.items():
        old = getattr(estimate, field)
        if old != new:
            changes[field] = (old, new)
            setattr(estimate, field, new)

    if changes:
        estimate.version += 1

    safe_commit(db)
    db.refresh(estimate)
    return estimate


# ── Lines ─────────────────────────────────────────────────────────────────


def _assert_draft(estimate: CostEstimate) -> None:
    if estimate.state != CostEstimateState.draft:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "estimate.locked",
                "message": "Compilation lines are only editable while the estimate is a draft.",
            },
        )


def add_task_line(
    db: Session, estimate_id: UUID, data, *, company_id: UUID
) -> CostTaskLine:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    payload = data.model_dump()
    phase_id = payload.get("phase_id")
    task_id = payload.get("task_id")
    if task_id is not None:
        task = get_or_404(db, CostTask, task_id, company_id, label="Sub Task")
        if phase_id is not None and task.phase_id != phase_id:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That Sub Task does not belong to the selected Phase.",
            )
        payload["phase_id"] = task.phase_id
    line = CostTaskLine(company_id=company_id, cost_estimate_id=estimate.id, **payload)
    db.add(line)
    safe_commit(db)
    db.refresh(line)
    return line


def update_task_line(
    db: Session, estimate_id: UUID, line_id: UUID, data, *, company_id: UUID
) -> CostTaskLine:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    line = get_or_404(db, CostTaskLine, line_id, company_id)
    if line.cost_estimate_id != estimate.id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Line not found"
        )
    payload = data.model_dump(exclude_unset=True)
    phase_id = payload.get("phase_id", line.phase_id)
    task_id = payload.get("task_id", line.task_id)
    if task_id is not None and ("task_id" in payload or "phase_id" in payload):
        task = get_or_404(db, CostTask, task_id, company_id, label="Sub Task")
        if phase_id is not None and task.phase_id != phase_id:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="That Sub Task does not belong to the selected Phase.",
            )
        payload.setdefault("phase_id", task.phase_id)
    for field, value in payload.items():
        setattr(line, field, value)
    safe_commit(db)
    db.refresh(line)
    return line


def delete_task_line(
    db: Session, estimate_id: UUID, line_id: UUID, *, company_id: UUID
) -> None:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    line = get_or_404(db, CostTaskLine, line_id, company_id)
    if line.cost_estimate_id != estimate.id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Line not found"
        )
    db.delete(line)
    safe_commit(db)


def add_direct_line(
    db: Session, estimate_id: UUID, data, *, company_id: UUID
) -> CostDirectLine:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    payload = data.model_dump()
    direct_cost_id = payload.get("direct_cost_id")
    if direct_cost_id is not None:
        get_or_404(db, DirectCost, direct_cost_id, company_id, label="Direct cost item")
        dup = (
            db.query(CostDirectLine)
            .filter(
                CostDirectLine.cost_estimate_id == estimate.id,
                CostDirectLine.direct_cost_id == direct_cost_id,
            )
            .first()
        )
        if dup is not None:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail={
                    "code": "direct_line.duplicate",
                    "message": "This item has already been added to the estimate.",
                },
            )
    line = CostDirectLine(
        company_id=company_id, cost_estimate_id=estimate.id, **payload
    )
    db.add(line)
    safe_commit(db)
    db.refresh(line)
    return line


def update_direct_line(
    db: Session, estimate_id: UUID, line_id: UUID, data, *, company_id: UUID
) -> CostDirectLine:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    line = get_or_404(db, CostDirectLine, line_id, company_id)
    if line.cost_estimate_id != estimate.id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Line not found"
        )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(line, field, value)
    safe_commit(db)
    db.refresh(line)
    return line


def delete_direct_line(
    db: Session, estimate_id: UUID, line_id: UUID, *, company_id: UUID
) -> None:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    line = get_or_404(db, CostDirectLine, line_id, company_id)
    if line.cost_estimate_id != estimate.id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Line not found"
        )
    db.delete(line)
    safe_commit(db)


def _pk_line_crud(
    model: type[T], catalogue_model: type[BaseModel], catalogue_label: str
):
    """One closure, bound three times below (model/expense/sample/production
    all share this exact shape: a catalogue FK, draft-only, no sections)."""

    def add(db: Session, estimate_id: UUID, data, *, company_id: UUID) -> T:
        estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
        _assert_draft(estimate)
        payload = data.model_dump()
        fk_field = next(k for k in payload if k.endswith("_id"))
        get_or_404(
            db, catalogue_model, payload[fk_field], company_id, label=catalogue_label
        )
        line = model(company_id=company_id, cost_estimate_id=estimate.id, **payload)
        db.add(line)
        safe_commit(db)
        db.refresh(line)
        return line

    def update(
        db: Session, estimate_id: UUID, line_id: UUID, data, *, company_id: UUID
    ) -> T:
        estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
        _assert_draft(estimate)
        line = get_or_404(db, model, line_id, company_id)
        if line.cost_estimate_id != estimate.id:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND, detail="Line not found"
            )
        payload = data.model_dump(exclude_unset=True)
        fk_field = next((k for k in payload if k.endswith("_id")), None)
        if fk_field:
            get_or_404(
                db,
                catalogue_model,
                payload[fk_field],
                company_id,
                label=catalogue_label,
            )
        for field, value in payload.items():
            setattr(line, field, value)
        safe_commit(db)
        db.refresh(line)
        return line

    def delete(
        db: Session, estimate_id: UUID, line_id: UUID, *, company_id: UUID
    ) -> None:
        estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
        _assert_draft(estimate)
        line = get_or_404(db, model, line_id, company_id)
        if line.cost_estimate_id != estimate.id:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND, detail="Line not found"
            )
        db.delete(line)
        safe_commit(db)

    return add, update, delete


add_pk_model_line, update_pk_model_line, delete_pk_model_line = _pk_line_crud(
    CostPkModelLine, PkModel, "Model"
)
add_pk_expense_line, update_pk_expense_line, delete_pk_expense_line = _pk_line_crud(
    CostPkExpenseLine, PkExpense, "Expense"
)
add_pk_sample_line, update_pk_sample_line, delete_pk_sample_line = _pk_line_crud(
    CostPkSampleLine, PkSample, "Sample"
)
add_pk_production_line, update_pk_production_line, delete_pk_production_line = (
    _pk_line_crud(CostPkProductionLine, PkProduction, "Production")
)


# ── Build Costing (§Build Costing) ──────────────────────────────────────────


def build_costing(db: Session, estimate_id: UUID, *, company_id: UUID) -> CostEstimate:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _assert_draft(estimate)
    if estimate.is_generated:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Costing has already been built for this estimate.",
        )
    cost_type = get_or_404(db, CostType, estimate.cost_type_id, company_id)

    if not cost_type.is_pk:
        sequence = 10
        for kind in _COST_KIND_ORDER:
            items = (
                scoped(db, DirectCost, company_id)
                .filter(DirectCost.cost_kind == kind, DirectCost.is_default.is_(True))
                .order_by(DirectCost.description)
                .all()
            )
            if not items:
                continue
            db.add(
                CostDirectLine(
                    company_id=company_id,
                    cost_estimate_id=estimate.id,
                    sequence=sequence,
                    display_type=LineDisplayType.section,
                    name=_COST_KIND_LABELS[kind],
                )
            )
            sequence += 1
            for item in items:
                db.add(
                    CostDirectLine(
                        company_id=company_id,
                        cost_estimate_id=estimate.id,
                        sequence=sequence,
                        direct_cost_id=item.id,
                    )
                )
                sequence += 1

        sequence = 10
        for phase in scoped(db, TaskPhase, company_id).order_by(TaskPhase.name).all():
            tasks = (
                scoped(db, CostTask, company_id)
                .filter(CostTask.phase_id == phase.id, CostTask.is_default.is_(True))
                .order_by(CostTask.name)
                .all()
            )
            if not tasks:
                continue
            db.add(
                CostTaskLine(
                    company_id=company_id,
                    cost_estimate_id=estimate.id,
                    sequence=sequence,
                    display_type=LineDisplayType.section,
                    name=phase.name,
                )
            )
            sequence += 1
            for task in tasks:
                db.add(
                    CostTaskLine(
                        company_id=company_id,
                        cost_estimate_id=estimate.id,
                        sequence=sequence,
                        phase_id=phase.id,
                        task_id=task.id,
                    )
                )
                sequence += 1

    estimate.is_generated = True
    safe_commit(db)
    db.refresh(estimate)
    return get_cost_estimate(db, estimate_id, company_id=company_id)


# ── Breakdown popup (§Breakdown popup data) ─────────────────────────────────


def get_breakdown(db: Session, estimate_id: UUID, *, company_id: UUID) -> dict:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    cost_type = get_or_404(db, CostType, estimate.cost_type_id, company_id)
    if cost_type.is_pk or not estimate.is_generated:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The cost breakdown is only available for a built, non-PK estimate.",
        )
    totals = compute_totals(estimate, is_pk=False)

    by_kind: dict[CostKind, Decimal] = {}
    for line in estimate.direct_lines:
        if line.direct_cost is None:
            continue
        by_kind[line.direct_cost.cost_kind] = by_kind.get(
            line.direct_cost.cost_kind, Decimal("0")
        ) + direct_line_total(line)
    directs = [{"cost_kind": kind, "cost": cost} for kind, cost in by_kind.items()]

    by_phase: dict[UUID, Decimal] = {}
    phase_names: dict[UUID, str] = {}
    for line in estimate.task_lines:
        if line.phase_id is None:
            continue
        by_phase[line.phase_id] = by_phase.get(
            line.phase_id, Decimal("0")
        ) + task_line_total_cost(line, estimate.man_hour_rate)
        if line.phase_id not in phase_names:
            phase = line.phase or get_or_404(db, TaskPhase, line.phase_id, company_id)
            phase_names[line.phase_id] = phase.name
    labour = [
        {"phase_id": pid, "phase_name": phase_names[pid], "cost": cost}
        for pid, cost in by_phase.items()
    ]

    return {
        "currency": estimate.currency,
        "analytic_data": totals,
        "directs": directs,
        "labour": labour,
    }


# ── Quotation (§Quotation) ──────────────────────────────────────────────────


def create_quotation(
    db: Session, estimate_id: UUID, *, company_id: UUID, actor_id: UUID | None
) -> CostEstimate:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    if estimate.is_quoted:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This estimate has already been quoted.",
        )
    if not estimate.is_generated:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Build Costing before creating a quotation.",
        )
    if estimate.partner_id is None:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Select a Partner for the form!",
        )
    cost_type = get_or_404(db, CostType, estimate.cost_type_id, company_id)
    if not cost_type.is_pk and (not estimate.direct_lines or not estimate.task_lines):
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Form not complete",
        )

    totals = compute_totals(estimate, is_pk=cost_type.is_pk)
    price = quotation_price(totals, is_pk=cost_type.is_pk)
    if price <= 0:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The estimate's total is zero — add quantities to its lines "
                "before creating a quotation."
            ),
        )
    description = estimate.description or None

    order = sales_services.create_sale_order(
        db,
        company_id,
        SaleOrderCreate(
            partner_id=estimate.partner_id,
            date_order=datetime.now(UTC).date(),
            currency=estimate.currency,
            lines=[
                SaleOrderLineCreate(
                    product_id=estimate.rel_product_id,
                    description=description or "",
                    qty=Decimal("1"),
                    price_unit=price,
                )
            ],
        ),
        created_by=actor_id,
    )

    estimate.rel_sale_order_id = order.id
    estimate.is_quoted = True
    estimate.state = CostEstimateState.locked
    estimate.version += 1
    safe_commit(db)
    db.refresh(estimate)
    return estimate


def _latest_quotation_line(order_lines: list) -> object | None:
    if not order_lines:
        return None
    return max(order_lines, key=lambda line: line.sequence)


def update_quotation(
    db: Session, estimate_id: UUID, *, company_id: UUID
) -> CostEstimate:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    if not estimate.revised:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="This estimate has no pending revision to push to its quotation.",
        )
    if estimate.rel_sale_order_id is None:
        estimate.is_quoted = False
        estimate.revised = False
        estimate.state = CostEstimateState.locked
        safe_commit(db)
        db.refresh(estimate)
        return estimate

    cost_type = get_or_404(db, CostType, estimate.cost_type_id, company_id)
    totals = compute_totals(estimate, is_pk=cost_type.is_pk)
    price = quotation_price(totals, is_pk=cost_type.is_pk)
    if price <= 0:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "The estimate's total is zero — add quantities to its lines "
                "before updating the quotation."
            ),
        )

    order = sales_services.get_sale_order(db, company_id, estimate.rel_sale_order_id)
    line = _latest_quotation_line(order.lines)
    if line is None:
        estimate.is_quoted = False
    else:
        sales_services.update_sale_order_line(
            db,
            company_id,
            estimate.rel_sale_order_id,
            line.id,
            SaleOrderLineUpdate(
                description=estimate.description or "",
                price_unit=price,
            ),
        )

    estimate.revised = False
    estimate.state = CostEstimateState.locked
    estimate.version += 1
    safe_commit(db)
    db.refresh(estimate)
    return estimate


# ── Revision (§Revisions) ────────────────────────────────────────────────────


def revise_cost_estimate(
    db: Session, estimate_id: UUID, *, company_id: UUID
) -> CostEstimate:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    if estimate.state != CostEstimateState.locked:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only a locked estimate can be revised.",
        )
    if estimate.is_revised:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A historical revision copy cannot itself be revised.",
        )

    previous_name = estimate.name
    previous_revision_number = estimate.revision_number

    # Rename the live row to its new `-NN` suffix and flush that rename
    # before inserting the historical copy under the *old* name — both rows
    # would otherwise momentarily hold the same `(company_id, name)`, which
    # `uq_cost_estimate_name` refuses even within one transaction.
    new_revision_number = previous_revision_number + 1
    estimate.name = f"{estimate.unrevisioned_name}-{new_revision_number:02d}"
    estimate.revision_number = new_revision_number
    estimate.state = CostEstimateState.draft
    estimate.revised = True
    estimate.version += 1
    db.flush()

    copy = CostEstimate(
        company_id=company_id,
        name=previous_name,
        unrevisioned_name=estimate.unrevisioned_name,
        description=estimate.description,
        comments=estimate.comments,
        partner_id=estimate.partner_id,
        cost_type_id=estimate.cost_type_id,
        quotation_product_id=estimate.quotation_product_id,
        rel_product_id=None,
        rel_sale_order_id=estimate.rel_sale_order_id,
        state=CostEstimateState.cancel,
        is_generated=estimate.is_generated,
        is_quoted=estimate.is_quoted,
        revised=False,
        is_revised=True,
        revision_number=previous_revision_number,
        revised_date=datetime.now(UTC),
        parent_id=estimate.id,
        active=True,
        user_id=estimate.user_id,
        man_hour_rate=estimate.man_hour_rate,
        margin_percentage=estimate.margin_percentage,
        adj_percentage=estimate.adj_percentage,
        profit_margin=estimate.profit_margin,
        pk=estimate.pk,
        currency=estimate.currency,
    )
    db.add(copy)
    db.flush()

    # Every line table is copied onto the historical row — including the PK
    # ones, which the Odoo source leaves out of its own revision copy
    # (§Quirks #4: "PK lines not copied on revision" — fixed here, not
    # carried over).
    for line in estimate.task_lines:
        db.add(
            CostTaskLine(
                company_id=company_id,
                cost_estimate_id=copy.id,
                sequence=line.sequence,
                display_type=line.display_type,
                name=line.name,
                phase_id=line.phase_id,
                task_id=line.task_id,
                repeat=line.repeat,
                hour_per_repeat=line.hour_per_repeat,
                num_of_workers=line.num_of_workers,
            )
        )
    for line in estimate.direct_lines:
        db.add(
            CostDirectLine(
                company_id=company_id,
                cost_estimate_id=copy.id,
                sequence=line.sequence,
                display_type=line.display_type,
                name=line.name,
                direct_cost_id=line.direct_cost_id,
                units=line.units,
            )
        )
    for line in estimate.pk_model_lines:
        db.add(
            CostPkModelLine(
                company_id=company_id,
                cost_estimate_id=copy.id,
                model_id=line.model_id,
                cost_per_animal=line.cost_per_animal,
                num_animals=line.num_animals,
                num_spares=line.num_spares,
            )
        )
    for line in estimate.pk_expense_lines:
        db.add(
            CostPkExpenseLine(
                company_id=company_id,
                cost_estimate_id=copy.id,
                expense_id=line.expense_id,
                unit_cost=line.unit_cost,
                units=line.units,
            )
        )
    for line in estimate.pk_sample_lines:
        db.add(
            CostPkSampleLine(
                company_id=company_id,
                cost_estimate_id=copy.id,
                sample_id=line.sample_id,
                num_samples=line.num_samples,
                time_per_sample=line.time_per_sample,
            )
        )
    for line in estimate.pk_production_lines:
        db.add(
            CostPkProductionLine(
                company_id=company_id,
                cost_estimate_id=copy.id,
                production_id=line.production_id,
                est_hours=line.est_hours,
                labor_rate=line.labor_rate,
            )
        )

    safe_commit(db)
    db.refresh(estimate)
    return estimate


def list_revisions(db: Session, estimate_id: UUID, *, company_id: UUID):
    get_cost_estimate(db, estimate_id, company_id=company_id)  # 404s if missing
    return (
        scoped(db, CostEstimate, company_id)
        .filter(CostEstimate.parent_id == estimate_id)
        .order_by(CostEstimate.revision_number.desc())
        .all()
    )


# ── Delete ────────────────────────────────────────────────────────────────


def _delete_estimate_and_product(db: Session, estimate: CostEstimate) -> None:
    # A quoted estimate's product has (or had) a live quotation line pointing
    # at it — sale_order_lines.product_id/account_move_lines.product_id/
    # purchase_order_lines.product_id are all ON DELETE SET NULL against
    # product_variants, so deleting through would silently blank the product
    # on a real sale/invoice/purchase line with no error. Refuse outright.
    if estimate.is_quoted or estimate.rel_sale_order_id is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="This estimate has been quoted and can't be deleted. Archive it instead.",
        )
    rel_product_id = estimate.rel_product_id
    variant = (
        db.query(ProductVariant).filter(ProductVariant.id == rel_product_id).first()
        if rel_product_id is not None
        else None
    )
    # The estimate itself holds a RESTRICT FK to this same product
    # (`quotation_product_id`), so the estimate must go first -- checking for
    # other references before that would always find this one, since the
    # row doing the referencing is the very one being deleted right now.
    db.delete(estimate)
    db.flush()
    if variant is not None:
        # Defense in depth for whatever isn't caught by the is_quoted guard
        # above (e.g. a future caller of this product outside the quotation
        # flow): any remaining RESTRICT/SET NULL reference still blocks.
        # Deliberately NOT `include_cascade="all"` here -- a fresh,
        # never-quoted product carries its own CASCADE composition (PTAV
        # combination row, default packaging/supplierinfo/pricelist-item
        # rows), which is fine to go with it; treating those as blocking
        # broke the ordinary unquoted delete path entirely (every estimate's
        # product tripped it).
        assert_not_referenced(
            db,
            "product_variants",
            variant.id,
            label="This estimate's product",
        )
        template = (
            db.query(ProductTemplate)
            .filter(ProductTemplate.id == variant.product_tmpl_id)
            .first()
        )
        if template is not None:
            db.delete(template)


def delete_cost_estimate(db: Session, estimate_id: UUID, *, company_id: UUID) -> None:
    estimate = get_cost_estimate(db, estimate_id, company_id=company_id)
    _delete_estimate_and_product(db, estimate)
    safe_commit(db)


def bulk_delete_cost_estimates(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> int:
    estimates = _with_lines(db, company_id).filter(CostEstimate.id.in_(ids)).all()
    missing = set(ids) - {e.id for e in estimates}
    if missing:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail={
                "code": "estimate.not_found",
                "message": f"{len(missing)} of the selected estimates no longer exist",
            },
        )
    for estimate in estimates:
        _delete_estimate_and_product(db, estimate)
    safe_commit(db)
    return len(estimates)


__all__ = [
    "SIMPLE_LOOKUPS",
    "add_direct_line",
    "add_pk_expense_line",
    "add_pk_model_line",
    "add_pk_production_line",
    "add_pk_sample_line",
    "add_task_line",
    "build_costing",
    "bulk_delete_cost_estimates",
    "bulk_delete_lookup",
    "create_cost_estimate",
    "create_direct_cost",
    "create_cost_task",
    "create_lookup",
    "create_quotation",
    "delete_cost_estimate",
    "delete_direct_line",
    "delete_lookup",
    "delete_pk_expense_line",
    "delete_pk_model_line",
    "delete_pk_production_line",
    "delete_pk_sample_line",
    "delete_task_line",
    "estimate_response_data",
    "get_breakdown",
    "get_cost_estimate",
    "get_or_create_settings",
    "list_cost_estimates",
    "list_direct_costs",
    "list_lookup",
    "list_revisions",
    "revise_cost_estimate",
    "update_cost_estimate",
    "update_cost_task",
    "update_direct_cost",
    "update_direct_line",
    "update_lookup",
    "update_pk_expense_line",
    "update_pk_model_line",
    "update_pk_production_line",
    "update_pk_sample_line",
    "update_quotation",
    "update_settings",
    "update_task_line",
]
