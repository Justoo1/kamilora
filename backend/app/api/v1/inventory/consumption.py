"""What stock was consumed for — a study, or a facility room (NAP-213).

A lab issues stock for two reasons the warehouse cares about: a study is using
it, or a room is. Both are the same question — *what consumed this* — and
neither is a place stock can be counted afterwards.

**They are attributions, not destinations.** The goods physically land on the
shared Consumption virtual location and are gone. `study_id` and `room_id` on
the move say why. Making a room a stock location instead would mean keeping two
hierarchies in step — facility's floor→room and the location tree — and would
put a room cupboard in front of FEFO and the reorder roll-up. A study is not a
place at all, so it was never a candidate.

**Issues ride on an ordinary outgoing picking.** Reservations, ledger posting
and the Deliveries board then work unchanged, because `_ours_count` keys on the
picking type and never looks at where the goods went. The one thing that does
care is `settlement.py`, which reads an outgoing move as stock awaiting a
customer invoice — so it excludes anything consumed. See the comment there.

**Consumed is where the goods went, not only what they were for (2026-10-19).**
Supply Ordering issues an item request from stock (supply_ordering/stock_link.py)
and most requests name no study: the lab's gloves are for nobody in particular.
Those lines go to the Consumption location with no attribution. `is_consumed`
is the one test — a study, a room, or the Consumption location — so valuation,
settlement and the screens agree that such a line was used up, not sold.

Inventory owns neither `sr_study` nor `facility_rooms`. It reads them, scoped
to the caller's company, and never writes to either.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

# What `_issued_for` calls an issue that names no study or room.
INTERNAL_USE = "Internal use"


def is_consumed(move) -> bool:
    """Is this line's stock used up rather than sold?

    True when it names a study or a room, or either end is the Consumption
    location — the issue lands there, and its return comes back from there.
    Reads the move's location relationships, so it works on any loaded
    `StockMove`."""
    if move.study_id or move.room_id:
        return True
    from .models import LocationUsage

    return any(
        end is not None and end.usage == LocationUsage.consumption
        for end in (move.location_dest, move.location)
    )


def _not_found(label: str) -> None:
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def assert_study_allowed(db: Session, company_id: UUID, study_id: UUID | None) -> None:
    """A study must exist in the caller's own company.

    404 rather than 403 for another tenant's study, matching
    ``_assert_partner_allowed``: from in here it does not exist.

    Deliberately no state check. A study that has finished can still be the
    honest answer to "what was this issued for" — backdating a consumption
    onto last month's work is ordinary, and refusing it would push people into
    tagging the wrong study rather than none.
    """
    if study_id is None:
        return

    from api.v1.study_radar.models import Study

    study = db.query(Study).filter_by(id=study_id, company_id=company_id).first()
    if study is None:
        _not_found("Study")


def assert_room_allowed(db: Session, company_id: UUID, room_id: UUID | None) -> None:
    """A room must exist in the caller's own company.

    No `is_active` check, for the reason above: a room taken out of service
    still explains stock that went to it while it was running.
    """
    if room_id is None:
        return

    from api.v1.facility.models import Room

    room = db.query(Room).filter_by(id=room_id, company_id=company_id).first()
    if room is None:
        _not_found("Room")


def assert_allowed(
    db: Session,
    company_id: UUID,
    *,
    study_id: UUID | None,
    room_id: UUID | None,
) -> None:
    """Both at once — the pair travels together everywhere it is used.

    Both may be set. A technician drawing reagent for study NAP-8841 in Room
    204 is answering two different questions, and a report on either one wants
    that row. Requiring a choice would throw away half the fact.
    """
    assert_study_allowed(db, company_id, study_id)
    assert_room_allowed(db, company_id, room_id)


def issued_on(
    db: Session, *, study_id: UUID | None = None, room_id: UUID | None = None
) -> str | None:
    """The reference of a transfer that issued stock to this study or room, or
    None when nothing ever has.

    Asked by Study Radar and Facility before they delete one. The link on the
    stock line is SET NULL on delete, so deleting a study or room that stock
    went to would leave the issue saying it was for nobody — and which study
    used what is exactly the record a GLP inspection asks for. Owned here so
    neither module has to know how a stock line names its study or room.
    """
    from .models import StockMove, StockPicking

    query = db.query(StockPicking.name).join(
        StockMove, StockMove.picking_id == StockPicking.id
    )
    if study_id is not None:
        query = query.filter(StockMove.study_id == study_id)
    elif room_id is not None:
        query = query.filter(StockMove.room_id == room_id)
    else:
        return None
    row = query.order_by(StockPicking.name).first()
    return row[0] if row is not None else None


def consumption_location(db: Session):
    """The shared virtual endpoint stock is issued to.

    Seeded by ``seed.py`` at startup rather than by a migration — PostgreSQL
    will not let a newly added enum value be used in the transaction that added
    it. Returns None if seeding has not run, and the caller reports that rather
    than creating one on the fly: a second Consumption location would split the
    history in two.
    """
    from .models import LocationUsage, StockLocation

    return (
        db.query(StockLocation)
        .filter(
            StockLocation.company_id.is_(None),
            StockLocation.usage == LocationUsage.consumption,
        )
        .first()
    )


def list_studies(db: Session, company_id: UUID) -> list[dict]:
    """Studies this company can issue stock to, newest first.

    Lives here rather than being fetched from study_radar's own API so a
    warehouse operator does not need ``study_radar:read`` to name the study
    they are issuing for. Returns the two fields a picker needs and nothing
    else — this is not a window onto the study record.
    """
    from api.v1.study_radar.models import Study

    rows = (
        db.query(Study)
        .filter(Study.company_id == company_id)
        .order_by(Study.created_at.desc())
        .all()
    )
    return [
        {
            "id": s.id,
            "study_number": s.study_number,
            "title": s.title,
            "state": s.state.value if s.state is not None else None,
        }
        for s in rows
    ]


def list_rooms(db: Session, company_id: UUID) -> list[dict]:
    """Rooms this company can issue stock to.

    Same reasoning as ``list_studies`` — the picker should not drag facility's
    permissions into the Deliveries screen.
    """
    from api.v1.facility.models import Room

    rows = (
        db.query(Room)
        .filter(Room.company_id == company_id)
        .order_by(Room.name.asc())
        .all()
    )
    return [{"id": r.id, "name": r.name, "is_active": r.is_active} for r in rows]


def reserved_for(db: Session, company_id: UUID) -> list[dict]:
    """What is being held for each study and room, and not yet consumed.

    The other direction from ``holders_of``. That one starts at a shelf and
    asks who is holding it; this starts at a study and asks what is waiting
    for it — which is the question somebody planning work actually has.

    **Confirm reserves, validate consumes** (see ``reservations.py``). So an
    issue sitting in ``confirmed`` is stock spoken for and still on the shelf,
    and that is exactly what this reports. A validated one has gone and belongs
    in the consumption history instead; a draft one has reserved nothing yet
    and is a plan, not a promise.

    ``reserved_qty > 0`` is what actually selects those rows — a draft holds
    nothing and validation releases the hold to zero, so both fall out on that
    predicate alone. The state filter beside it is the same fact said twice.
    It stays because it makes the intent legible and because it is the line
    somebody will read to learn WHICH state reserves, but it is not load
    bearing, and no test can prove it is by removing it.

    Driven by each line's stored ``reserved_qty`` rather than the move's
    demand, so it reports what is actually held. A partial reservation — six of
    ten on the shelf — shows six, which is the honest figure and the one the
    release path would give back.
    """
    from api.v1.products.services import _variant_display_name

    from .models import PickingState, StockMove, StockMoveLine, StockPicking

    rows = (
        db.query(StockMoveLine, StockMove)
        .join(StockMove, StockMove.id == StockMoveLine.move_id)
        .join(StockPicking, StockPicking.id == StockMoveLine.picking_id)
        .filter(
            StockMoveLine.company_id == company_id,
            StockMoveLine.reserved_qty > 0,
            StockPicking.state == PickingState.confirmed,
            (StockMove.study_id.isnot(None)) | (StockMove.room_id.isnot(None)),
        )
        .all()
    )

    # Keyed on the pair, not on either alone: the same product held for one
    # study in two rooms is two answers, and collapsing them would invent a
    # total nobody asked for.
    merged: dict[tuple, dict] = {}
    for line, move in rows:
        key = (move.study_id, move.room_id, move.product_id)
        variant = move.product
        entry = merged.setdefault(
            key,
            {
                "study_id": move.study_id,
                "study_label": (
                    (move.study.study_number or move.study.title)
                    if move.study is not None
                    else None
                ),
                "room_id": move.room_id,
                "room_label": move.room.name if move.room is not None else None,
                "product_id": move.product_id,
                "product_name": (
                    _variant_display_name(variant.template, variant)
                    if variant is not None
                    else None
                ),
                "quantity": Decimal("0"),
            },
        )
        entry["quantity"] += line.reserved_qty or Decimal("0")

    return sorted(
        merged.values(),
        key=lambda r: (
            r["study_label"] or "",
            r["room_label"] or "",
            r["product_name"] or "",
        ),
    )
