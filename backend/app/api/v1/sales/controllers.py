import asyncio
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi_pagination import Page, paginate
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .models import SaleOrderState
from .report_contexts import sale_order_pdf_ctx
from .schemas import (
    SaleLostReasonCreate,
    SaleLostReasonResponse,
    SaleLostReasonUpdate,
    SaleOrderBulkDelete,
    SaleOrderBulkDeleteResponse,
    SaleOrderBulkMarkLost,
    SaleOrderBulkMarkLostResponse,
    SaleOrderCreate,
    SaleOrderInvoiceCreate,
    SaleOrderInvoiceScheduleLineCreate,
    SaleOrderInvoiceScheduleLineResponse,
    SaleOrderInvoiceScheduleLineUpdate,
    SaleOrderLineCreate,
    SaleOrderLineResponse,
    SaleOrderLineUpdate,
    SaleOrderMarkLost,
    SaleOrderResponse,
    SaleOrderSend,
    SaleOrderSendPreview,
    SaleOrderUpdate,
    SaleTagCreate,
    SaleTagResponse,
    SaleTagUpdate,
)
from .services import (
    add_sale_order_invoice_schedule_line,
    add_sale_order_line,
    bulk_delete_sale_orders,
    bulk_mark_lost,
    cancel_sale_order,
    confirm_sale_order,
    create_invoice_from_order,
    create_lost_reason,
    create_sale_order,
    create_tag,
    delete_lost_reason,
    delete_sale_order,
    delete_sale_order_invoice_schedule_line,
    delete_sale_order_line,
    delete_tag,
    get_sale_order,
    list_lost_reasons,
    list_sale_orders,
    list_tags,
    lock_sale_order,
    mark_lost,
    preview_send_quotation,
    reset_to_draft_sale_order,
    restore_lost,
    send_quotation,
    unlock_sale_order,
    update_lost_reason,
    update_sale_order,
    update_sale_order_invoice_schedule_line,
    update_sale_order_line,
    update_tag,
)

router = APIRouter()


# ── Orders ────────────────────────────────────────────────────────────────────


@router.get("/orders", response_model=Page[SaleOrderResponse])
def list_sale_orders_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    state: list[SaleOrderState] | None = Query(None),
    partner_id: UUID | None = Query(None),
    search: str | None = Query(None),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    study_sale: bool | None = Query(
        None, description="A study's own picker passes true, to hide plain orders."
    ),
    mine: bool = Query(False, description="Only quotations I am the salesperson on."),
    salesperson_id: UUID | None = Query(None),
    min_probability: Decimal | None = Query(
        None, ge=0, le=100, description="Odoo's 'Higher Probabilities' filter (≥ 70)."
    ),
    tag_id: UUID | None = Query(None),
    without_tag: str | None = Query(
        None,
        max_length=64,
        description="Hide quotations carrying this tag, by name — 'GRANT' for the "
        "sales team's 'Not A Grant' filter.",
    ),
    sort: str | None = Query(
        None,
        description="Column key (see SALE_ORDER_SORT_COLUMNS), '-' prefix for descending.",
    ),
):
    return paginate(
        list_sale_orders(
            db,
            company_id,
            state=state,
            partner_id=partner_id,
            search=search,
            date_from=date_from,
            date_to=date_to,
            study_sale=study_sale,
            salesperson_id=current_user.get_uuid() if mine else salesperson_id,
            min_probability=min_probability,
            tag_id=tag_id,
            without_tag=without_tag,
            sort=sort,
        )
    )


@router.post(
    "/orders", response_model=SaleOrderResponse, status_code=status.HTTP_201_CREATED
)
def create_sale_order_endpoint(
    data: SaleOrderCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("sales", ["create"])),
):
    return create_sale_order(db, company_id, data, created_by=current_user.get_uuid())


@router.get("/orders/{order_id}", response_model=SaleOrderResponse)
def get_sale_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return get_sale_order(db, company_id, order_id)


@router.patch("/orders/{order_id}", response_model=SaleOrderResponse)
def update_sale_order_endpoint(
    order_id: UUID,
    data: SaleOrderUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return update_sale_order(db, company_id, order_id, data)


@router.delete("/orders/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sale_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["delete"])),
):
    delete_sale_order(db, company_id, order_id)


@router.post("/orders/bulk-delete", response_model=SaleOrderBulkDeleteResponse)
def bulk_delete_sale_orders_endpoint(
    data: SaleOrderBulkDelete,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["delete"])),
):
    deleted = bulk_delete_sale_orders(db, company_id, data.ids)
    return SaleOrderBulkDeleteResponse(deleted=deleted)


# ── State transitions ─────────────────────────────────────────────────────────


@router.post("/orders/{order_id}/confirm", response_model=SaleOrderResponse)
def confirm_sale_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return confirm_sale_order(db, company_id, order_id)


@router.get("/orders/{order_id}/send/preview", response_model=SaleOrderSendPreview)
def preview_send_quotation_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    """Defaults for the Send by Email compose panel — read-only."""
    return preview_send_quotation(db, company_id, order_id)


@router.post("/orders/{order_id}/send", response_model=SaleOrderResponse)
def send_quotation_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
    data: SaleOrderSend | None = None,
):
    return send_quotation(db, company_id, order_id, data)


@router.post("/orders/{order_id}/cancel", response_model=SaleOrderResponse)
def cancel_sale_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return cancel_sale_order(db, company_id, order_id)


@router.post("/orders/{order_id}/lock", response_model=SaleOrderResponse)
def lock_sale_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return lock_sale_order(db, company_id, order_id)


@router.post("/orders/{order_id}/reset-to-draft", response_model=SaleOrderResponse)
def reset_to_draft_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return reset_to_draft_sale_order(db, company_id, order_id)


@router.post("/orders/{order_id}/unlock", response_model=SaleOrderResponse)
def unlock_sale_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return unlock_sale_order(db, company_id, order_id)


# ── Outcomes ──────────────────────────────────────────────────────────────────


@router.post("/orders/bulk-mark-lost", response_model=SaleOrderBulkMarkLostResponse)
def bulk_mark_lost_endpoint(
    data: SaleOrderBulkMarkLost,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("sales", ["update"])),
):
    marked = bulk_mark_lost(
        db,
        company_id,
        data.ids,
        lost_reason_id=data.lost_reason_id,
        note=data.note,
        actor_id=current_user.get_uuid(),
    )
    return SaleOrderBulkMarkLostResponse(marked=marked)


@router.post("/orders/{order_id}/mark-lost", response_model=SaleOrderResponse)
def mark_lost_endpoint(
    order_id: UUID,
    data: SaleOrderMarkLost,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("sales", ["update"])),
):
    return mark_lost(
        db,
        company_id,
        order_id,
        lost_reason_id=data.lost_reason_id,
        note=data.note,
        actor_id=current_user.get_uuid(),
    )


@router.post("/orders/{order_id}/restore", response_model=SaleOrderResponse)
def restore_lost_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    # A manager's call (decision N2) — Sales Manager and Sales Admin hold
    # ``restore``; a Sales User can mark lost but not undo it.
    _=Depends(require_permission("sales", ["restore"])),
):
    return restore_lost(db, company_id, order_id, actor_id=current_user.get_uuid())


# ── Configuration: lost reasons ───────────────────────────────────────────────


@router.get("/lost-reasons", response_model=list[SaleLostReasonResponse])
def list_lost_reasons_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    include_inactive: bool = Query(False),
):
    return list_lost_reasons(db, company_id, include_inactive=include_inactive)


@router.post(
    "/lost-reasons",
    response_model=SaleLostReasonResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_lost_reason_endpoint(
    data: SaleLostReasonCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["configure"])),
):
    return create_lost_reason(db, company_id, data)


@router.patch("/lost-reasons/{reason_id}", response_model=SaleLostReasonResponse)
def update_lost_reason_endpoint(
    reason_id: UUID,
    data: SaleLostReasonUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["configure"])),
):
    return update_lost_reason(db, company_id, reason_id, data)


@router.delete("/lost-reasons/{reason_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lost_reason_endpoint(
    reason_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["configure"])),
):
    delete_lost_reason(db, company_id, reason_id)


# ── Configuration: tags ───────────────────────────────────────────────────────


@router.get("/tags", response_model=list[SaleTagResponse])
def list_tags_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    return list_tags(db, company_id)


@router.post(
    "/tags", response_model=SaleTagResponse, status_code=status.HTTP_201_CREATED
)
def create_tag_endpoint(
    data: SaleTagCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["configure"])),
):
    return create_tag(db, company_id, data)


@router.patch("/tags/{tag_id}", response_model=SaleTagResponse)
def update_tag_endpoint(
    tag_id: UUID,
    data: SaleTagUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["configure"])),
):
    return update_tag(db, company_id, tag_id, data)


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag_endpoint(
    tag_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["configure"])),
):
    delete_tag(db, company_id, tag_id)


@router.post(
    "/orders/{order_id}/invoice",
    response_model=SaleOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invoice_from_order_endpoint(
    order_id: UUID,
    data: SaleOrderInvoiceCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return create_invoice_from_order(db, company_id, order_id, data)


@router.get("/orders/{order_id}/pdf", summary="Sale order / quotation PDF")
async def get_sale_order_pdf_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    inline: bool = Query(default=True),
):
    ctx = await asyncio.to_thread(
        sale_order_pdf_ctx, db, company_id=company_id, order_id=order_id
    )
    pdf = await asyncio.to_thread(render_pdf, "sales/sale_order.html", ctx)
    ref = ctx["order"].get("name") or str(order_id)
    return pdf_response(pdf, f"sale-order-{ref}.pdf", inline=inline)


# ── Order Lines ───────────────────────────────────────────────────────────────


@router.get("/orders/{order_id}/lines", response_model=list[SaleOrderLineResponse])
def list_sale_order_lines_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    order_resp = get_sale_order(db, company_id, order_id)
    return order_resp.lines


@router.post(
    "/orders/{order_id}/lines",
    response_model=SaleOrderLineResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_sale_order_line_endpoint(
    order_id: UUID,
    data: SaleOrderLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return add_sale_order_line(db, company_id, order_id, data)


@router.patch(
    "/orders/{order_id}/lines/{line_id}", response_model=SaleOrderLineResponse
)
def update_sale_order_line_endpoint(
    order_id: UUID,
    line_id: UUID,
    data: SaleOrderLineUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return update_sale_order_line(db, company_id, order_id, line_id, data)


@router.delete(
    "/orders/{order_id}/lines/{line_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_sale_order_line_endpoint(
    order_id: UUID,
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    delete_sale_order_line(db, company_id, order_id, line_id)


# ── Invoice Schedule Lines (Study Sale only) ─────────────────────────────────


@router.get(
    "/orders/{order_id}/invoice-schedule-lines",
    response_model=list[SaleOrderInvoiceScheduleLineResponse],
)
def list_sale_order_invoice_schedule_lines_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
):
    order_resp = get_sale_order(db, company_id, order_id)
    return order_resp.invoice_schedule_lines


@router.post(
    "/orders/{order_id}/invoice-schedule-lines",
    response_model=SaleOrderInvoiceScheduleLineResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_sale_order_invoice_schedule_line_endpoint(
    order_id: UUID,
    data: SaleOrderInvoiceScheduleLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return add_sale_order_invoice_schedule_line(db, company_id, order_id, data)


@router.patch(
    "/orders/{order_id}/invoice-schedule-lines/{line_id}",
    response_model=SaleOrderInvoiceScheduleLineResponse,
)
def update_sale_order_invoice_schedule_line_endpoint(
    order_id: UUID,
    line_id: UUID,
    data: SaleOrderInvoiceScheduleLineUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    return update_sale_order_invoice_schedule_line(
        db, company_id, order_id, line_id, data
    )


@router.delete(
    "/orders/{order_id}/invoice-schedule-lines/{line_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_sale_order_invoice_schedule_line_endpoint(
    order_id: UUID,
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("sales", ["update"])),
):
    delete_sale_order_invoice_schedule_line(db, company_id, order_id, line_id)
