import asyncio
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile
from fastapi_pagination import Page, paginate

# The module's only database-side pagination, aliased so every existing
# endpoint keeps the in-memory `paginate` it was written against. A movement
# history is unbounded, unlike a warehouse's locations or operation types, so
# it is the one list that must not be materialised to be sliced (NAP-171).
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .counts import (
    add_count_line,
    apply_count,
    cancel_count,
    count_rows,
    counts_query,
    create_count,
    delete_count,
    delete_count_line,
    get_count,
    update_count_line,
)
from .dependencies import (
    require_inventory_configure,
    require_inventory_create,
    require_inventory_delete,
    require_inventory_read,
    require_inventory_update,
)
from .expiry import MAX_HORIZON_DAYS as EXPIRY_MAX_HORIZON_DAYS
from .expiry import find_expiring
from .lots import (
    create_lot,
    delete_lot,
    get_lot,
    lot_rows,
    lot_traceability,
    lots_query,
    lots_summary,
    update_lot,
)
from .models import LocationUsage, PickingState, PickingTypeCode, StockCountState
from .moves import build_move_rows, moves_query
from .pickings import (
    TransferView,
    _picking_response,
    add_move_line,
    add_picking_move,
    attach_origin_document,
    cancel_picking,
    create_picking,
    create_return,
    delete_move_line,
    delete_picking,
    delete_picking_move,
    get_picking,
    picking_list_items,
    pickings_query,
    remove_origin_document,
    update_move_line,
    update_picking,
    update_picking_move,
    validate_picking,
)
from .reorder import (
    create_reorder_rule,
    delete_reorder_rule,
    get_reorder_rule,
    reorder_rules_page,
    reorder_rules_summary,
    stock_alerts,
    update_reorder_rule,
)
from .replenish import replenish
from .reservations import check_availability, confirm_picking, unreserve_picking
from .scan import resolve_scan
from .schemas import (
    CategoryValuationResponse,
    CategoryValuationUpdate,
    ExpiringBatchRow,
    ExpiringBatchSummary,
    InventorySettingsResponse,
    InventorySettingsUpdate,
    LotCreate,
    LotResponse,
    LotSummary,
    LotTraceabilityRow,
    LotUpdate,
    OperationTypeOverview,
    QuantAdjustRequest,
    QuantAdjustResponse,
    QuantCountRequest,
    QuantRelocateRequest,
    QuantRelocateResponse,
    ReconciliationLine,
    ReconciliationPartnerRow,
    ReconciliationReport,
    ReconciliationSummary,
    ReorderRuleCreate,
    ReorderRuleResponse,
    ReorderRuleSummary,
    ReorderRuleUpdate,
    ReplenishmentResult,
    ReservationHolder,
    ReservationResponse,
    ScanResult,
    StockAlert,
    StockCountApplyResponse,
    StockCountCreate,
    StockCountLineCreate,
    StockCountLineUpdate,
    StockCountListItem,
    StockCountResponse,
    StockLocationCreate,
    StockLocationResponse,
    StockLocationUpdate,
    StockMoveCreate,
    StockMoveHistoryItem,
    StockMoveLineCreate,
    StockMoveLineUpdate,
    StockMoveUpdate,
    StockPickingCreate,
    StockPickingListItem,
    StockPickingResponse,
    StockPickingTypeCreate,
    StockPickingTypeResponse,
    StockPickingTypeUpdate,
    StockPickingUpdate,
    StockQuantGroup,
    StockQuantResponse,
    StockQuantSummary,
    StockWarehouseCreate,
    StockWarehouseResponse,
    StockWarehouseUpdate,
    ValidateRequest,
    ValidateResponse,
    ValuationAccountOption,
    ValuationReport,
)
from .services import (
    QuantGrouping,
    adjust_quant,
    build_quant_response,
    count_stock_at,
    create_location,
    delete_location,
    get_location,
    get_settings,
    list_picking_types,
    list_warehouses,
    location_rows,
    locations_query,
    quant_groups_query,
    quant_rows,
    quant_summary,
    quants_query,
    relocate_quant,
    update_location,
    update_settings,
)
from .settlement import (
    ReconciliationKind,
    ReconciliationSort,
    reconciliation_partners,
    reconciliation_report,
    reconciliation_rows,
    reconciliation_summary,
    settleable_moves,
    sort_reconciliation_rows,
)
from .transit import (
    receive_transfer,
    send_transfer,
    undo_receive,
    undo_send,
)
from .valuation import (
    get_valuation_category,
    list_valuation_accounts,
    list_valuation_categories,
    update_valuation_category,
    valuation_report,
)
from .warehouses import (
    create_picking_type,
    create_warehouse,
    delete_picking_type,
    delete_warehouse,
    get_picking_type,
    get_warehouse,
    operation_type_overview,
    update_picking_type,
    update_warehouse,
)

router = APIRouter()


# ── Settings (per-tenant singleton) ───────────────────────────────────────────


@router.get("/settings/", response_model=InventorySettingsResponse)
def get_settings_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_settings(db, company_id)


@router.put("/settings/", response_model=InventorySettingsResponse)
def update_settings_endpoint(
    data: InventorySettingsUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return update_settings(db, company_id, data)


# ── Stock valuation config (NAP-139) ──────────────────────────────────────────
# Writes need `configure`, exactly like locations and settings — an Inventory
# User who receives goods all day never re-points the ledger.
#
# The GETs need only `read`, which is the module-wide rule (NAP-136): a GET
# that demanded write rights would lock operators out of screens they are meant
# to see, and the RBAC matrix test enforces it. The nav entry is what hides the
# screen from users who can't act on it.
#
# These live under inventory rather than products because valuation is a
# warehouse/finance concern. The screen it serves is now an overview: the
# editing happens on the category form (Inventory → Products → Product
# Categories), where these fields sit beside the costing method and appear only
# once valuation is Automated.
#
# The PATCH below stays even though nothing in the app calls it. It is the only
# route that sets these with `inventory:configure` alone — an Inventory Manager
# with no product rights has no other way in, and the products route would 403
# them. Two write paths for one column is a real cost; losing that role's access
# is a bigger one.
# Products' own category CRUD is left alone — one write path per column.
#
# The account list is served here rather than proxied from accounting for the
# same reason: an Inventory Manager without accounting rights must still be
# able to populate this screen's dropdowns. Same `accounts` rows, one gate.


@router.get(
    "/valuation/accounts",
    response_model=list[ValuationAccountOption],
    summary="Accounts available to the valuation pickers",
)
def list_valuation_accounts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return list_valuation_accounts(db, company_id)


@router.get(
    "/studies",
    summary="Studies stock can be issued to",
)
def list_studies_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """The study picker on the Deliveries screen (NAP-213).

    Served from inventory rather than study_radar so a warehouse operator does
    not need ``study_radar:read`` to name what they are issuing stock for.
    Returns only what a picker needs — this is not a window onto the study
    record.
    """
    from .consumption import list_studies

    return list_studies(db, company_id)


@router.get(
    "/rooms",
    summary="Facility rooms stock can be issued to",
)
def list_rooms_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """The room picker, for the same reason as ``/studies`` above."""
    from .consumption import list_rooms

    return list_rooms(db, company_id)


@router.get(
    "/valuation/report",
    response_model=ValuationReport,
    summary="On-hand stock value, reconciled against the ledger",
)
def valuation_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    category_id: list[UUID] | None = Query(default=None),
    _=Depends(require_inventory_read),
):
    """What stock is worth, and whether the Stock Valuation account agrees.

    The difference between the two is the number worth watching — a gap means
    something posted that shouldn't have, or didn't that should have.

    ``category_id`` may be repeated, and each one brings its whole subtree
    (NAP-214) — which is also how this screen answers "show me everything
    under this category". The reconciliation figures stay company-wide; only
    the lines and ``selection_value`` narrow.
    """
    return valuation_report(db, company_id, category_ids=category_id)


@router.get(
    "/valuation/settleable",
    response_model=list[ReconciliationLine],
    summary="Transfers a bill or invoice for this partner could settle",
)
def settleable_moves_endpoint(
    partner_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    kind: str = Query(
        default="input",
        pattern="^(input|output)$",
        description="input = receipts to bill, output = deliveries to invoice",
    ),
    returns: bool = Query(
        default=False,
        description="Returns awaiting a credit note, instead of receipts or deliveries",
    ),
    _=Depends(require_inventory_read),
):
    """What this vendor's bill (or this customer's invoice) can still cover —
    or, with ``returns``, what their credit note can.

    Oldest first. Only movements with quantity genuinely outstanding appear, so
    a document can't be offered something that's already been settled.
    """
    return settleable_moves(
        db, company_id, partner_id=partner_id, kind=kind, returns=returns
    )


@router.get(
    "/valuation/reconciliation",
    response_model=ReconciliationReport,
    summary="Stock Input / Output still waiting on paperwork",
)
def reconciliation_report_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """What has moved but not yet been billed or invoiced, by partner and age.

    Goes empty when everything is settled — which is also when Stock Input and
    Stock Output should read zero.
    """
    return reconciliation_report(db, company_id)


def _reconciliation_filters(
    q: str | None = Query(
        default=None, description="Transfer reference, product or partner name"
    ),
    partner_id: UUID | None = Query(default=None),
    no_partner: bool = Query(
        default=False, description="Only lines whose transfer names no partner"
    ),
    min_age_days: int | None = Query(
        default=None, ge=0, description="Only lines at least this many days old"
    ),
) -> dict:
    """The screen's filters, shared by the lines, the summary, the partners
    and the printout, so every view of the report is the same set."""
    return {
        "q": q,
        "partner_id": partner_id,
        "no_partner": no_partner,
        "min_age_days": min_age_days,
    }


@router.get(
    "/valuation/reconciliation/lines",
    response_model=Page[ReconciliationLine],
    summary="One side of the reconciliation, filtered, sorted and paged",
)
def reconciliation_lines_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    kind: ReconciliationKind = Query(
        ...,
        description="input — received, not billed; output — delivered, not invoiced",
    ),
    sort: ReconciliationSort = Query(default=ReconciliationSort.age),
    filters: dict = Depends(_reconciliation_filters),
    _=Depends(require_inventory_read),
):
    """A page of outstanding movements on one side.

    "Outstanding" is worked out from the settlements, so the rows are computed
    and then paged — over a handful of queries however long the history.
    """
    rows = reconciliation_rows(db, company_id, kind=kind.value, **filters)
    return paginate(sort_reconciliation_rows(rows, sort))


@router.get(
    "/valuation/reconciliation/summary",
    response_model=ReconciliationSummary,
    summary="Both sides' totals and line counts under the filters",
)
def reconciliation_summary_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filters: dict = Depends(_reconciliation_filters),
    _=Depends(require_inventory_read),
):
    return reconciliation_summary(reconciliation_rows(db, company_id, **filters))


@router.get(
    "/valuation/reconciliation/partners",
    response_model=Page[ReconciliationPartnerRow],
    summary="Outstanding value by partner, largest first, paged",
)
def reconciliation_partners_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    filters: dict = Depends(_reconciliation_filters),
    _=Depends(require_inventory_read),
):
    return paginate(
        reconciliation_partners(reconciliation_rows(db, company_id, **filters))
    )


@router.get(
    "/valuation/categories",
    response_model=list[CategoryValuationResponse],
    summary="Valuation settings for every product category",
)
def list_valuation_categories_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return list_valuation_categories(db, company_id)


@router.get(
    "/valuation/categories/{category_id}",
    response_model=CategoryValuationResponse,
    summary="Valuation settings for one product category",
)
def get_valuation_category_endpoint(
    category_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_valuation_category(db, company_id, category_id)


@router.patch(
    "/valuation/categories/{category_id}",
    response_model=CategoryValuationResponse,
    summary="Set a category's valuation toggle and accounts",
)
def update_valuation_category_endpoint(
    category_id: UUID,
    data: CategoryValuationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return update_valuation_category(db, company_id, category_id, data)


# ── Product Moves report (NAP-171) ────────────────────────────────────────────
# Reads, not configuration: `read` is enough, so an operator can trace what
# happened to a product without any rights to change it. Filters are pushed to
# SQL and the page comes back from the database — see moves.py for why this one
# list does not paginate in memory like the rest of the module.


@router.get(
    "/moves",
    response_model=Page[StockMoveHistoryItem],
    summary="Product Moves — stock movement history",
)
def list_moves_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(
        default=None, description="Product name, internal reference, or transfer"
    ),
    product_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(default=None, description="Source location"),
    location_dest_id: UUID | None = Query(
        default=None, description="Destination location"
    ),
    picking_type_id: UUID | None = Query(default=None),
    state: list[PickingState] | None = Query(
        default=None,
        description="Repeatable — `?state=draft&state=confirmed` for open movements",
    ),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    _=Depends(require_inventory_read),
):
    """Every stock movement, newest first, with its transfer and both ends.

    Includes adjustments and relocations, which have no transfer document — a
    history without them would not reconcile against on-hand.
    """
    return paginate_query(
        db,
        moves_query(
            company_id,
            q=q,
            product_id=product_id,
            location_id=location_id,
            location_dest_id=location_dest_id,
            picking_type_id=picking_type_id,
            states=state,
            date_from=date_from,
            date_to=date_to,
        ),
        transformer=build_move_rows,
    )


@router.get(
    "/search",
    summary="Find a product, batch, shelf or transfer",
)
def inventory_search_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str = Query(default="", max_length=128),
    limit: int = Query(default=8, ge=1, le=25),
    _=Depends(require_inventory_read),
):
    """One box across products, batches, shelves and transfers (NAP-215).

    The first hit is whatever a barcode gun would have resolved the same
    characters to, flagged `exact`. Everything after it is a candidate a human
    clicks — nothing here is ever written onto a document, which is why
    `/inventory/scan` keeps its exact-or-404 contract untouched.
    """
    from .search import search_inventory

    return search_inventory(db, company_id, q=q, limit=limit)


@router.get(
    "/reserved-for",
    summary="What is held for each study and facility room",
)
def reserved_for_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """Stock spoken for and not yet consumed (NAP-219).

    The other direction from `/quants/{id}/reservations`: that one starts at a
    shelf and asks who holds it, this starts at a study and asks what is
    waiting for it.

    Only `confirmed` documents appear. Confirm is what reserves and validate is
    what consumes, so a confirmed issue is stock held and still on the shelf —
    a draft has promised nothing yet, and a validated one has gone.
    """
    from .consumption import reserved_for

    return reserved_for(db, company_id)


@router.get(
    "/batch-sizes",
    summary="How many units are in one batch, per product",
)
def batch_sizes_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    product_id: list[UUID] = Query(default=[]),
    _=Depends(require_inventory_read),
):
    """Which of these products can be counted in batches, and at what size.

    The transfer form asks before it offers a Units/Batches toggle — a toggle
    on a product with no batch size is a choice that does not exist (NAP-211).
    Products without one are absent from the result rather than mapped to null.
    """
    from .packs import sizes_for

    return {k: str(v) for k, v in sizes_for(db, company_id, product_id).items()}


# PDF routes end in `/print`, never `.pdf`: a URL ending in .pdf is grabbed by
# download managers (IDM) before the page's fetch() sees it, and the Print
# button fails with no status. See `core.report_engine.pdf_response`.
@router.get(
    "/valuation/report/print",
    summary="Inventory Valuation, as a PDF",
)
async def valuation_report_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    category_id: list[UUID] | None = Query(default=None),
    inline: bool = True,
    _=Depends(require_inventory_read),
):
    """The same figures as the screen, printable (NAP-214).

    Built from `valuation_report`, not from a second query — a PDF that could
    disagree with the page it was printed from is worse than no PDF.

    `to_thread` on both halves: rendering is CPU-bound and would otherwise
    block the event loop for every other request. That is the SOP module's
    pattern and the reason for it.
    """
    from .report_contexts import valuation_pdf_ctx

    # NOT in a thread: this reads the database, and the request's SQLAlchemy
    # session is not thread-safe. Handing it to a worker can deadlock and hold
    # a pooled connection open, which takes the whole app down rather than the
    # one request. Only `render_pdf` is offloaded — it takes a dict.
    ctx = valuation_pdf_ctx(db, company_id=company_id, category_ids=category_id)
    pdf = await asyncio.to_thread(render_pdf, "inventory/valuation.html", ctx)
    return pdf_response(pdf, "inventory-valuation.pdf", inline=inline)


@router.get(
    "/valuation/reconciliation/print",
    summary="Stock Reconciliation, as a PDF",
)
async def reconciliation_report_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    kind: ReconciliationKind | None = Query(
        default=None, description="One side only; both when omitted"
    ),
    sort: ReconciliationSort = Query(default=ReconciliationSort.age),
    filters: dict = Depends(_reconciliation_filters),
    inline: bool = True,
    _=Depends(require_inventory_read),
):
    """What has moved but is still waiting on paperwork, printable — filtered
    as the screen is, and saying so at the top."""
    from .report_contexts import reconciliation_pdf_ctx

    ctx = reconciliation_pdf_ctx(
        db,
        company_id=company_id,
        kind=kind.value if kind else None,
        sort=sort,
        **filters,
    )
    pdf = await asyncio.to_thread(render_pdf, "inventory/reconciliation.html", ctx)
    return pdf_response(pdf, "stock-reconciliation.pdf", inline=inline)


@router.get(
    "/moves/print",
    summary="Product Moves, as a PDF",
)
async def product_moves_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(
        default=None, description="Product name, internal reference, or transfer"
    ),
    product_id: UUID | None = None,
    location_id: UUID | None = Query(default=None, description="Source location"),
    location_dest_id: UUID | None = Query(
        default=None, description="Destination location"
    ),
    picking_type_id: UUID | None = None,
    state: list[PickingState] | None = Query(
        default=None, description="Repeatable, as on the list"
    ),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    inline: bool = True,
    _=Depends(require_inventory_read),
):
    """Movement history, printable.

    Takes every filter `GET /moves` takes — the screen sends what it has on —
    and echoes them onto the page, so a printed copy is the list on screen
    (every page of it) and says what it was filtered by rather than reading as
    the whole picture.
    """
    from .report_contexts import product_moves_pdf_ctx

    ctx = product_moves_pdf_ctx(
        db,
        company_id=company_id,
        q=q,
        product_id=product_id,
        location_id=location_id,
        location_dest_id=location_dest_id,
        picking_type_id=picking_type_id,
        states=state,
        date_from=date_from,
        date_to=date_to,
    )
    pdf = await asyncio.to_thread(render_pdf, "inventory/product_moves.html", ctx)
    return pdf_response(pdf, "product-moves.pdf", inline=inline)


@router.get(
    "/lots/expiring",
    response_model=ExpiringBatchSummary,
    summary="Batches expiring soon, or already expired, with stock on them",
)
def expiring_batches_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    within_days: int | None = Query(
        default=None,
        ge=0,
        le=EXPIRY_MAX_HORIZON_DAYS,
        description=(
            "Force one window across every batch. Omit to use each product "
            "category's own horizon, which is what the digest email does. "
            "Already-expired batches are always included either way."
        ),
    ),
    limit: int = Query(default=5, ge=1, le=100, description="Rows to return"),
    _=Depends(require_inventory_read),
):
    """The same question the daily digest email answers, for a screen.

    Both call one function, so the card and the email can never disagree about
    how many batches need attention — a dashboard that says 4 beside an email
    that said 6 is worse than neither.

    Only batches with stock still on them: an expired batch with nothing left is
    a historical record, not a problem.
    """
    batches = find_expiring(db, company_id, within_days=within_days)
    return ExpiringBatchSummary(
        total=len(batches),
        expired=sum(1 for b in batches if b.expired),
        forced_within_days=within_days,
        rows=[
            ExpiringBatchRow(
                lot_id=b.lot_id,
                lot_name=b.lot_name,
                product_name=b.product_name,
                expires_on=b.expires_on,
                quantity=b.quantity,
                days_left=b.days_left,
                expired=b.expired,
                horizon_days=b.horizon_days,
            )
            for b in batches[:limit]
        ],
    )


# ── Stock counts (NAP-181) ────────────────────────────────────────────────────
# Counting is day-to-day operations, not warehouse configuration, so writes need
# `update` — the same tier that validates a transfer. Gating this on `configure`
# would mean the people who actually walk the aisles could not record what they
# found.


@router.get("/counts", response_model=Page[StockCountListItem])
def list_counts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    state: StockCountState | None = Query(default=None),
    location_id: UUID | None = Query(default=None),
    _=Depends(require_inventory_read),
):
    return paginate_query(
        db,
        counts_query(company_id, state=state, location_id=location_id),
        transformer=count_rows,
    )


@router.post(
    "/counts",
    response_model=StockCountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Open a count sheet for a location",
)
def create_count_endpoint(
    data: StockCountCreate,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_create),
):
    """Open a sheet, optionally pre-filled with everything on hand there.

    Products the location holds none of can be added line by line — that is
    what a count is for, and what NAP-182 made expressible.
    """
    return create_count(db, company_id, data, created_by=user.user_id)


@router.get("/counts/{count_id}", response_model=StockCountResponse)
def get_count_endpoint(
    count_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_count(db, company_id, count_id)


@router.post(
    "/counts/{count_id}/lines",
    response_model=StockCountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Put a product on the sheet",
)
def add_count_line_endpoint(
    count_id: UUID,
    data: StockCountLineCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    return add_count_line(db, company_id, count_id, data)


@router.patch(
    "/counts/{count_id}/lines/{line_id}",
    response_model=StockCountResponse,
    summary="Record what was counted on one line",
)
def update_count_line_endpoint(
    count_id: UUID,
    line_id: UUID,
    data: StockCountLineUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    """Sending an explicit null clears the figure and un-counts the line."""
    return update_count_line(db, company_id, count_id, line_id, data)


@router.delete("/counts/{count_id}/lines/{line_id}", response_model=StockCountResponse)
def delete_count_line_endpoint(
    count_id: UUID,
    line_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    return delete_count_line(db, company_id, count_id, line_id)


@router.post(
    "/counts/{count_id}/apply",
    response_model=StockCountApplyResponse,
    summary="Apply the counted figures to on-hand",
)
def apply_count_endpoint(
    count_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Set on-hand to what was counted, all lines in one transaction.

    Uncounted lines are skipped, never treated as zero. Each changed line writes
    the same auditable adjustment a single correction does.
    """
    return apply_count(db, company_id, count_id, acting_user_id=user.user_id)


@router.post("/counts/{count_id}/cancel", response_model=StockCountResponse)
def cancel_count_endpoint(
    count_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    """Abandon the sheet but keep it, and its reference, on the record."""
    return cancel_count(db, company_id, count_id)


@router.delete("/counts/{count_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_count_endpoint(
    count_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_delete),
):
    delete_count(db, company_id, count_id)


# ── Reordering rules (NAP-158) ────────────────────────────────────────────────
# Flag-only: a minimum per product per location, compared against on-hand when
# the list is asked for. Nothing is created — there is no purchasing module for
# a rule to raise an order into, and a document with nowhere to go would be
# worse than a list someone reads.
#
# Writes need `configure`, like locations, settings and valuation: a minimum
# reshapes how the warehouse is run rather than being day-to-day operation.


@router.get("/stock-alerts", response_model=list[StockAlert])
def stock_alerts_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    product_id: list[UUID] = Query(default=[], max_length=200),
    _=Depends(require_inventory_read),
):
    """Which of these products are now below a reordering minimum or out of
    stock — asked by a screen right after it moved stock out (2026-10-20)."""
    return stock_alerts(db, company_id, set(product_id))


@router.get("/reorder-rules", response_model=Page[ReorderRuleResponse])
def list_reorder_rules_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    below_only: bool = Query(
        default=False, description="Only rules whose stock has dropped below"
    ),
    location_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, description="Product name or reference"),
    _=Depends(require_inventory_read),
):
    """Every rule with its current on-hand, shortest of stock first.

    On-hand is read now, not cached — that is the whole check. It counts the
    rule's location and every location beneath it, because stock lives on the
    leaves and a rule on a parent that ignored them would flag forever. The
    order is decided over every matching rule; full rows are built only for the
    page being returned.
    """
    ranked, build = reorder_rules_page(
        db,
        company_id,
        below_only=below_only,
        location_id=location_id,
        product_id=product_id,
        q=q,
    )
    return paginate(ranked, transformer=build)


# Ahead of `/reorder-rules/{rule_id}`, so "summary" is never read as a rule id.
@router.get(
    "/reorder-rules/summary",
    response_model=ReorderRuleSummary,
    summary="How many rules match, and how many are below their minimum",
)
def reorder_rules_summary_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    below_only: bool = Query(default=False),
    location_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    q: str | None = Query(default=None, description="Product name or reference"),
    _=Depends(require_inventory_read),
):
    return reorder_rules_summary(
        db,
        company_id,
        below_only=below_only,
        location_id=location_id,
        product_id=product_id,
        q=q,
    )


@router.post(
    "/reorder-rules",
    response_model=ReorderRuleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_reorder_rule_endpoint(
    data: ReorderRuleCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return create_reorder_rule(db, company_id, data)


# ── Replenishment (NAP-192) ───────────────────────────────────────────────────
# `create`, not `configure`. Setting a minimum is warehouse configuration;
# raising an order against one is ordinary operations, and the person who
# notices the shelf is empty is the person who should be able to order more.
#
# Both routes are POST because both create documents: draft RFQs in Purchase
# (2026-10-20; draft receipts before). No Purchase right is asked for — a draft
# commits nothing, and sending, confirming and receiving it stay in Purchase.
# No stock moves here.


@router.post(
    "/reorder-rules/replenish",
    response_model=ReplenishmentResult,
    summary="Raise draft RFQs for everything below minimum",
)
def replenish_all_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_create),
):
    """One draft RFQ per vendor, not per rule — three products from the same
    supplier is one order in the real world.

    Safe to press twice: what is already on order (open RFQs, orders and
    receipts) is subtracted first, so the second press finds nothing left.
    """
    return replenish(db, company_id, created_by=user.user_id)


@router.post(
    "/reorder-rules/{rule_id}/replenish",
    response_model=ReplenishmentResult,
    summary="Raise a draft RFQ for one rule",
)
def replenish_one_endpoint(
    rule_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_create),
):
    return replenish(db, company_id, rule_ids=[rule_id], created_by=user.user_id)


@router.get("/reorder-rules/{rule_id}", response_model=ReorderRuleResponse)
def get_reorder_rule_endpoint(
    rule_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_reorder_rule(db, company_id, rule_id)


@router.patch("/reorder-rules/{rule_id}", response_model=ReorderRuleResponse)
def update_reorder_rule_endpoint(
    rule_id: UUID,
    data: ReorderRuleUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    """Thresholds only — product and location are fixed once set."""
    return update_reorder_rule(db, company_id, rule_id, data)


@router.delete("/reorder-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reorder_rule_endpoint(
    rule_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_delete),
):
    delete_reorder_rule(db, company_id, rule_id)


# ── Lots & serials (NAP-186) ──────────────────────────────────────────────────
# Reads need `read` — an operator picking stock has to see which batch is which.
# Writes need `configure`: creating a batch out of band is warehouse setup, and
# the everyday path creates lots implicitly by naming one on a receipt line.


@router.get("/lots", response_model=Page[LotResponse])
def list_lots_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, description="Lot, reference or product"),
    product_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(
        default=None, description="Only batches actually on this shelf"
    ),
    in_stock_only: bool = Query(default=False),
    expiring_within_days: int | None = Query(
        default=None,
        description="Force one window: only batches expiring within this many days",
    ),
    expiring_only: bool = Query(
        default=False,
        description=(
            "Only batches nearing expiry, each against its own product "
            "category's horizon — the same set the overview card and the "
            "digest email show. Ignored when expiring_within_days is given."
        ),
    ),
    _=Depends(require_inventory_read),
):
    """Every lot with its current on-hand, soonest to expire first.

    On-hand is read now, not stored — it changes on every movement.
    """
    return paginate_query(
        db,
        lots_query(
            db,
            company_id,
            q=q,
            product_id=product_id,
            location_id=location_id,
            in_stock_only=in_stock_only,
            expiring_within_days=expiring_within_days,
            expiring_only=expiring_only,
        ),
        transformer=lot_rows(db),
    )


# Ahead of `/lots/{lot_id}`, so "summary" is never read as a lot id.
@router.get(
    "/lots/summary",
    response_model=LotSummary,
    summary="How many batches the register's filter matches, and how many expired",
)
def lots_summary_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None, description="Lot, reference or product"),
    product_id: UUID | None = Query(default=None),
    location_id: UUID | None = Query(default=None),
    in_stock_only: bool = Query(default=False),
    expiring_within_days: int | None = Query(default=None),
    expiring_only: bool = Query(default=False),
    _=Depends(require_inventory_read),
):
    """For the register's header, which speaks for every page at once."""
    return lots_summary(
        db,
        company_id,
        q=q,
        product_id=product_id,
        location_id=location_id,
        in_stock_only=in_stock_only,
        expiring_within_days=expiring_within_days,
        expiring_only=expiring_only,
    )


@router.post("/lots", response_model=LotResponse, status_code=status.HTTP_201_CREATED)
def create_lot_endpoint(
    data: LotCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    """Create a batch up front. Receiving one by name creates it too."""
    return create_lot(db, company_id, data)


@router.get("/lots/{lot_id}", response_model=LotResponse)
def get_lot_endpoint(
    lot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_lot(db, company_id, lot_id)


@router.get(
    "/lots/{lot_id}/traceability",
    response_model=list[LotTraceabilityRow],
    summary="Everywhere this batch has been",
)
def lot_traceability_endpoint(
    lot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """Oldest first, unlike the rest of the module's history screens.

    This exists to answer "which customers got batch 4471?", which reads
    forwards through time.
    """
    return lot_traceability(db, company_id, lot_id)


@router.patch("/lots/{lot_id}", response_model=LotResponse)
def update_lot_endpoint(
    lot_id: UUID,
    data: LotUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    """Expiry and reference only — the number and product are fixed."""
    return update_lot(db, company_id, lot_id, data)


@router.delete("/lots/{lot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lot_endpoint(
    lot_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_delete),
):
    delete_lot(db, company_id, lot_id)


# ── Scanning (NAP-187) ────────────────────────────────────────────────────────
# `read` only: a scan identifies something, it never writes. What the caller
# does next goes through the ordinary endpoints, so every rule already written
# still applies.


@router.get("/scan", response_model=ScanResult, summary="Resolve a scanned code")
def scan_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    code: str = Query(description="Exactly what the scanner typed"),
    _=Depends(require_inventory_read),
):
    """Product barcode, internal reference, lot number, or location.

    Exact match only, tried in that order. A barcode is unique per tenant
    rather than globally, so this is company-scoped — an unscoped lookup would
    happily return another tenant's product.
    """
    return resolve_scan(db, company_id, code)


# ── Goods in transit (NAP-188) ────────────────────────────────────────────────
# Two-step internal transfers only. A one-step type still uses Validate; asking
# for Send on one is a 409 that says so.
#
# All four need `update` — moving goods is day-to-day operations, the same tier
# as validating a transfer.


@router.post(
    "/internal-transfers/{picking_id}/send",
    response_model=StockPickingResponse,
    summary="Send — the goods leave the shelf",
)
def send_transfer_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Moves stock from the source shelf into the shared in-transit location.

    The destination is untouched, and total on hand is unchanged — the goods are
    still ours, just on the van.
    """
    return _picking_response(
        send_transfer(db, company_id, picking_id, acting_user_id=user.user_id)
    )


@router.post(
    "/internal-transfers/{picking_id}/receive",
    response_model=StockPickingResponse,
    summary="Receive — the goods arrive",
)
def receive_transfer_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Moves stock out of transit onto the destination shelf."""
    return _picking_response(
        receive_transfer(db, company_id, picking_id, acting_user_id=user.user_id)
    )


@router.post(
    "/internal-transfers/{picking_id}/undo-send",
    response_model=StockPickingResponse,
    summary="Undo send — put it back on the source shelf",
)
def undo_send_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Refused once anything has been received — undo the receipt first.

    Writes a reversing movement rather than erasing the original, so the
    history reads "sent, un-sent" rather than pretending it never happened.
    """
    return _picking_response(
        undo_send(db, company_id, picking_id, acting_user_id=user.user_id)
    )


@router.post(
    "/internal-transfers/{picking_id}/undo-receive",
    response_model=StockPickingResponse,
    summary="Undo receive — put it back on the van",
)
def undo_receive_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Works on a completed transfer — "wrong pallet booked in" happens after
    the document has closed, which is the case this exists for."""
    return _picking_response(
        undo_receive(db, company_id, picking_id, acting_user_id=user.user_id)
    )


# ── Reservations (NAP-189) ────────────────────────────────────────────────────
# Deliveries only. An internal transfer also draws on a real shelf, but the
# contention that matters is promising the same goods to two customers — and a
# two-step transfer already parks its stock somewhere visible while it travels.
#
# `update`, the same tier as validating: holding stock is operations work.


def _reservation_response(result) -> ReservationResponse:
    picking, shortfall = result
    return ReservationResponse(
        picking=_picking_response(picking),
        shortfall=shortfall,
        fully_reserved=not shortfall,
    )


@router.post(
    "/deliveries/{picking_id}/confirm",
    response_model=ReservationResponse,
    summary="Confirm — hold the stock for this delivery",
)
def confirm_delivery_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    """Holds what is available and reports what is short.

    A partial hold is a real answer, not a failure: six of the ten are here, so
    six are held and the shortfall says what is missing. Refusing the whole
    delivery because one line is short would be worse.
    """
    return _reservation_response(confirm_picking(db, company_id, picking_id))


@router.post(
    "/deliveries/{picking_id}/check-availability",
    response_model=ReservationResponse,
    summary="Try again for whatever could not be held",
)
def check_availability_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    """Safe to press repeatedly — it releases before it takes, so it converges
    on what is currently available rather than accumulating."""
    return _reservation_response(check_availability(db, company_id, picking_id))


@router.post(
    "/deliveries/{picking_id}/unreserve",
    response_model=StockPickingResponse,
    summary="Let the stock go without cancelling",
)
def unreserve_delivery_endpoint(
    picking_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_update),
):
    """For when something more urgent needs the goods. The delivery drops back
    to draft — a confirmed one holding nothing would claim a promise it is not
    keeping."""
    return _picking_response(unreserve_picking(db, company_id, picking_id))


# ── Locations ─────────────────────────────────────────────────────────────────


@router.get("/locations", response_model=Page[StockLocationResponse])
def list_locations_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(default=None),
    usage: LocationUsage | None = Query(default=None),
    include_shared: bool = Query(default=True),
    storage_only: bool = Query(
        default=False,
        description="Only locations stock is kept in: no shared virtuals and "
        "no seeded view root — what the Locations screen lists",
    ),
    _=Depends(require_inventory_read),
):
    return paginate_query(
        db,
        locations_query(
            company_id,
            q=q,
            usage=usage,
            include_shared=include_shared,
            storage_only=storage_only,
        ),
        transformer=location_rows,
    )


@router.get("/locations/{loc_id}", response_model=StockLocationResponse)
def get_location_endpoint(
    loc_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_location(db, company_id, loc_id)


@router.post(
    "/locations",
    response_model=StockLocationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_location_endpoint(
    data: StockLocationCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return create_location(db, company_id, data)


@router.patch("/locations/{loc_id}", response_model=StockLocationResponse)
def update_location_endpoint(
    loc_id: UUID,
    data: StockLocationUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return update_location(db, company_id, loc_id, data)


@router.delete("/locations/{loc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_location_endpoint(
    loc_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_delete),
):
    delete_location(db, company_id, loc_id)


# ── Stock quants (Physical Inventory) ─────────────────────────────────────────
# Read-only: quantities change through receipts, deliveries and adjustments,
# never by writing a quant directly (NAP-133/134/135).


@router.get("/quants", response_model=Page[StockQuantResponse])
def list_quants_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(
        default=None, description="Product name, internal reference, location or batch"
    ),
    location_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    _=Depends(require_inventory_read),
):
    """One page of Physical Inventory, ordered by location, paged in SQL."""
    return paginate_query(
        db,
        quants_query(company_id, q=q, location_id=location_id, product_id=product_id),
        transformer=quant_rows,
    )


# Both registered ahead of the `/quants/{quant_id}/…` routes, so neither word
# is ever read as a quant id.
@router.get(
    "/quants/summary",
    response_model=StockQuantSummary,
    summary="Totals for every Physical Inventory row the filter matches",
)
def quant_summary_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(
        default=None, description="Product name, internal reference, location or batch"
    ),
    location_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    _=Depends(require_inventory_read),
):
    return quant_summary(
        db, company_id, q=q, location_id=location_id, product_id=product_id
    )


@router.get(
    "/quants/groups",
    response_model=Page[StockQuantGroup],
    summary="Physical Inventory grouped by product or location, a page of groups",
)
def quant_groups_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    by: QuantGrouping = Query(...),
    q: str | None = Query(
        default=None, description="Product name, internal reference, location or batch"
    ),
    location_id: UUID | None = Query(default=None),
    product_id: UUID | None = Query(default=None),
    _=Depends(require_inventory_read),
):
    """Paged by group, so each subtotal covers its whole group."""
    groups, fill = quant_groups_query(
        db, company_id, by, q=q, location_id=location_id, product_id=product_id
    )
    return paginate_query(db, groups, transformer=fill)


# Registered ahead of `/quants/{quant_id}/adjust` on purpose: "adjust" would
# otherwise be matched as a quant_id by the parameterised route above it and
# fail as a malformed UUID.
@router.get(
    "/quants/{quant_id}/reservations",
    response_model=list[ReservationHolder],
    summary="Which documents are holding this position",
)
def quant_reservations_endpoint(
    quant_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """A quant's reserved figure is a total with no story attached — the shelf
    says 140 held and nobody can ask by whom. This answers that.

    Read-only, so `read` is enough: someone deciding whether a promise can be
    broken needs to see who made it, whether or not they may break it.
    """
    from .reservations import holders_of

    return holders_of(db, company_id, quant_id)


@router.post("/quants/adjust", response_model=QuantAdjustResponse)
def count_stock_endpoint(
    data: QuantCountRequest,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Count a product in at a shelf, whether or not it holds any today.

    The quant-id route below can only correct a row that exists, and a row is
    deleted the moment it reaches zero — so finding stock the system calls
    absent had no honest path before this (NAP-182). Same movement, same
    journal entry, same rules; only the way the position is named differs.
    """
    quant, delta = count_stock_at(
        db,
        company_id,
        data.product_id,
        data.location_id,
        data.counted_quantity,
        lot_id=data.lot_id,
        acting_user_id=user.user_id,
    )
    return QuantAdjustResponse(
        quant=build_quant_response(quant) if quant is not None else None,
        delta=delta,
    )


@router.post("/quants/{quant_id}/adjust", response_model=QuantAdjustResponse)
def adjust_quant_endpoint(
    quant_id: UUID,
    data: QuantAdjustRequest,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Correct on-hand to what was actually counted.

    The difference is booked against the inventory-adjustment location, so a
    write-off leaves a trail rather than stock quietly evaporating.
    """
    quant, delta = adjust_quant(
        db,
        company_id,
        quant_id,
        data.counted_quantity,
        acting_user_id=user.user_id,
    )
    return QuantAdjustResponse(
        quant=build_quant_response(quant) if quant is not None else None,
        delta=delta,
    )


@router.post("/quants/{quant_id}/relocate", response_model=QuantRelocateResponse)
def relocate_quant_endpoint(
    quant_id: UUID,
    data: QuantRelocateRequest,
    db: DbSession,
    company_id: CurrentCompany,
    user=Depends(require_inventory_update),
):
    """Carry stock to another internal location. Omit quantity to move it all."""
    source, destination, moved = relocate_quant(
        db,
        company_id,
        quant_id,
        data.location_dest_id,
        data.quantity,
        acting_user_id=user.user_id,
    )
    return QuantRelocateResponse(
        source_quant=build_quant_response(source) if source is not None else None,
        destination_quant=(
            build_quant_response(destination) if destination is not None else None
        ),
        quantity=moved,
    )


# ── Transfers: receipts, deliveries & internal ────────────────────────────────
# One set of handlers, mounted three times. All three are the same document with
# different ends: a receipt comes in from Vendors, a delivery goes out to
# Customers, an internal transfer runs between two of our own shelves. The only
# thing that varies is the picking type code bound at registration
# (NAP-133/NAP-135).
#
# Operating a transfer is create/update work, not warehouse configuration — an
# Inventory User can receive and ship without being able to reshape locations.


def _register_picking_routes(prefix: str, code: PickingTypeCode, noun: str) -> None:
    @router.get(
        f"/{prefix}",
        response_model=Page[StockPickingListItem],
        name=f"list_{prefix}",
        summary=f"List {noun}s",
    )
    def list_endpoint(
        db: DbSession,
        company_id: CurrentCompany,
        state: list[PickingState] | None = Query(
            default=None,
            description="Repeatable — `?state=draft&state=confirmed` for open work",
        ),
        partner_id: UUID | None = Query(default=None),
        picking_type_id: UUID | None = Query(default=None),
        q: str | None = Query(
            default=None, description="Reference, source document or partner name"
        ),
        view: TransferView | None = Query(
            default=None,
            description="What an Overview card links through to: open, late or "
            "backorders — all of them open work only",
        ),
        _=Depends(require_inventory_read),
    ):
        """One page of the board, filtered and paged in the database.

        Every filter the board offers is applied here rather than to the page
        already loaded, so page 3 of "Late" is the third page of late transfers
        and not the late ones that happen to sit on page 3.
        """
        return paginate_query(
            db,
            pickings_query(
                company_id,
                code,
                states=state,
                partner_id=partner_id,
                picking_type_id=picking_type_id,
                q=q,
                view=view,
            ),
            transformer=picking_list_items,
        )

    @router.get(
        f"/{prefix}/{{picking_id}}",
        response_model=StockPickingResponse,
        name=f"get_{prefix}",
        summary=f"Get a {noun}",
    )
    def get_endpoint(
        picking_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_read),
    ):
        return get_picking(db, company_id, picking_id, code)

    @router.post(
        f"/{prefix}",
        response_model=StockPickingResponse,
        status_code=status.HTTP_201_CREATED,
        name=f"create_{prefix}",
        summary=f"Create a {noun}",
    )
    def create_endpoint(
        data: StockPickingCreate,
        db: DbSession,
        company_id: CurrentCompany,
        user=Depends(require_inventory_create),
    ):
        # Responsible defaults to whoever is creating the transfer, so the
        # dependency's return value is used here rather than discarded.
        return create_picking(db, company_id, data, code, created_by=user.user_id)

    @router.patch(
        f"/{prefix}/{{picking_id}}",
        response_model=StockPickingResponse,
        name=f"update_{prefix}",
        summary=f"Update a {noun}",
    )
    def update_endpoint(
        picking_id: UUID,
        data: StockPickingUpdate,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        return update_picking(db, company_id, picking_id, data, code)

    @router.delete(
        f"/{prefix}/{{picking_id}}",
        status_code=status.HTTP_204_NO_CONTENT,
        name=f"delete_{prefix}",
        summary=f"Delete a draft {noun}",
    )
    def delete_endpoint(
        picking_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_delete),
    ):
        delete_picking(db, company_id, picking_id, code)

    @router.post(
        f"/{prefix}/{{picking_id}}/origin-document",
        response_model=StockPickingResponse,
        name=f"attach_{prefix}_origin_document",
        summary=f"Attach the source document to a {noun}",
    )
    def attach_origin_document_endpoint(
        picking_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        file: UploadFile,
        _=Depends(require_inventory_update),
    ):
        """The source document as a file rather than a typed reference.

        PDF, JPEG or PNG, up to 5 MB, checked by magic bytes rather than by the
        name the browser sent. Uploading a second one replaces the first.
        """
        return attach_origin_document(db, company_id, picking_id, code, file)

    @router.delete(
        f"/{prefix}/{{picking_id}}/origin-document",
        response_model=StockPickingResponse,
        name=f"remove_{prefix}_origin_document",
        summary=f"Remove the source document from a {noun}",
    )
    def remove_origin_document_endpoint(
        picking_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        return remove_origin_document(db, company_id, picking_id, code)

    @router.post(
        f"/{prefix}/{{picking_id}}/moves",
        response_model=StockPickingResponse,
        status_code=status.HTTP_201_CREATED,
        name=f"add_{prefix}_move",
        summary=f"Add a product to a {noun}",
    )
    def add_move_endpoint(
        picking_id: UUID,
        data: StockMoveCreate,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        return add_picking_move(db, company_id, picking_id, data, code)

    @router.delete(
        f"/{prefix}/{{picking_id}}/moves/{{move_id}}",
        response_model=StockPickingResponse,
        name=f"delete_{prefix}_move",
        summary=f"Remove a product from a {noun}",
    )
    def delete_move_endpoint(
        picking_id: UUID,
        move_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        return delete_picking_move(db, company_id, picking_id, move_id, code)

    @router.patch(
        f"/{prefix}/{{picking_id}}/moves/{{move_id}}",
        response_model=StockPickingResponse,
        name=f"update_{prefix}_move",
        summary=f"Change how much a {noun} asks for",
    )
    def update_move_endpoint(
        picking_id: UUID,
        move_id: UUID,
        data: StockMoveUpdate,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        """Edit demand — what was ordered, as opposed to what turned up.

        The done figure follows while it is still the untouched prefill, and is
        left alone once the operator has set it to something of their own.
        """
        return update_picking_move(db, company_id, picking_id, move_id, data, code)

    @router.patch(
        f"/{prefix}/{{picking_id}}/lines/{{line_id}}",
        response_model=StockPickingResponse,
        name=f"update_{prefix}_line",
        summary=f"Edit a {noun} operation line",
    )
    def update_line_endpoint(
        picking_id: UUID,
        line_id: UUID,
        data: StockMoveLineUpdate,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        return update_move_line(db, company_id, picking_id, line_id, data, code)

    @router.post(
        f"/{prefix}/{{picking_id}}/moves/{{move_id}}/lines",
        response_model=StockPickingResponse,
        status_code=status.HTTP_201_CREATED,
        name=f"add_{prefix}_line",
        summary=f"Split a {noun} line across batches",
    )
    def add_line_endpoint(
        picking_id: UUID,
        move_id: UUID,
        data: StockMoveLineCreate,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        """Give a move another line, so one product can move as several batches.

        `lot_name` creates the batch if it is new — that is how a batch first
        enters on a receipt.
        """
        return add_move_line(db, company_id, picking_id, move_id, data, code)

    @router.delete(
        f"/{prefix}/{{picking_id}}/lines/{{line_id}}",
        response_model=StockPickingResponse,
        name=f"delete_{prefix}_line",
        summary=f"Remove one batch line from a {noun}",
    )
    def delete_line_endpoint(
        picking_id: UUID,
        line_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        return delete_move_line(db, company_id, picking_id, line_id, code)

    @router.post(
        f"/{prefix}/{{picking_id}}/return",
        response_model=StockPickingResponse,
        status_code=status.HTTP_201_CREATED,
        name=f"return_{prefix}",
        summary=f"Return a validated {noun}",
    )
    def return_endpoint(
        picking_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        user=Depends(require_inventory_create),
    ):
        """Open a draft that sends this transfer's goods back the way they came.

        The ends are swapped from the original, so the goods go back where they
        came from rather than to whatever the operation type defaults to now.
        Quantities default to what actually moved, less anything already
        returned. It is an ordinary draft — validating it moves stock and posts
        by the usual rules for its direction.
        """
        return create_return(db, company_id, picking_id, code, created_by=user.user_id)

    @router.post(
        f"/{prefix}/{{picking_id}}/cancel",
        response_model=StockPickingResponse,
        name=f"cancel_{prefix}",
        summary=f"Cancel a {noun}",
    )
    def cancel_endpoint(
        picking_id: UUID,
        db: DbSession,
        company_id: CurrentCompany,
        _=Depends(require_inventory_update),
    ):
        """Abandon the transfer, keeping the document and its reference.

        Refused once validated — stock has moved, so the way back is a return,
        not a cancellation.
        """
        return cancel_picking(db, company_id, picking_id, code)

    @router.post(
        f"/{prefix}/{{picking_id}}/validate",
        response_model=ValidateResponse,
        name=f"validate_{prefix}",
        summary=f"Validate a {noun}",
    )
    def validate_endpoint(
        picking_id: UUID,
        data: ValidateRequest,
        db: DbSession,
        company_id: CurrentCompany,
        user=Depends(require_inventory_update),
    ):
        """Complete the transfer.

        Returns ``status="backorder_required"`` (committing nothing) when
        something is short and the caller hasn't said what to do about it yet;
        re-send with an explicit ``create_backorder`` to finish.
        """
        return validate_picking(
            db, company_id, picking_id, data, code, acting_user_id=user.user_id
        )


_register_picking_routes("receipts", PickingTypeCode.incoming, "receipt")
_register_picking_routes("deliveries", PickingTypeCode.outgoing, "delivery")
_register_picking_routes(
    "internal-transfers", PickingTypeCode.internal, "internal transfer"
)


# ── Warehouses + operation types (NAP-142) ────────────────────────────────────
# The seed still gives every new company a warehouse, the way Odoo's `stock`
# does. What changed is that it is no longer the only way to get one: writes
# are gated on `configure`, reads on `read`, same as everywhere else.


@router.get("/warehouses", response_model=Page[StockWarehouseResponse])
def list_warehouses_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return paginate(list_warehouses(db, company_id))


@router.get("/warehouses/{warehouse_id}", response_model=StockWarehouseResponse)
def get_warehouse_endpoint(
    warehouse_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return get_warehouse(db, company_id, warehouse_id)


@router.post(
    "/warehouses",
    response_model=StockWarehouseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a warehouse and scaffold its structure",
)
def create_warehouse_endpoint(
    data: StockWarehouseCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    """Creates the warehouse plus its view/Stock/Input locations and its
    incoming and outgoing operation types, wired to the shared Vendors and
    Customers locations. Everything it makes is editable afterwards."""
    return create_warehouse(db, company_id, data)


@router.patch("/warehouses/{warehouse_id}", response_model=StockWarehouseResponse)
def update_warehouse_endpoint(
    warehouse_id: UUID,
    data: StockWarehouseUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return update_warehouse(db, company_id, warehouse_id, data)


@router.delete("/warehouses/{warehouse_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_warehouse_endpoint(
    warehouse_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_delete),
):
    """Refused while the warehouse holds stock or has transfers against it."""
    delete_warehouse(db, company_id, warehouse_id)


@router.get(
    "/overview",
    response_model=list[OperationTypeOverview],
    summary="Per-operation-type workload for the Inventory Overview",
)
def operation_type_overview_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    """One card per operation type: open, late and backordered counts.

    `read`, not `configure` — this is the landing page every operator sees, and
    it reports on transfers they already run. Not paginated: the row count is
    the tenant's operation-type count, which is single digits.
    """
    return operation_type_overview(db, company_id)


@router.get("/picking-types", response_model=Page[StockPickingTypeResponse])
def list_picking_types_endpoint(
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return paginate(
        [_picking_type_response(row) for row in list_picking_types(db, company_id)]
    )


@router.get("/picking-types/{type_id}", response_model=StockPickingTypeResponse)
def get_picking_type_endpoint(
    type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_read),
):
    return _picking_type_response(get_picking_type(db, company_id, type_id))


@router.post(
    "/picking-types",
    response_model=StockPickingTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_picking_type_endpoint(
    data: StockPickingTypeCreate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return _picking_type_response(create_picking_type(db, company_id, data))


@router.patch("/picking-types/{type_id}", response_model=StockPickingTypeResponse)
def update_picking_type_endpoint(
    type_id: UUID,
    data: StockPickingTypeUpdate,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_configure),
):
    return _picking_type_response(update_picking_type(db, company_id, type_id, data))


@router.delete("/picking-types/{type_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_picking_type_endpoint(
    type_id: UUID,
    db: DbSession,
    company_id: CurrentCompany,
    _=Depends(require_inventory_delete),
):
    delete_picking_type(db, company_id, type_id)


def _picking_type_response(row) -> StockPickingTypeResponse:
    """Resolves the warehouse name so the list doesn't need a second round trip."""
    return StockPickingTypeResponse(
        id=row.id,
        name=row.name,
        code=row.code,
        sequence=row.sequence,
        sequence_code=row.sequence_code,
        sequence_number=row.sequence_number,
        # Omitted here as well as in the two services, so the field fell back to
        # its schema default and the API reported one-step whatever was stored.
        two_step=row.two_step,
        warehouse_id=row.warehouse_id,
        warehouse_name=row.warehouse.name if row.warehouse else None,
        default_location_src_id=row.default_location_src_id,
        default_location_dest_id=row.default_location_dest_id,
    )
