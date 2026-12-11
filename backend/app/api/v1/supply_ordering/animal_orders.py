"""Animal orders: Odoo's `study.animal_order`, raised and worked in Kamilora.

The flow, as in Odoo (`study_animal_ordering.py`, the study form's Animal Order
tab, the "Animal Request" report):

1. Whoever raises the order gives the study director's part: study, director,
   species, strain, male/female counts with characteristics, duration, date
   needed, release date, study start. It reads "Submitted by Study Director".
2. An Animal Orderer raises the item request behind it (quantity = males +
   females, "create the PO on approval" on, as Odoo's form context set it) and
   fills the request number, room and scheduled arrival. From here the order's
   status follows that request: Pending Management Approval while it awaits
   approval, then Approved, On RFQ, Ordered, Delivered or Rejected.
3. Anyone prints the Animal Request form.

Who may change what, which Odoo left to every internal user:

* The director's part: the person who raised it, the study's director named on
  it, or an Animal Orderer, and only until the item request exists. From then
  the request carries the quantity and date, and the approver approved those.
* The Animal Orderer's part (request number, room, scheduled arrival):
  `animal_order`, at any time, since arrival dates firm up late.
* Delete: `delete` (Managers), and only before the item request exists.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from sqlalchemy import String, case, cast, func, literal, or_
from sqlalchemy.orm import Query, Session, aliased

from api.v1.company.models import Company
from api.v1.facility.models import Room
from api.v1.study_radar.models import ReferenceValue, SpeciesStrain, Study
from api.v1.users.models import User
from core.db import safe_commit
from core.report_engine import fetch_logo_as_base64

from .models import AnimalOrder, ItemRequest, ItemRequestState
from .schemas import (
    AnimalOrderCreate,
    AnimalOrderItemRequestCreate,
    AnimalOrderResponse,
    AnimalOrderUpdate,
    ItemRequestCreate,
    ProductSuggestion,
)
from .services import (
    ActorPerms,
    _guard_date_needed,
    _product_name,
    _resolve_study,
    _user_name,
    follow_own_request,
    new_item_request,
)

# Odoo's statuses, in its kanban's column order (`state` keys and the status
# labels of supply_ordering_data.xml). The board shows every column, empty
# ones included, as Odoo's did.
ANIMAL_ORDER_STATES: list[tuple[str, str]] = [
    ("submitted", "Submitted by Study Director"),
    ("pending_approval", "Pending Management Approval"),
    ("approved", "Approved"),
    ("on_rfq", "On RFQ"),
    ("ordered", "Ordered"),
    ("delivered", "Delivered / Closed"),
    ("rejected", "Rejected / Closed"),
]
STATUS_LABELS = dict(ANIMAL_ORDER_STATES)

# Odoo's `_compute_status`: no request → submitted; the request's own state
# otherwise, with "submitted" read as awaiting approval and "on_po" as On RFQ.
_FROM_REQUEST = {
    ItemRequestState.submitted: "pending_approval",
    ItemRequestState.approved: "approved",
    ItemRequestState.on_po: "on_rfq",
    ItemRequestState.ordered: "ordered",
    # An animal order's request never takes from stock (stock_link.eligible);
    # mapped all the same, so no state can ever fall through to a raw key.
    ItemRequestState.to_issue: "ordered",
    ItemRequestState.delivered: "delivered",
    ItemRequestState.rejected: "rejected",
}

_MAX_TAGS = 20


def status_of(order: AnimalOrder) -> str:
    if order.item_request is None:
        return "submitted"
    return _FROM_REQUEST[order.item_request.state]


def _status_sql():
    """The same mapping in SQL, for the board's columns and counts."""
    return case(
        (AnimalOrder.item_request_id.is_(None), literal("submitted")),
        (ItemRequest.state == ItemRequestState.submitted, literal("pending_approval")),
        (ItemRequest.state == ItemRequestState.on_po, literal("on_rfq")),
        (ItemRequest.state == ItemRequestState.to_issue, literal("ordered")),
        else_=cast(ItemRequest.state, String),
    )


# ── Who may do what ───────────────────────────────────────────────────────────


def can_edit(order: AnimalOrder, perms: ActorPerms) -> bool:
    if order.item_request_id is not None or not perms.update:
        return False
    return perms.animal_order or perms.user_id in (
        order.created_by_id,
        order.study_director_id,
    )


def can_edit_orderer(order: AnimalOrder, perms: ActorPerms) -> bool:
    return perms.animal_order


def can_raise_request(order: AnimalOrder, perms: ActorPerms) -> bool:
    return perms.animal_order and order.item_request_id is None


def can_delete(order: AnimalOrder, perms: ActorPerms) -> bool:
    return perms.delete and order.item_request_id is None


# ── Checks ────────────────────────────────────────────────────────────────────


def _reference(db: Session, company_id: UUID, value_id: UUID, domain: str, what: str):
    row = (
        db.query(ReferenceValue)
        .filter(
            ReferenceValue.id == value_id,
            ReferenceValue.company_id == company_id,
            ReferenceValue.domain == domain,
        )
        .first()
    )
    if row is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown {what}.")
    return row


def _check_strain(db: Session, company_id: UUID, strain_id: UUID, species_id: UUID):
    strain = (
        db.query(SpeciesStrain)
        .filter(SpeciesStrain.id == strain_id, SpeciesStrain.company_id == company_id)
        .first()
    )
    if strain is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown strain.")
    if strain.species_id != species_id:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "That strain belongs to a different species.",
        )


def _check_user(db: Session, company_id: UUID, user_id: UUID) -> None:
    exists = (
        db.query(User.id)
        .filter(User.id == user_id, User.company_id == company_id)
        .first()
    )
    if exists is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown study director."
        )


def _check_room(db: Session, company_id: UUID, room_id: UUID) -> None:
    exists = (
        db.query(Room.id)
        .filter(Room.id == room_id, Room.company_id == company_id)
        .first()
    )
    if exists is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown room.")


def _tags(values: list[str]) -> list[str]:
    seen: list[str] = []
    for raw in values:
        tag = " ".join(raw.split())[:100]
        if tag and tag.lower() not in (t.lower() for t in seen):
            seen.append(tag)
    if len(seen) > _MAX_TAGS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"At most {_MAX_TAGS} characteristics per sex.",
        )
    return seen


def _check_counts(male: int, female: int) -> None:
    if male + female <= 0:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Order at least one animal: a male or a female count above zero.",
        )


# ── Reading ───────────────────────────────────────────────────────────────────


def _query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    state: list[str] | None = None,
) -> Query:
    query = (
        db.query(AnimalOrder)
        .outerjoin(ItemRequest, ItemRequest.id == AnimalOrder.item_request_id)
        .filter(AnimalOrder.company_id == company_id)
    )
    if state:
        query = query.filter(_status_sql().in_(state))
    if q:
        like = f"%{q.strip()}%"
        species = aliased(ReferenceValue)
        query = (
            query.join(Study, Study.id == AnimalOrder.study_id)
            .join(species, species.id == AnimalOrder.species_id)
            .join(SpeciesStrain, SpeciesStrain.id == AnimalOrder.strain_id)
            .filter(
                or_(
                    Study.study_number.ilike(like),
                    Study.title.ilike(like),
                    species.label.ilike(like),
                    SpeciesStrain.label.ilike(like),
                    AnimalOrder.request_number.ilike(like),
                    ItemRequest.name.ilike(like),
                )
            )
        )
    return query


def get_animal_order(db: Session, *, company_id: UUID, order_id: UUID) -> AnimalOrder:
    order = (
        db.query(AnimalOrder)
        .filter(AnimalOrder.id == order_id, AnimalOrder.company_id == company_id)
        .first()
    )
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Animal order not found.")
    return order


def list_animal_orders(
    db: Session,
    *,
    company_id: UUID,
    perms: ActorPerms,
    q: str | None = None,
    state: list[str] | None = None,
) -> list[AnimalOrderResponse]:
    """Newest need first, then newest raised."""
    rows = (
        _query(db, company_id=company_id, q=q, state=state)
        .order_by(AnimalOrder.date_needed.desc(), AnimalOrder.created_at.desc())
        .all()
    )
    return build_responses(db, rows, perms)


def animal_order_counts(db: Session, *, company_id: UUID, q: str | None = None):
    """One count per status under the board's search, every status present."""
    status_col = _status_sql()
    rows = (
        _query(db, company_id=company_id, q=q)
        .with_entities(status_col, func.count(AnimalOrder.id))
        .group_by(status_col)
        .all()
    )
    counts = {key: 0 for key, _ in ANIMAL_ORDER_STATES}
    for value, count in rows:
        counts[value] = counts.get(value, 0) + count
    return {
        "columns": [
            {"state": key, "label": label, "count": counts[key]}
            for key, label in ANIMAL_ORDER_STATES
        ],
        "total": sum(counts.values()),
    }


def build_responses(
    db: Session, orders: list[AnimalOrder], perms: ActorPerms
) -> list[AnimalOrderResponse]:
    from .purchase_link import purchase_info_for

    requests = [o.item_request for o in orders if o.item_request is not None]
    info = purchase_info_for(db, requests) if requests else {}
    return [build_response(o, perms, po=info.get(o.item_request_id)) for o in orders]


def build_response(
    order: AnimalOrder, perms: ActorPerms, *, po=None
) -> AnimalOrderResponse:
    req = order.item_request
    state = status_of(order)
    return AnimalOrderResponse(
        id=order.id,
        study_id=order.study_id,
        study_number=order.study.study_number if order.study else None,
        study_title=order.study.title if order.study else None,
        is_glp=bool(order.study.is_glp) if order.study else False,
        study_director_id=order.study_director_id,
        study_director_name=_user_name(order.study_director),
        species_id=order.species_id,
        species_label=order.species.label if order.species else None,
        strain_id=order.strain_id,
        strain_label=order.strain.label if order.strain else None,
        male_count=order.male_count,
        female_count=order.female_count,
        male_characteristics=list(order.male_characteristics or []),
        female_characteristics=list(order.female_characteristics or []),
        duration_id=order.duration_id,
        duration_label=order.duration.label if order.duration else None,
        date_needed=order.date_needed,
        date_release=order.date_release,
        date_study_start=order.date_study_start,
        request_number=order.request_number,
        room_id=order.room_id,
        room_name=order.room.name if order.room else None,
        date_scheduled_arrival=order.date_scheduled_arrival,
        item_request_id=order.item_request_id,
        item_request_name=req.name if req else None,
        vendor_name=req.vendor.name if req and req.vendor else None,
        purchase_order_name=po.order_name if po is not None else None,
        animal_orderer_name=_user_name(req.requester) if req else None,
        item_request_created_at=req.created_at if req else None,
        created_by_name=_user_name(order.created_by),
        created_at=order.created_at,
        state=state,
        status_label=STATUS_LABELS[state],
        can_edit=can_edit(order, perms),
        can_edit_orderer=can_edit_orderer(order, perms),
        can_raise_request=can_raise_request(order, perms),
        can_delete=can_delete(order, perms),
    )


# ── Writing ───────────────────────────────────────────────────────────────────


def create_animal_order(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID,
    perms: ActorPerms,
    data: AnimalOrderCreate,
) -> AnimalOrder:
    request_number = (data.request_number or "").strip() or None
    # Odoo's form showed the Animal Orderer's part on a new order too, editable
    # only by that group (2026-10-22); the same rule as on an edit.
    if (
        request_number or data.room_id or data.date_scheduled_arrival
    ) and not perms.animal_order:
        raise HTTPException(status.HTTP_403_FORBIDDEN, _ORDERER_ONLY)
    _resolve_study(db, company_id, data.study_id)
    _check_user(db, company_id, data.study_director_id)
    _reference(db, company_id, data.species_id, "species", "species")
    _check_strain(db, company_id, data.strain_id, data.species_id)
    if data.duration_id is not None:
        _reference(db, company_id, data.duration_id, "duration", "duration")
    _check_counts(data.male_count, data.female_count)
    _guard_date_needed(data.date_needed)
    if data.room_id is not None:
        _check_room(db, company_id, data.room_id)

    order = AnimalOrder(
        company_id=company_id,
        study_id=data.study_id,
        study_director_id=data.study_director_id,
        species_id=data.species_id,
        strain_id=data.strain_id,
        male_count=data.male_count,
        female_count=data.female_count,
        male_characteristics=_tags(data.male_characteristics),
        female_characteristics=_tags(data.female_characteristics),
        duration_id=data.duration_id,
        date_needed=data.date_needed,
        date_release=data.date_release,
        date_study_start=data.date_study_start,
        request_number=request_number,
        room_id=data.room_id,
        date_scheduled_arrival=data.date_scheduled_arrival,
        created_by_id=actor_id,
    )
    db.add(order)
    safe_commit(db)
    db.refresh(order)
    return order


_DIRECTOR_FIELDS = {
    "study_director_id",
    "species_id",
    "strain_id",
    "male_count",
    "female_count",
    "male_characteristics",
    "female_characteristics",
    "duration_id",
    "date_needed",
    "date_release",
    "date_study_start",
}
_ORDERER_FIELDS = {"request_number", "room_id", "date_scheduled_arrival"}
_ORDERER_ONLY = "Request number, room and scheduled arrival are the Animal Orderer's."


def update_animal_order(
    db: Session,
    *,
    company_id: UUID,
    perms: ActorPerms,
    order_id: UUID,
    data: AnimalOrderUpdate,
) -> AnimalOrder:
    order = get_animal_order(db, company_id=company_id, order_id=order_id)
    changes = data.model_dump(exclude_unset=True)
    # The edit form sends every field back; only a change needs the right.
    changed = {k for k, v in changes.items() if getattr(order, k) != v}

    director = changed & _DIRECTOR_FIELDS
    if director and not can_edit(order, perms):
        if order.item_request_id is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "The item request is raised: its quantity and date are the ones "
                "approved. Change the request, or delete it first.",
            )
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only whoever raised this order, its study director or an Animal "
            "Orderer may change it.",
        )
    if changed & _ORDERER_FIELDS and not can_edit_orderer(order, perms):
        raise HTTPException(status.HTTP_403_FORBIDDEN, _ORDERER_ONLY)

    if "study_director_id" in changed and changes["study_director_id"] is not None:
        _check_user(db, company_id, changes["study_director_id"])
    species_id = changes.get("species_id", order.species_id)
    if "species_id" in changed:
        _reference(db, company_id, species_id, "species", "species")
    if {"species_id", "strain_id"} & changed:
        _check_strain(
            db, company_id, changes.get("strain_id", order.strain_id), species_id
        )
    if "duration_id" in changed and changes["duration_id"] is not None:
        _reference(db, company_id, changes["duration_id"], "duration", "duration")
    if "room_id" in changed and changes["room_id"] is not None:
        _check_room(db, company_id, changes["room_id"])
    if "date_needed" in changed:
        if changes["date_needed"] is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "Date needed is required."
            )
        _guard_date_needed(changes["date_needed"])
    for key in ("species_id", "strain_id", "male_count", "female_count"):
        if key in changes and changes[key] is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, f"{key} cannot be blank."
            )
    _check_counts(
        changes.get("male_count", order.male_count),
        changes.get("female_count", order.female_count),
    )
    for key in ("male_characteristics", "female_characteristics"):
        if key in changes:
            changes[key] = _tags(changes[key] or [])
    if "request_number" in changes:
        changes["request_number"] = (changes["request_number"] or "").strip() or None

    for key in changed:
        setattr(order, key, changes[key])
    safe_commit(db)
    db.refresh(order)
    return order


def delete_animal_order(
    db: Session, *, company_id: UUID, perms: ActorPerms, order_id: UUID
) -> None:
    order = get_animal_order(db, company_id=company_id, order_id=order_id)
    if not can_delete(order, perms):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "An order with an item request is part of the purchasing record and "
            "cannot be deleted.",
        )
    db.delete(order)
    safe_commit(db)


def _request_comment(order: AnimalOrder) -> str:
    """What the approver reads on the request: the order behind it."""

    def side(count: int, word: str, tags: list[str]) -> str:
        text = f"{count} {word}{'' if count == 1 else 's'}"
        return f"{text} ({'; '.join(tags)})" if tags and count else text

    study = order.study.study_number or order.study.title
    strain = order.strain.label if order.strain else ""
    species = order.species.label if order.species else ""
    return (
        f"<p>Animal order for study {study}: {species} · {strain}, "
        f"{side(order.male_count, 'male', order.male_characteristics or [])}, "
        f"{side(order.female_count, 'female', order.female_characteristics or [])}."
        "</p>"
    )


def raise_item_request(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID,
    perms: ActorPerms,
    order_id: UUID,
    data: AnimalOrderItemRequestCreate,
) -> AnimalOrder:
    """Odoo's Animal Orderer creating the request from the order's form, with
    the order's study, date and animal count and auto-create PO on."""
    order = get_animal_order(db, company_id=company_id, order_id=order_id)
    if order.item_request_id is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This order already has item request {order.item_request.name}.",
        )
    if not can_raise_request(order, perms):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only an Animal Orderer raises the item request for an animal order.",
        )
    req = new_item_request(
        db,
        company_id=company_id,
        actor_id=actor_id,
        data=ItemRequestCreate(
            product_id=data.product_id,
            quantity=Decimal(order.male_count + order.female_count),
            date_needed=order.date_needed,
            vendor_id=data.vendor_id,
            unit_price=data.unit_price,
            study_id=order.study_id,
            auto_create_po=True,
            comments=_request_comment(order),
        ),
    )
    order.item_request_id = req.id
    safe_commit(db)
    db.refresh(req)
    follow_own_request(db, req, actor_id=actor_id)
    db.refresh(order)
    return order


# ── Suggestions ───────────────────────────────────────────────────────────────


def suggested_product(
    db: Session, *, company_id: UUID, strain_id: UUID
) -> ProductSuggestion | None:
    """Decision A2: the product last ordered for this strain, so the Animal
    Orderer usually confirms rather than searches (Odoo kept one per strain)."""
    req = (
        db.query(ItemRequest)
        .join(AnimalOrder, AnimalOrder.item_request_id == ItemRequest.id)
        .filter(
            AnimalOrder.company_id == company_id,
            AnimalOrder.strain_id == strain_id,
        )
        .order_by(ItemRequest.created_at.desc())
        .first()
    )
    if req is None or req.product is None:
        return None
    return ProductSuggestion(
        product_id=req.product_id, display_name=_product_name(req.product)
    )


def characteristic_suggestions(
    db: Session, *, company_id: UUID, q: str | None = None, limit: int = 20
) -> list[str]:
    """Tags used on earlier orders, most used first: Odoo's tag list without a
    catalogue screen to keep."""
    tag = func.unnest(
        func.array_cat(
            AnimalOrder.male_characteristics, AnimalOrder.female_characteristics
        )
    ).label("tag")
    sub = db.query(tag).filter(AnimalOrder.company_id == company_id).subquery()
    query = db.query(sub.c.tag, func.count().label("n")).group_by(sub.c.tag)
    if q:
        query = query.filter(sub.c.tag.ilike(f"%{q.strip()}%"))
    return [
        row.tag for row in query.order_by(func.count().desc(), sub.c.tag).limit(limit)
    ]


# ── The printed form ──────────────────────────────────────────────────────────


def _company_ctx(db: Session, company_id: UUID) -> dict:
    company = db.query(Company).filter(Company.id == company_id).first()
    if company is None:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "timezone": None,
        }
    address = ", ".join(
        p
        for p in (
            company.address_line1,
            company.city,
            company.state,
            company.postal_code,
            company.country,
        )
        if p
    )
    return {
        "name": company.company_name or "Company",
        "address": address,
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "timezone": company.timezone,
    }


def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "America/Chicago")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _local_date(moment: datetime | None, zone: ZoneInfo) -> date | None:
    """A stored UTC timestamp as the day the company's people saw it, as the
    screens show it: an order entered at 8 PM in Chicago is already tomorrow
    in UTC, and the form printed that date (How-to Guide dry run, 2026-10-12)."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone).date()


def animal_request_pdf_ctx(
    db: Session, *, company_id: UUID, order_id: UUID, perms: ActorPerms
) -> dict:
    order = get_animal_order(db, company_id=company_id, order_id=order_id)
    view = build_responses(db, [order], perms)[0]
    company = _company_ctx(db, company_id)
    zone = _zone(company["timezone"])
    return {
        "company": company,
        # base.html's footer reads report.print_date; it printed "Printed"
        # with no date while this was passed as printed_on.
        "report": {
            "title": "Animal Request",
            "subtitle": None,
            "print_date": datetime.now(zone).date(),
        },
        "order": view,
        "entered_on": _local_date(view.created_at, zone),
        "ordered_on": _local_date(view.item_request_created_at, zone),
    }
