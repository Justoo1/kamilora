"""Product Moves — the stock move-line history report (NAP-171).

Odoo's ``Reporting → Product Moves`` is a read-only list over ``stock.move.line``
(``_odoo-modules/stock/views/stock_move_line_views.xml``, ``stock_move_line_action``):
date, reference, product, source, destination, quantity done, state. This is that
report, minus the two columns we hold no data for — lots and per-line UoM.

**Reported on the LINE, not the move.** A move is demand ("5 of these"); a line is
what actually happened and where it landed, which is what ``qty_done`` means. An
auditor asking "what moved" wants the line, and it is the only number that ties
back to on-hand.

**Adjustments and relocations are in here too.** They hang off no picking
(NAP-134), so they have no reference of their own and the report names them by
their ``origin_kind`` instead. Leaving them out would give a movement history
that does not reconcile with the shelves.

**The report derives its own date.** Odoo's ``stock.move.line`` has a ``date``
column; ours does not. So Date means: the picking's ``date_done`` once the
transfer has been validated, otherwise when the line was recorded.
``_date_expr`` and ``_row_date`` are the SQL and Python halves of that one rule —
the first orders and filters, the second is what a row displays — and they have
to stay in step.

**Paginated in the database, unlike every other list in this module.** The rest
call ``paginate(list)`` over a fully materialised query, which is fine for
locations or operation types because those are bounded by how big a warehouse
is. A movement history is not bounded by anything except how long the tenant has
been trading, so this one pages with LIMIT/OFFSET and pushes every filter down
to SQL.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Select, desc, func, or_, select
from sqlalchemy.orm import joinedload

from .models import (
    LocationUsage,
    MoveOriginKind,
    PickingState,
    StockMove,
    StockMoveLine,
    StockPicking,
)

# What to call a movement that has no transfer document behind it. Mapped rather
# than derived so a third origin kind cannot silently inherit another's label —
# the NAP-160 lesson.
ORIGIN_LABELS = {
    MoveOriginKind.adjustment: "Adjustment",
    MoveOriginKind.relocation: "Relocation",
}

# The locations that stand for somebody outside the warehouse. A row reading
# "Vendors → WH/Stock" says nothing a reader can act on; the name of who it
# came from or went to does.
_PARTNER_SIDES = {LocationUsage.supplier, LocationUsage.customer}


def _party(line: StockMoveLine, location) -> str | None:
    """Who a side of the movement actually is, when it is not one of our shelves.

    The transfer's partner on a vendor or customer side; the study or room on a
    consumption side (the number when the study has one, as everywhere else
    stock names a study). None on our own locations, and when the transfer
    named nobody — the location label then stands on its own.
    """
    if location is None:
        return None
    move = line.move
    if move is None:
        return None
    if location.usage in _PARTNER_SIDES:
        picking = move.picking
        partner = picking.partner if picking is not None else None
        return partner.name if partner is not None else None
    if location.usage == LocationUsage.consumption:
        if move.study is not None:
            return move.study.study_number or move.study.title
        if move.room is not None:
            return move.room.name
    return None


def _date_expr():
    """The report's Date column, as SQL. Mirror of :func:`_row_date`."""
    return func.coalesce(StockPicking.date_done, StockMoveLine.created_at)


def _row_date(line: StockMoveLine) -> datetime | None:
    """The report's Date column, in Python. Mirror of :func:`_date_expr`."""
    picking = line.move.picking if line.move is not None else None
    if picking is not None and picking.date_done is not None:
        return picking.date_done
    return line.created_at


def _reference(line: StockMoveLine) -> str | None:
    """What names this movement: its transfer, or why it happened."""
    move = line.move
    if move is None:
        return None
    if move.picking is not None:
        return move.picking.name
    return ORIGIN_LABELS.get(move.origin_kind)


def moves_query(
    company_id: UUID,
    *,
    q: str | None = None,
    product_id: UUID | None = None,
    location_id: UUID | None = None,
    location_dest_id: UUID | None = None,
    picking_type_id: UUID | None = None,
    states: list[PickingState] | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Select:
    """Every movement the caller's tenant recorded, newest first.

    Scoped on the line's own ``company_id`` rather than its location's, for the
    same reason ``list_quants`` is: virtual locations are company-shared, so
    scoping through them would leak rows between tenants.

    The join to ``StockPicking`` is an OUTER join and must stay one — an
    adjustment line has no picking, and an inner join would quietly drop every
    stock correction from the history.
    """
    from api.v1.products.models import ProductTemplate, ProductVariant
    from api.v1.users.models import User

    stmt = (
        select(StockMoveLine)
        .join(StockMove, StockMove.id == StockMoveLine.move_id)
        .outerjoin(StockPicking, StockPicking.id == StockMove.picking_id)
        .where(StockMoveLine.company_id == company_id)
        .options(
            joinedload(StockMoveLine.move)
            .joinedload(StockMove.picking)
            .joinedload(StockPicking.picking_type),
            # Who each side is (partner, study, room) — loaded with the page for
            # the same one-round-trip reason as every other name here.
            joinedload(StockMoveLine.move)
            .joinedload(StockMove.picking)
            .joinedload(StockPicking.partner),
            joinedload(StockMoveLine.move).joinedload(StockMove.study),
            joinedload(StockMoveLine.move).joinedload(StockMove.room),
            # Done by (NAP-180). Eager-loaded with its profile for the same
            # reason every other name on this report is: a history table that
            # needed a second call per row to fill one column would be unusable.
            joinedload(StockMoveLine.move)
            .joinedload(StockMove.user)
            .joinedload(User.profile),
            joinedload(StockMoveLine.location),
            joinedload(StockMoveLine.location_dest),
            joinedload(StockMoveLine.product).joinedload(ProductVariant.template),
        )
    )

    if product_id is not None:
        stmt = stmt.where(StockMoveLine.product_id == product_id)
    # Source and destination narrow separately, the way Odoo's search view does
    # it. One combined "anything that touched this shelf" filter would read as
    # the same control but could not express "left Shelf A".
    if location_id is not None:
        stmt = stmt.where(StockMoveLine.location_id == location_id)
    if location_dest_id is not None:
        stmt = stmt.where(StockMoveLine.location_dest_id == location_dest_id)
    if picking_type_id is not None:
        stmt = stmt.where(StockPicking.picking_type_id == picking_type_id)
    if states:
        stmt = stmt.where(StockMove.state.in_(states))
    if date_from is not None:
        stmt = stmt.where(_date_expr() >= date_from)
    if date_to is not None:
        stmt = stmt.where(_date_expr() <= date_to)
    if q:
        like = f"%{q}%"
        stmt = (
            stmt.join(ProductVariant, StockMoveLine.product_id == ProductVariant.id)
            .join(ProductTemplate, ProductVariant.product_tmpl_id == ProductTemplate.id)
            .where(
                or_(
                    ProductTemplate.name.ilike(like),
                    ProductVariant.default_code.ilike(like),
                    StockPicking.name.ilike(like),
                )
            )
        )

    # Newest first, then a deterministic tiebreaker. Without the second key two
    # movements sharing a timestamp — every line on one validated transfer does
    # — could swap places between page 1 and page 2 and a row would be shown
    # twice or not at all.
    return stmt.order_by(desc(_date_expr()), StockMoveLine.id)


def build_move_rows(lines: list[StockMoveLine]) -> list[dict]:
    """Resolve one page of lines into display rows.

    Names are resolved here rather than left to the client so the report is one
    round trip: a history table whose product column needed a second call per
    row would be unusable.
    """
    from api.v1.products.services import _variant_display_name

    from .services import user_display_name

    rows = []
    for line in lines:
        move = line.move
        picking = move.picking if move is not None else None
        picking_type = picking.picking_type if picking is not None else None
        variant = line.product

        rows.append(
            {
                "id": line.id,
                "move_id": line.move_id,
                "date": _row_date(line),
                "reference": _reference(line),
                "picking_id": picking.id if picking is not None else None,
                "picking_type_id": picking.picking_type_id if picking else None,
                "picking_type_name": (
                    picking_type.name if picking_type is not None else None
                ),
                "picking_type_code": (
                    picking.picking_type_code if picking is not None else None
                ),
                "origin_kind": move.origin_kind if move is not None else None,
                "product_id": line.product_id,
                "product_name": _variant_display_name(variant.template, variant),
                "product_default_code": variant.default_code,
                "quantity": line.qty_done,
                "location_id": line.location_id,
                "location_name": (
                    line.location.complete_name if line.location is not None else None
                ),
                "location_dest_id": line.location_dest_id,
                "location_dest_name": (
                    line.location_dest.complete_name
                    if line.location_dest is not None
                    else None
                ),
                "location_party": _party(line, line.location),
                "location_dest_party": _party(line, line.location_dest),
                "state": move.state if move is not None else None,
                "user_id": move.user_id if move is not None else None,
                "user_name": (
                    user_display_name(move.user) if move is not None else None
                ),
                # Who is ANSWERABLE, as distinct from who acted. `user_id`
                # above is stamped at validate and is null on anything not yet
                # done — correct, but it left every draft and cancelled row
                # naming nobody, which is exactly when somebody needs chasing.
                #
                # Off the transfer, because that is where Responsible lives. An
                # adjustment or a relocation has no transfer and therefore no
                # responsible person: it happened or it did not.
                "responsible_id": picking.user_id if picking is not None else None,
                "responsible_name": (
                    user_display_name(picking.responsible)
                    if picking is not None
                    else None
                ),
                "lot_id": line.lot_id,
            }
        )
    return rows
