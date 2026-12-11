"""Purchase module FastAPI routes."""

import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi_pagination import Page, paginate

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .models import PurchaseOrderState
from .report_contexts import purchase_order_pdf_ctx
from .schemas import (
    BulkDeleteRequest,
    PurchaseBillCreate,
    PurchaseBillResponse,
    PurchaseOrderCreate,
    PurchaseOrderLineCreate,
    PurchaseOrderListItem,
    PurchaseOrderResponse,
    PurchaseOrderUpdate,
    PurchaseReceiptCreate,
    PurchaseReceiptResponse,
)
from .services import (
    add_purchase_order_line,
    bulk_delete_purchase_orders,
    cancel_purchase_order,
    confirm_purchase_order,
    create_bill_from_po,
    create_purchase_order,
    create_receipt_from_po,
    delete_purchase_order,
    delete_purchase_order_line,
    get_purchase_order,
    list_purchase_orders,
    reset_to_draft_purchase_order,
    send_rfq,
    update_purchase_order,
    update_purchase_order_line,
)

router = APIRouter()


# ── List & CRUD ────────────────────────────────────────────────────────────────────


@router.get("/orders", response_model=Page[PurchaseOrderListItem])
def list_purchase_orders_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    state: list[PurchaseOrderState] | None = Query(None),
    vendor_id: UUID | None = Query(None),
    search: str | None = Query(None),
    sort: str | None = Query(
        None,
        description="Column key (see PURCHASE_ORDER_SORT_COLUMNS), '-' prefix for descending.",
    ),
) -> Page[PurchaseOrderListItem]:
    """List purchase orders."""
    orders = list_purchase_orders(
        db,
        company_id=company_id,
        state=state,
        vendor_id=vendor_id,
        search=search,
        sort=sort,
    )
    items = [
        PurchaseOrderListItem(
            id=o.id,
            name=o.name,
            state=o.state,
            vendor_id=o.vendor_id,
            vendor_name=o.vendor.name if o.vendor else None,
            date_order=o.date_order.isoformat(),
            currency=o.currency,
            amount_total=o.amount_total,
        )
        for o in orders
    ]
    return paginate(items)


@router.post("/orders", response_model=PurchaseOrderResponse)
def create_purchase_order_endpoint(
    data: PurchaseOrderCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("purchase", ["create"])),
) -> PurchaseOrderResponse:
    """Create a new purchase order."""
    return create_purchase_order(
        db,
        company_id=company_id,
        data=data,
        buyer_id=current_user.user_id,
    )


@router.get("/orders/{order_id}", response_model=PurchaseOrderResponse)
def get_purchase_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
) -> PurchaseOrderResponse:
    """Fetch a purchase order."""
    return get_purchase_order(db, company_id=company_id, order_id=order_id)


@router.patch("/orders/{order_id}", response_model=PurchaseOrderResponse)
def update_purchase_order_endpoint(
    order_id: UUID,
    data: PurchaseOrderUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseOrderResponse:
    """Update a purchase order."""
    return update_purchase_order(
        db, company_id=company_id, order_id=order_id, data=data
    )


@router.delete("/orders/{order_id}")
def delete_purchase_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["delete"])),
) -> dict:
    """Delete a purchase order."""
    delete_purchase_order(db, company_id=company_id, order_id=order_id)
    return {"status": "deleted"}


@router.post("/orders/bulk-delete")
def bulk_delete_purchase_orders_endpoint(
    request_body: BulkDeleteRequest,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["delete"])),
) -> dict:
    """Bulk delete purchase orders (draft only)."""
    count = bulk_delete_purchase_orders(db, company_id=company_id, ids=request_body.ids)
    return {"status": "deleted", "count": count}


# ── State transitions ──────────────────────────────────────────────────────────────


@router.post("/orders/{order_id}/send", response_model=PurchaseOrderResponse)
def send_rfq_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseOrderResponse:
    """Send an RFQ."""
    return send_rfq(db, company_id=company_id, order_id=order_id)


@router.post("/orders/{order_id}/confirm", response_model=PurchaseOrderResponse)
def confirm_purchase_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseOrderResponse:
    """Confirm a purchase order."""
    return confirm_purchase_order(db, company_id=company_id, order_id=order_id)


@router.post("/orders/{order_id}/cancel", response_model=PurchaseOrderResponse)
def cancel_purchase_order_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseOrderResponse:
    """Cancel a purchase order."""
    return cancel_purchase_order(db, company_id=company_id, order_id=order_id)


@router.post("/orders/{order_id}/reset-to-draft", response_model=PurchaseOrderResponse)
def reset_to_draft_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseOrderResponse:
    """Reset a purchase order to draft."""
    return reset_to_draft_purchase_order(db, company_id=company_id, order_id=order_id)


# ── Line management ────────────────────────────────────────────────────────────────


@router.post("/orders/{order_id}/lines", response_model=dict)
def add_purchase_order_line_endpoint(
    order_id: UUID,
    data: PurchaseOrderLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> dict:
    """Add a line to a purchase order."""
    line = add_purchase_order_line(
        db, company_id=company_id, order_id=order_id, data=data
    )
    return {"line": line}


@router.patch("/orders/{order_id}/lines/{line_id}", response_model=dict)
def update_purchase_order_line_endpoint(
    order_id: UUID,
    line_id: UUID,
    data: PurchaseOrderLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> dict:
    """Update a purchase order line."""
    line = update_purchase_order_line(
        db, company_id=company_id, order_id=order_id, line_id=line_id, data=data
    )
    return {"line": line}


@router.delete("/orders/{order_id}/lines/{line_id}")
def delete_purchase_order_line_endpoint(
    order_id: UUID,
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> dict:
    """Delete a purchase order line."""
    delete_purchase_order_line(
        db, company_id=company_id, order_id=order_id, line_id=line_id
    )
    return {"status": "deleted"}


# ── Print ──────────────────────────────────────────────────────────────────────────


@router.get("/orders/{order_id}/pdf", summary="Purchase order / RFQ PDF")
async def get_purchase_order_pdf_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _: CurrentUser,
    inline: bool = Query(default=True),
):
    """Render a purchase order as a PDF."""
    ctx = await asyncio.to_thread(
        purchase_order_pdf_ctx, db, company_id=company_id, order_id=order_id
    )
    pdf = await asyncio.to_thread(render_pdf, "purchase/purchase_order.html", ctx)
    ref = ctx["order"].get("name") or str(order_id)
    return pdf_response(pdf, f"purchase-order-{ref}.pdf", inline=inline)


# ── Receipt / bill creation ────────────────────────────────────────────────────────


@router.post(
    "/orders/{order_id}/create-receipt", response_model=PurchaseReceiptResponse
)
def create_receipt_from_po_endpoint(
    order_id: UUID,
    data: PurchaseReceiptCreate,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseReceiptResponse:
    """Create an incoming picking for the outstanding qty on a purchase order."""
    return create_receipt_from_po(
        db,
        company_id=company_id,
        order_id=order_id,
        data=data,
        created_by=current_user.user_id,
    )


@router.post("/orders/{order_id}/create-bill", response_model=PurchaseBillResponse)
def create_bill_from_po_endpoint(
    order_id: UUID,
    data: PurchaseBillCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_permission("purchase", ["update"])),
) -> PurchaseBillResponse:
    """Create a draft vendor bill for the unbilled qty on a purchase order."""
    return create_bill_from_po(db, company_id=company_id, order_id=order_id, data=data)
