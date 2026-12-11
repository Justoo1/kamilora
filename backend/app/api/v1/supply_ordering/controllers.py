"""Supply Ordering HTTP surface — thin. Each route resolves its inputs, calls
one service function and returns; the `can_*` flags on every response come
from the same gates the services enforce."""

import asyncio
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi_pagination import Page, paginate
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query

from api.v1.auth.dependencies import CurrentUser
from api.v1.products.schemas import ProductSearchResult
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .animal_orders import (
    animal_order_counts,
    animal_request_pdf_ctx,
    characteristic_suggestions,
    create_animal_order,
    delete_animal_order,
    get_animal_order,
    list_animal_orders,
    raise_item_request,
    suggested_product,
    update_animal_order,
)
from .animal_orders import (
    build_responses as build_order_responses,
)
from .dependencies import (
    require_so_animal_order,
    require_so_approve,
    require_so_archive,
    require_so_create,
    require_so_delete,
    require_so_order,
    require_so_read,
    require_so_update,
)
from .expenses import list_study_expenses, study_expense_detail
from .lookups import (
    RefOption,
    StrainCreate,
    StudyAnimalDefaults,
    StudyOption,
    VendorOption,
    add_strain,
    lookup_durations,
    lookup_products,
    lookup_rooms,
    lookup_species,
    lookup_strains,
    lookup_studies,
    lookup_users,
    lookup_vendors,
    study_animal_defaults,
)
from .models import ItemRequestState
from .purchase_link import (
    add_to_order,
    create_rfqs,
    detach_from_order,
    open_orders_for,
    sync_from_purchase,
)
from .schemas import (
    AddToOrderRequest,
    AnimalOrderCounts,
    AnimalOrderCreate,
    AnimalOrderItemRequestCreate,
    AnimalOrderResponse,
    AnimalOrderUpdate,
    ApproveRequest,
    BulkActionResponse,
    BulkIdsRequest,
    ItemRequestCreate,
    ItemRequestResponse,
    ItemRequestUpdate,
    OpenOrder,
    PrefillResponse,
    ProductSuggestion,
    RejectRequest,
    RfqResult,
    StateCounts,
    StudyExpenseDetail,
    StudyExpenseSummary,
)
from .services import (
    actor_perms,
    approve_item_request,
    build_detail_response,
    build_responses,
    bulk_apply,
    create_item_request,
    delete_item_request,
    get_item_request,
    list_item_requests_query,
    prefill,
    reject_item_request,
    set_archived,
    state_counts,
    update_item_request,
)

router = APIRouter()


def _one(db: DbSession, req, user: CurrentUser) -> ItemRequestResponse:
    return build_detail_response(db, req, actor_perms(db, user.user_id))


def _one_order(db: DbSession, order, user: CurrentUser) -> AnimalOrderResponse:
    return build_order_responses(db, [order], actor_perms(db, user.user_id))[0]


def _list_filters(
    *,
    user_id: UUID,
    state: list[ItemRequestState] | None,
    requester_id: UUID | None,
    vendor_id: UUID | None,
    study_id: UUID | None,
    product_id: UUID | None,
    q: str | None,
    active: bool | None,
    mine: bool,
    date_from: date | None,
    date_to: date | None,
    purchase_order_id: UUID | None = None,
) -> dict:
    return {
        "state": state,
        # "My requests" is the requester filter pointed at yourself.
        "requester_id": user_id if mine else requester_id,
        "vendor_id": vendor_id,
        "study_id": study_id,
        "product_id": product_id,
        "q": q,
        "active": active,
        "date_from": date_from,
        "date_to": date_to,
        "purchase_order_id": purchase_order_id,
    }


# ── Study expenses (step 5) ───────────────────────────────────────────────────


@router.get(
    "/study-expenses",
    response_model=Page[StudyExpenseSummary],
    dependencies=[Depends(require_so_read)],
)
def list_study_expenses_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    """Every study with live item requests, biggest spend first. Paginated in
    memory: the figures are derived per study and there are a few hundred."""
    sync_from_purchase(db, company_id)
    return paginate(list_study_expenses(db, company_id=company_id, q=q))


@router.get(
    "/study-expenses/{study_id}",
    response_model=StudyExpenseDetail,
    dependencies=[Depends(require_so_read)],
)
def study_expense_detail_endpoint(
    study_id: UUID, db: DbSession, company_id: CurrentCompany
):
    sync_from_purchase(db, company_id)
    return study_expense_detail(db, company_id=company_id, study_id=study_id)


# ── The form's pickers (stage 9 finding: a requester holds no Products or
# Contacts right, so the shared pickers 403'd) ────────────────────────────────


@router.get(
    "/lookups/products",
    response_model=list[ProductSearchResult],
    dependencies=[Depends(require_so_read)],
)
def lookup_products_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str = Query(""),
    limit: int = Query(20, ge=1, le=50),
):
    return lookup_products(db, company_id=company_id, q=q, limit=limit)


@router.get(
    "/lookups/vendors",
    response_model=list[VendorOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_vendors_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
):
    return lookup_vendors(db, company_id=company_id, q=q, limit=limit)


@router.get(
    "/lookups/studies",
    response_model=list[StudyOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_studies_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None),
    limit: int = Query(20, ge=1, le=50),
):
    return lookup_studies(db, company_id=company_id, q=q, limit=limit)


# ── Animal orders ─────────────────────────────────────────────────────────────


@router.get(
    "/lookups/species",
    response_model=list[RefOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_species_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    return lookup_species(db, company_id=company_id, q=q)


@router.get(
    "/lookups/strains",
    response_model=list[RefOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_strains_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    species_id: UUID | None = Query(None),
    q: str | None = Query(None),
):
    return lookup_strains(db, company_id=company_id, species_id=species_id, q=q)


@router.post(
    "/lookups/strains",
    response_model=RefOption,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_so_create)],
)
def add_strain_endpoint(data: StrainCreate, db: DbSession, company_id: CurrentCompany):
    """The plus beside an animal order's strain: adds one to Study Radar's
    list (Study Radar has no screen for it)."""
    return add_strain(db, company_id=company_id, data=data)


@router.get(
    "/lookups/durations",
    response_model=list[RefOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_durations_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    return lookup_durations(db, company_id=company_id, q=q)


@router.get(
    "/lookups/rooms",
    response_model=list[RefOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_rooms_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    return lookup_rooms(db, company_id=company_id, q=q)


@router.get(
    "/lookups/users",
    response_model=list[RefOption],
    dependencies=[Depends(require_so_read)],
)
def lookup_users_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    return lookup_users(db, company_id=company_id, q=q)


@router.get(
    "/lookups/studies/{study_id}/animal-defaults",
    response_model=StudyAnimalDefaults,
    dependencies=[Depends(require_so_read)],
)
def study_animal_defaults_endpoint(
    db: DbSession, company_id: CurrentCompany, study_id: UUID
):
    """What picking a study fills on a new animal order."""
    return study_animal_defaults(db, company_id=company_id, study_id=study_id)


@router.get(
    "/animal-orders",
    response_model=Page[AnimalOrderResponse],
    dependencies=[Depends(require_so_read)],
)
def list_animal_orders_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    q: str | None = Query(None),
    state: list[str] | None = Query(None),
):
    perms = actor_perms(db, user.user_id)
    return paginate(
        list_animal_orders(db, company_id=company_id, perms=perms, q=q, state=state)
    )


@router.get(
    "/animal-orders/summary",
    response_model=AnimalOrderCounts,
    dependencies=[Depends(require_so_read)],
)
def animal_order_counts_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    """One count per status, for the board's column headers."""
    return animal_order_counts(db, company_id=company_id, q=q)


@router.get(
    "/animal-orders/characteristics",
    response_model=list[str],
    dependencies=[Depends(require_so_read)],
)
def characteristics_endpoint(
    db: DbSession, company_id: CurrentCompany, q: str | None = Query(None)
):
    """Tags used on earlier orders, for the characteristics fields."""
    return characteristic_suggestions(db, company_id=company_id, q=q)


@router.post(
    "/animal-orders",
    response_model=AnimalOrderResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_so_create)],
)
def create_animal_order_endpoint(
    data: AnimalOrderCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    order = create_animal_order(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        perms=actor_perms(db, user.user_id),
        data=data,
    )
    return _one_order(db, order, user)


@router.get(
    "/animal-orders/{order_id}",
    response_model=AnimalOrderResponse,
    dependencies=[Depends(require_so_read)],
)
def get_animal_order_endpoint(
    order_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    order = get_animal_order(db, company_id=company_id, order_id=order_id)
    return _one_order(db, order, user)


@router.patch(
    "/animal-orders/{order_id}",
    response_model=AnimalOrderResponse,
    dependencies=[Depends(require_so_update)],
)
def update_animal_order_endpoint(
    order_id: UUID,
    data: AnimalOrderUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    order = update_animal_order(
        db,
        company_id=company_id,
        perms=actor_perms(db, user.user_id),
        order_id=order_id,
        data=data,
    )
    return _one_order(db, order, user)


@router.delete(
    "/animal-orders/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_so_delete)],
)
def delete_animal_order_endpoint(
    order_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    delete_animal_order(
        db,
        company_id=company_id,
        perms=actor_perms(db, user.user_id),
        order_id=order_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/animal-orders/{order_id}/item-request",
    response_model=AnimalOrderResponse,
    dependencies=[Depends(require_so_animal_order)],
)
def raise_item_request_endpoint(
    order_id: UUID,
    data: AnimalOrderItemRequestCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    """The Animal Orderer raises the item request behind the order."""
    order = raise_item_request(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        perms=actor_perms(db, user.user_id),
        order_id=order_id,
        data=data,
    )
    return _one_order(db, order, user)


@router.get(
    "/animal-orders/{order_id}/product-suggestion",
    response_model=ProductSuggestion | None,
    dependencies=[Depends(require_so_read)],
)
def product_suggestion_endpoint(
    order_id: UUID, db: DbSession, company_id: CurrentCompany
):
    order = get_animal_order(db, company_id=company_id, order_id=order_id)
    return suggested_product(db, company_id=company_id, strain_id=order.strain_id)


@router.get("/animal-orders/{order_id}/pdf", dependencies=[Depends(require_so_read)])
async def animal_request_pdf_endpoint(
    order_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    inline: bool = Query(default=True),
):
    """Odoo's "Animal Request" form. No `.pdf` in the path: download managers
    take over any URL ending in it (see core/report_engine.pdf_response)."""
    ctx = await asyncio.to_thread(
        animal_request_pdf_ctx,
        db,
        company_id=company_id,
        order_id=order_id,
        perms=actor_perms(db, user.user_id),
    )
    pdf = await asyncio.to_thread(
        render_pdf, "supply_ordering/animal_request.html", ctx
    )
    number = ctx["order"].study_number or "animal-order"
    return pdf_response(pdf, f"Animal Request {number}.pdf", inline=inline)


# ── Item requests ─────────────────────────────────────────────────────────────


@router.get(
    "/item-requests",
    response_model=Page[ItemRequestResponse],
    dependencies=[Depends(require_so_read)],
)
def list_item_requests_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    state: list[ItemRequestState] | None = Query(None),
    requester_id: UUID | None = Query(None),
    vendor_id: UUID | None = Query(None),
    study_id: UUID | None = Query(None),
    product_id: UUID | None = Query(None),
    q: str | None = Query(None),
    # True = live rows (the default everywhere), False = archived, omit the
    # parameter entirely with `all=true` to see both.
    active: bool = Query(True),
    all: bool = Query(False),
    mine: bool = Query(False),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    purchase_order_id: UUID | None = Query(None),
):
    # The warehouse may have moved since anyone last looked: bring every
    # request on an order in step before the page is read.
    sync_from_purchase(db, company_id)
    perms = actor_perms(db, user.user_id)
    filters = _list_filters(
        user_id=user.user_id,
        state=state,
        requester_id=requester_id,
        vendor_id=vendor_id,
        study_id=study_id,
        product_id=product_id,
        q=q,
        active=None if all else active,
        mine=mine,
        date_from=date_from,
        date_to=date_to,
        purchase_order_id=purchase_order_id,
    )
    query = list_item_requests_query(db, company_id=company_id, **filters)
    return paginate_query(
        db, query, transformer=lambda rows: build_responses(db, rows, perms)
    )


@router.get(
    "/item-requests/summary",
    response_model=StateCounts,
    dependencies=[Depends(require_so_read)],
)
def state_counts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    requester_id: UUID | None = Query(None),
    vendor_id: UUID | None = Query(None),
    study_id: UUID | None = Query(None),
    product_id: UUID | None = Query(None),
    q: str | None = Query(None),
    active: bool = Query(True),
    all: bool = Query(False),
    mine: bool = Query(False),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
):
    sync_from_purchase(db, company_id)
    filters = _list_filters(
        user_id=user.user_id,
        state=None,
        requester_id=requester_id,
        vendor_id=vendor_id,
        study_id=study_id,
        product_id=product_id,
        q=q,
        active=None if all else active,
        mine=mine,
        date_from=date_from,
        date_to=date_to,
    )
    return state_counts(db, company_id=company_id, **filters)


@router.get(
    "/item-requests/prefill",
    response_model=PrefillResponse,
    dependencies=[Depends(require_so_read)],
)
def prefill_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    product_id: UUID = Query(...),
    quantity: Decimal | None = Query(None, gt=0),
    vendor_id: UUID | None = Query(None),
):
    """What the form fills in once a product is picked."""
    return prefill(
        db,
        company_id=company_id,
        product_id=product_id,
        quantity=quantity,
        vendor_id=vendor_id,
    )


@router.post(
    "/item-requests",
    response_model=ItemRequestResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_so_create)],
)
def create_item_request_endpoint(
    data: ItemRequestCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    req = create_item_request(
        db, company_id=company_id, actor_id=user.user_id, data=data
    )
    return _one(db, req, user)


# ── Bulk actions (the board's multi-select). Declared BEFORE the
# `/item-requests/{request_id}` routes: otherwise "bulk" is read as a UUID
# and refused with a 422 before this router is ever reached. ─────────────


@router.post(
    "/item-requests/bulk/approve",
    response_model=BulkActionResponse,
    dependencies=[Depends(require_so_approve)],
)
def bulk_approve_endpoint(
    data: BulkIdsRequest, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    return bulk_apply(
        db,
        company_id=company_id,
        ids=data.ids,
        action=lambda rid: approve_item_request(
            db,
            company_id=company_id,
            actor_id=user.user_id,
            request_id=rid,
            rest=data.rest.value if data.rest else None,
        ),
    )


@router.post(
    "/item-requests/bulk/reject",
    response_model=BulkActionResponse,
    dependencies=[Depends(require_so_approve)],
)
def bulk_reject_endpoint(
    data: BulkIdsRequest, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    return bulk_apply(
        db,
        company_id=company_id,
        ids=data.ids,
        action=lambda rid: reject_item_request(
            db,
            company_id=company_id,
            actor_id=user.user_id,
            request_id=rid,
            reason=data.reason,
        ),
    )


@router.post(
    "/item-requests/bulk/archive",
    response_model=BulkActionResponse,
    dependencies=[Depends(require_so_archive)],
)
def bulk_archive_endpoint(
    data: BulkIdsRequest, db: DbSession, company_id: CurrentCompany
):
    return bulk_apply(
        db,
        company_id=company_id,
        ids=data.ids,
        action=lambda rid: set_archived(
            db, company_id=company_id, request_id=rid, archived=True
        ),
    )


@router.post(
    "/item-requests/bulk/delete",
    response_model=BulkActionResponse,
    dependencies=[Depends(require_so_delete)],
)
def bulk_delete_endpoint(
    data: BulkIdsRequest, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    return bulk_apply(
        db,
        company_id=company_id,
        ids=data.ids,
        action=lambda rid: delete_item_request(
            db, company_id=company_id, actor_id=user.user_id, request_id=rid
        ),
    )


@router.post(
    "/item-requests/bulk/create-rfq",
    response_model=RfqResult,
    dependencies=[Depends(require_so_order)],
)
def bulk_create_rfq_endpoint(
    data: BulkIdsRequest, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    """One draft RFQ per vendor from the approved requests given."""
    return create_rfqs(db, company_id=company_id, actor_id=user.user_id, ids=data.ids)


@router.get(
    "/item-requests/{request_id}",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_read)],
)
def get_item_request_endpoint(
    request_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    sync_from_purchase(db, company_id, request_ids=[request_id])
    req = get_item_request(db, company_id, request_id)
    return _one(db, req, user)


@router.patch(
    "/item-requests/{request_id}",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_update)],
)
def update_item_request_endpoint(
    request_id: UUID,
    data: ItemRequestUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    req = update_item_request(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        request_id=request_id,
        data=data,
    )
    return _one(db, req, user)


@router.delete(
    "/item-requests/{request_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_so_delete)],
)
def delete_item_request_endpoint(
    request_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    delete_item_request(
        db, company_id=company_id, actor_id=user.user_id, request_id=request_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Workflow ──────────────────────────────────────────────────────────────────


@router.post(
    "/item-requests/{request_id}/approve",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_approve)],
)
def approve_endpoint(
    request_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: ApproveRequest | None = None,
):
    """Approve. When the shelf is short and no choice was sent, refused with
    code "stock_short" and the figures (services.approve_item_request)."""
    req = approve_item_request(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        request_id=request_id,
        rest=data.rest.value if data and data.rest else None,
    )
    return _one(db, req, user)


@router.post(
    "/item-requests/{request_id}/reject",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_approve)],
)
def reject_endpoint(
    request_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
    data: RejectRequest | None = None,
):
    req = reject_item_request(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        request_id=request_id,
        reason=data.reason if data else None,
    )
    return _one(db, req, user)


@router.post(
    "/item-requests/{request_id}/archive",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_archive)],
)
def archive_endpoint(
    request_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    req = set_archived(db, company_id=company_id, request_id=request_id, archived=True)
    return _one(db, req, user)


@router.post(
    "/item-requests/{request_id}/unarchive",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_archive)],
)
def unarchive_endpoint(
    request_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    req = set_archived(db, company_id=company_id, request_id=request_id, archived=False)
    return _one(db, req, user)


# ── The purchase link (step 3) ────────────────────────────────────────────────


@router.get(
    "/item-requests/{request_id}/open-orders",
    response_model=list[OpenOrder],
    dependencies=[Depends(require_so_order)],
)
def open_orders_endpoint(request_id: UUID, db: DbSession, company_id: CurrentCompany):
    """Draft or sent RFQs to this request's vendor that it could join."""
    return open_orders_for(db, company_id=company_id, request_id=request_id)


@router.post(
    "/item-requests/{request_id}/create-rfq",
    response_model=RfqResult,
    dependencies=[Depends(require_so_order)],
)
def create_rfq_endpoint(
    request_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    return create_rfqs(
        db, company_id=company_id, actor_id=user.user_id, ids=[request_id]
    )


@router.post(
    "/item-requests/{request_id}/add-to-order",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_order)],
)
def add_to_order_endpoint(
    request_id: UUID,
    data: AddToOrderRequest,
    db: DbSession,
    company_id: CurrentCompany,
    user: CurrentUser,
):
    req = add_to_order(
        db,
        company_id=company_id,
        actor_id=user.user_id,
        request_id=request_id,
        order_id=data.order_id,
    )
    return _one(db, req, user)


@router.post(
    "/item-requests/{request_id}/detach",
    response_model=ItemRequestResponse,
    dependencies=[Depends(require_so_order)],
)
def detach_endpoint(
    request_id: UUID, db: DbSession, company_id: CurrentCompany, user: CurrentUser
):
    req = detach_from_order(
        db, company_id=company_id, actor_id=user.user_id, request_id=request_id
    )
    return _one(db, req, user)
