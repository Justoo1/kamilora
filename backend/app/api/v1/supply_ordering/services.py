"""Supply Ordering — the item request lifecycle.

submitted ──approve──▶ approved ──(purchase link, step 3)──▶ on_po ▶ ordered ▶ delivered
    │  ▲                   │
    └──┼────reject─────────┘──▶ rejected ──approve──▶ approved
       └──────────────────────────────────┘

Every rule here is one Odoo left to button visibility (see permissions.py).
The three gates — who may edit, who may approve, what is locked — are each
written once and used twice: enforced on the mutation, and returned on every
response as `can_*` so a screen draws only the buttons that will succeed.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, or_
from sqlalchemy.orm import Query, Session

from api.v1.chatter import services as chatter_services
from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.inventory import hooks as inventory_hooks
from api.v1.partners.models import Partner
from api.v1.products.models import ProductSupplier, ProductTemplate, ProductVariant
from api.v1.products.services import _variant_display_name, select_seller
from api.v1.sequences import services as sequences_services
from api.v1.study_radar.models import Study
from api.v1.users.models import User
from core.db import safe_commit

from . import (
    stock_link,
    thread_tracking,  # noqa: F401  registers the readable thread listeners
)
from .dependencies import APP_NAME
from .models import LOCKED_STATES, STATE_LABELS, ItemRequest, ItemRequestState
from .purchase_link import to_order
from .schemas import (
    BulkActionResponse,
    BulkSkipped,
    ItemRequestCreate,
    ItemRequestResponse,
    ItemRequestUpdate,
    PrefillResponse,
    StateCounts,
)

SEQUENCE_CODE = "item_request"

# Inventory calls back when a receipt or an issue is validated or cancelled,
# so goods bought for a request are held for it as they land (stock_link.py).
# Registered here, not in models.py: models are imported by Alembic, which has
# no app configuration to run this module's imports with.
inventory_hooks.on_picking_finished(stock_link._on_picking_finished)
# And so Replenish does not count goods bought for a request as coming to a shelf.
inventory_hooks.on_earmarked_purchase_lines(stock_link.earmarked_purchase_lines)

# States a requester may still change their own request in. Once approved,
# what was approved is the approver's to change (see permissions.py).
_OWN_EDITABLE = frozenset({ItemRequestState.submitted, ItemRequestState.rejected})
_APPROVABLE = frozenset({ItemRequestState.submitted, ItemRequestState.rejected})
# Ready to Issue too: nothing has left the shelf yet, so rejecting lets the
# held stock go (stock_link.release).
_REJECTABLE = frozenset(
    {
        ItemRequestState.submitted,
        ItemRequestState.approved,
        ItemRequestState.to_issue,
    }
)


# ── Who is asking ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ActorPerms:
    """The acting user's verbs for this app, resolved once per request so a
    page of fifty rows does not query the groups fifty times."""

    user_id: UUID | None
    update: bool = False
    approve: bool = False
    archive: bool = False
    delete: bool = False
    order: bool = False
    auto_po: bool = False
    animal_order: bool = False


def actor_perms(db: Session, user_id: UUID | None) -> ActorPerms:
    if user_id is None:
        return ActorPerms(user_id=None)
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return ActorPerms(user_id=user_id)
    if user.is_admin:
        return ActorPerms(
            user_id=user_id,
            update=True,
            approve=True,
            archive=True,
            delete=True,
            order=True,
            auto_po=True,
            animal_order=True,
        )
    verbs: set[str] = set()
    for group in user.groups:
        if group.app_name == APP_NAME and group.permissions:
            verbs.update(group.permissions.split(","))
    return ActorPerms(
        user_id=user_id,
        update="update" in verbs,
        approve="approve" in verbs,
        archive="archive" in verbs,
        delete="delete" in verbs,
        order="order" in verbs,
        auto_po="auto_po" in verbs,
        animal_order="animal_order" in verbs,
    )


# ── The three gates ───────────────────────────────────────────────────────────

_AUTO_PO_REFUSED = "Only a Supply Ordering Manager may set 'create the PO on approval'."


def can_edit(req: ItemRequest, perms: ActorPerms) -> bool:
    if req.state in LOCKED_STATES or not perms.update:
        return False
    # Stock is held for it on an issue whose quantity would then disagree.
    if req.issue_picking_id is not None:
        return False
    if perms.approve:
        return True
    return req.requester_id == perms.user_id and req.state in _OWN_EDITABLE


def locked_reason(req: ItemRequest, issue_name: str | None) -> str | None:
    """Why nobody may edit this request any more, or None while it is open —
    the sentence the edit page shows and the refusal the API gives."""
    label = STATE_LABELS[req.state].lower()
    if req.purchase_order_line_id is not None and req.state in LOCKED_STATES:
        return f"{req.name} is {label}; change the purchase order instead."
    if req.issue_picking_id is not None and req.state not in (
        ItemRequestState.delivered,
    ):
        where = issue_name or "its issue"
        return f"{req.name} has stock held on {where}; reject it to change it."
    if req.state in LOCKED_STATES:
        return f"{req.name} is {label}."
    return None


def can_approve(req: ItemRequest, perms: ActorPerms) -> bool:
    return perms.approve and req.state in _APPROVABLE


def can_reject(req: ItemRequest, perms: ActorPerms) -> bool:
    return perms.approve and req.state in _REJECTABLE


def can_delete(req: ItemRequest, perms: ActorPerms) -> bool:
    return perms.delete and req.state not in LOCKED_STATES


def can_order(req: ItemRequest, perms: ActorPerms) -> bool:
    """Approved, priced, live and not yet on an order — the same test
    purchase_link._orderable_reason makes, as a flag."""
    return (
        perms.order
        and req.is_active
        and req.state == ItemRequestState.approved
        and req.purchase_order_line_id is None
        and Decimal(str(req.unit_price)) > 0
        and to_order(req) > 0
    )


def can_detach(req: ItemRequest, perms: ActorPerms, po_state: str | None) -> bool:
    """Only off an RFQ the buyer is still shaping; a confirmed order is
    Purchase's to cancel or amend."""
    return (
        perms.order
        and req.state == ItemRequestState.on_po
        and po_state in ("draft", "sent")
    )


# ── Lookups ───────────────────────────────────────────────────────────────────


def _not_found(what: str = "Item request") -> None:
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


def get_item_request(db: Session, company_id: UUID, request_id: UUID) -> ItemRequest:
    req = (
        db.query(ItemRequest)
        .filter(ItemRequest.id == request_id, ItemRequest.company_id == company_id)
        .first()
    )
    if req is None:
        _not_found()
    return req


def _resolve_variant(db: Session, company_id: UUID, variant_id: UUID) -> ProductVariant:
    variant = (
        db.query(ProductVariant)
        .filter(
            ProductVariant.id == variant_id, ProductVariant.company_id == company_id
        )
        .first()
    )
    if variant is None:
        _not_found("Product")
    template = variant.template
    if not variant.active or template is None or not template.active:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "That product is archived; pick an active one.",
        )
    if not template.purchase_ok:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{template.name!r} is not marked as purchasable, so it cannot be "
            "requested.",
        )
    return variant


def _resolve_vendor(db: Session, company_id: UUID, vendor_id: UUID) -> Partner:
    vendor = (
        db.query(Partner)
        .filter(Partner.id == vendor_id, Partner.company_id == company_id)
        .first()
    )
    if vendor is None:
        _not_found("Vendor")
    if not vendor.is_active:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{vendor.name!r} is archived; pick an active vendor.",
        )
    return vendor


def _resolve_study(db: Session, company_id: UUID, study_id: UUID) -> Study:
    study = (
        db.query(Study)
        .filter(Study.id == study_id, Study.company_id == company_id)
        .first()
    )
    if study is None:
        _not_found("Study")
    return study


def _seller_for(
    db: Session,
    company_id: UUID,
    variant: ProductVariant,
    *,
    quantity: Decimal | None,
    vendor_id: UUID | None,
) -> ProductSupplier | None:
    """The supplier line Odoo's `_compute_vendor` onchange would have used —
    cheapest overall when no vendor is named, that vendor's own line when one
    is. `select_seller` is products' port of Odoo's `_select_seller`."""
    return select_seller(
        db,
        company_id,
        variant.product_tmpl_id,
        variant_id=variant.id,
        partner_id=vendor_id,
        quantity=quantity,
    )


def _next_name(db: Session, company_id: UUID) -> str:
    draw = sequences_services.next_by_code(db, company_id, SEQUENCE_CODE)
    if draw is None:
        # A tenant created before this module existed has no `item_request`
        # row yet. Seeding is idempotent and per code, so topping up here is
        # exactly what the next boot would have done.
        from api.v1.sequences.seed import seed_sequences_for_company

        seed_sequences_for_company(db, company_id)
        db.flush()
        draw = sequences_services.next_by_code(db, company_id, SEQUENCE_CODE)
    if draw is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "No sequence configured for item requests (code 'item_request').",
        )
    return draw.formatted


# ── Responses ─────────────────────────────────────────────────────────────────


def _user_name(user: User | None) -> str | None:
    if user is None:
        return None
    profile = user.profile
    return (profile.full_name if profile else None) or user.email


def _product_name(variant: ProductVariant | None) -> str:
    if variant is None or variant.template is None:
        return "—"
    return _variant_display_name(variant.template, variant)


def build_responses(
    db: Session, requests: list[ItemRequest], perms: ActorPerms
) -> list[ItemRequestResponse]:
    """A page of responses with the purchase side read in one batch."""
    from .purchase_link import purchase_info_for
    from .stock_link import issue_info_for

    info = purchase_info_for(db, requests)
    issues = issue_info_for(db, requests)
    return [
        build_response(r, perms, po=info.get(r.id), issue=issues.get(r.id))
        for r in requests
    ]


def build_detail_response(
    db: Session, req: ItemRequest, perms: ActorPerms
) -> ItemRequestResponse:
    """One request, plus what the shelf holds of its product while it waits
    for approval — the figure an approver wants before saying yes."""
    response = build_responses(db, [req], perms)[0]
    if req.state in (ItemRequestState.submitted, ItemRequestState.rejected):
        from .stock_link import eligible, free_in_stock

        if eligible(db, req):
            response.qty_in_stock = free_in_stock(db, req.company_id, req)
    return response


def build_response(
    req: ItemRequest, perms: ActorPerms, *, po=None, issue=None
) -> ItemRequestResponse:
    quantity = Decimal(str(req.quantity))
    unit_price = Decimal(str(req.unit_price))
    from_stock = Decimal(str(req.qty_from_stock or 0))
    po_state = po.order_state.value if po is not None else None
    return ItemRequestResponse(
        id=req.id,
        name=req.name,
        state=req.state,
        state_label=STATE_LABELS[req.state],
        requester_id=req.requester_id,
        requester_name=_user_name(req.requester),
        product_id=req.product_id,
        product_name=_product_name(req.product),
        product_code=req.product_code,
        quantity=quantity,
        unit_price=unit_price,
        calculated_total=quantity * unit_price,
        vendor_id=req.vendor_id,
        vendor_name=req.vendor.name if req.vendor else None,
        date_needed=req.date_needed,
        study_id=req.study_id,
        study_number=req.study.study_number if req.study else None,
        study_title=req.study.title if req.study else None,
        auto_create_po=req.auto_create_po,
        comments=req.comments,
        approved_by_id=req.approved_by_id,
        approved_by_name=_user_name(req.approved_by),
        approved_at=req.approved_at,
        rejected_by_id=req.rejected_by_id,
        rejected_by_name=_user_name(req.rejected_by),
        rejected_at=req.rejected_at,
        is_active=req.is_active,
        created_at=req.created_at,
        updated_at=req.updated_at,
        purchase_order_line_id=req.purchase_order_line_id,
        purchase_order_id=po.order_id if po is not None else None,
        purchase_order_name=po.order_name if po is not None else None,
        purchase_order_state=po_state,
        qty_received=po.qty_received if po is not None else None,
        qty_from_stock=from_stock,
        qty_to_order=to_order(req),
        stock_only=req.stock_only,
        issue_picking_id=issue.picking_id if issue is not None else None,
        issue_picking_name=issue.picking_name if issue is not None else None,
        issue_state=issue.state if issue is not None else None,
        qty_held=issue.held if issue is not None else None,
        qty_issued=issue.issued if issue is not None else None,
        lock_reason=locked_reason(req, issue.picking_name if issue else None),
        can_edit=can_edit(req, perms),
        can_approve=can_approve(req, perms),
        can_reject=can_reject(req, perms),
        can_archive=perms.archive,
        can_delete=can_delete(req, perms),
        can_order=can_order(req, perms),
        can_detach=can_detach(req, perms, po_state),
    )


# ── Listing ───────────────────────────────────────────────────────────────────


def _filtered_query(
    db: Session,
    *,
    company_id: UUID,
    state: list[ItemRequestState] | None = None,
    requester_id: UUID | None = None,
    vendor_id: UUID | None = None,
    study_id: UUID | None = None,
    product_id: UUID | None = None,
    q: str | None = None,
    active: bool | None = True,
    date_from: date | None = None,
    date_to: date | None = None,
    purchase_order_id: UUID | None = None,
) -> Query:
    query = (
        db.query(ItemRequest)
        .join(ProductVariant, ItemRequest.product_id == ProductVariant.id)
        .join(ProductTemplate, ProductVariant.product_tmpl_id == ProductTemplate.id)
        .join(Partner, ItemRequest.vendor_id == Partner.id)
        .filter(ItemRequest.company_id == company_id)
    )
    # `active` defaults to True: archived rows are hidden from every list
    # unless asked for, which is what Odoo's `active` did. None means both.
    if active is not None:
        query = query.filter(ItemRequest.is_active.is_(active))
    if state:
        query = query.filter(ItemRequest.state.in_(state))
    if requester_id is not None:
        query = query.filter(ItemRequest.requester_id == requester_id)
    if vendor_id is not None:
        query = query.filter(ItemRequest.vendor_id == vendor_id)
    if study_id is not None:
        query = query.filter(ItemRequest.study_id == study_id)
    if product_id is not None:
        query = query.filter(ItemRequest.product_id == product_id)
    if purchase_order_id is not None:
        # The requests behind one order, for the panel on the PO page: Odoo
        # showed each PO line's item request, requester and study.
        from api.v1.purchase.models import PurchaseOrderLine

        query = query.join(
            PurchaseOrderLine,
            ItemRequest.purchase_order_line_id == PurchaseOrderLine.id,
        ).filter(PurchaseOrderLine.order_id == purchase_order_id)
    if date_from is not None:
        query = query.filter(ItemRequest.date_needed >= date_from)
    if date_to is not None:
        query = query.filter(ItemRequest.date_needed <= date_to)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                ItemRequest.name.ilike(like),
                ProductTemplate.name.ilike(like),
                Partner.name.ilike(like),
                ItemRequest.product_code.ilike(like),
            )
        )
    return query


def list_item_requests_query(db: Session, **filters) -> Query:
    """Newest first. Paginated by the controller (SQL-side), never in memory —
    the live tenant has 10,700 of these."""
    return _filtered_query(db, **filters).order_by(
        ItemRequest.created_at.desc(), ItemRequest.name.desc()
    )


def state_counts(db: Session, **filters) -> StateCounts:
    """One count per state under the same filters as the list, minus `state`
    itself, so the board's six column headers add up to what the list shows."""
    filters.pop("state", None)
    rows = (
        _filtered_query(db, **filters)
        .with_entities(ItemRequest.state, func.count(ItemRequest.id))
        .group_by(ItemRequest.state)
        .all()
    )
    counts = dict.fromkeys(ItemRequestState, 0)
    for state_value, count in rows:
        counts[state_value] = count
    return StateCounts(counts=counts, total=sum(counts.values()))


# ── Prefill ───────────────────────────────────────────────────────────────────


def prefill(
    db: Session,
    *,
    company_id: UUID,
    product_id: UUID,
    quantity: Decimal | None,
    vendor_id: UUID | None = None,
) -> PrefillResponse:
    variant = _resolve_variant(db, company_id, product_id)
    if vendor_id is not None:
        _resolve_vendor(db, company_id, vendor_id)
    seller = _seller_for(
        db, company_id, variant, quantity=quantity, vendor_id=vendor_id
    )
    return PrefillResponse(
        product_id=variant.id,
        product_name=_product_name(variant),
        vendor_id=seller.partner_id if seller else vendor_id,
        vendor_name=(seller.partner.name if seller and seller.partner else None),
        unit_price=Decimal(str(seller.price)) if seller else None,
        product_code=(seller.product_code if seller else None) or variant.default_code,
        currency=seller.currency if seller else None,
        has_supplier=seller is not None,
    )


# ── Create / update ───────────────────────────────────────────────────────────


def _guard_date_needed(value: date) -> None:
    # Odoo never checked this; 0 of 10,739 rows were dated before their request
    # date anyway, so nothing real is refused and a typo'd year is caught.
    if value < date.today():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Date needed cannot be in the past.",
        )


def create_item_request(
    db: Session, *, company_id: UUID, actor_id: UUID, data: ItemRequestCreate
) -> ItemRequest:
    req = new_item_request(db, company_id=company_id, actor_id=actor_id, data=data)
    safe_commit(db)
    db.refresh(req)
    follow_own_request(db, req, actor_id=actor_id)
    return req


def follow_own_request(db: Session, req: ItemRequest, *, actor_id: UUID) -> None:
    """The requester follows their own request, so the approval note and every
    later comment reach them. Odoo's mail.thread did this on create too."""
    chatter_services.add_follower(
        db,
        res_model=ItemRequest.__chatter_model__,
        res_id=req.id,
        company_id=req.company_id,
        user_id=actor_id,
    )


def new_item_request(
    db: Session, *, company_id: UUID, actor_id: UUID, data: ItemRequestCreate
) -> ItemRequest:
    """A checked, numbered request added to the session but not committed, so
    an animal order can link it in the same transaction."""
    if data.auto_create_po and not actor_perms(db, actor_id).auto_po:
        raise HTTPException(status.HTTP_403_FORBIDDEN, _AUTO_PO_REFUSED)
    variant = _resolve_variant(db, company_id, data.product_id)
    _guard_date_needed(data.date_needed)
    if data.study_id is not None:
        _resolve_study(db, company_id, data.study_id)

    vendor_id = data.vendor_id
    if vendor_id is not None:
        _resolve_vendor(db, company_id, vendor_id)
    seller = _seller_for(
        db, company_id, variant, quantity=data.quantity, vendor_id=vendor_id
    )
    if vendor_id is None:
        if seller is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"No supplier is on file for {_product_name(variant)!r}. Pick a "
                "vendor, or add one to the product first.",
            )
        vendor_id = seller.partner_id

    unit_price = data.unit_price
    if unit_price is None:
        if seller is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "Unit price is required: this vendor has no price on file for "
                "the product. Enter an estimate, or 0 if it is unknown.",
            )
        unit_price = Decimal(str(seller.price))

    product_code = data.product_code
    if product_code is None:
        product_code = (seller.product_code if seller else None) or variant.default_code

    req = ItemRequest(
        company_id=company_id,
        name=_next_name(db, company_id),
        requester_id=actor_id,
        product_id=variant.id,
        quantity=data.quantity,
        date_needed=data.date_needed,
        vendor_id=vendor_id,
        unit_price=unit_price,
        product_code=product_code,
        study_id=data.study_id,
        auto_create_po=data.auto_create_po,
        comments=data.comments,
        state=ItemRequestState.submitted,
    )
    db.add(req)
    db.flush()
    return req


def update_item_request(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID,
    request_id: UUID,
    data: ItemRequestUpdate,
) -> ItemRequest:
    req = get_item_request(db, company_id, request_id)
    perms = actor_perms(db, actor_id)
    if req.state in LOCKED_STATES or req.issue_picking_id is not None:
        from .stock_link import _chain, _info

        info = _info(_chain(db, req.issue_picking_id))
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            locked_reason(req, info.picking_name if info is not None else None),
        )
    if not can_edit(req, perms):
        if req.requester_id == actor_id:
            detail = (
                f"{req.name} has been approved. Ask an approver to change it, "
                "or raise a new request."
            )
        else:
            detail = "Only the requester, or an approver, may edit this request."
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail)

    changes = data.model_dump(exclude_unset=True)

    variant = req.product
    if "product_id" in changes and changes["product_id"] != req.product_id:
        variant = _resolve_variant(db, company_id, changes["product_id"])
    if "vendor_id" in changes:
        if changes["vendor_id"] is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "A vendor is required."
            )
        _resolve_vendor(db, company_id, changes["vendor_id"])
    if "date_needed" in changes and changes["date_needed"] != req.date_needed:
        _guard_date_needed(changes["date_needed"])
    if changes.get("study_id") is not None:
        _resolve_study(db, company_id, changes["study_id"])
    if (
        "auto_create_po" in changes
        and changes["auto_create_po"] != req.auto_create_po
        and not perms.auto_po
    ):
        # Odoo showed this field to Managers only. A *change* is refused, not
        # the key: the edit form sends every field back, and a requester
        # correcting a quantity re-sends the flag untouched.
        raise HTTPException(status.HTTP_403_FORBIDDEN, _AUTO_PO_REFUSED)

    # A new product or vendor re-runs the prefill for whatever the caller did
    # not set explicitly — Odoo's onchange did the same when the product
    # changed. An explicit price or code in the same payload wins.
    product_changed = (
        "product_id" in changes and changes["product_id"] != req.product_id
    )
    vendor_changed = "vendor_id" in changes and changes["vendor_id"] != req.vendor_id
    if (product_changed or vendor_changed) and variant is not None:
        vendor_id = changes.get("vendor_id", req.vendor_id)
        seller = _seller_for(
            db,
            company_id,
            variant,
            quantity=changes.get("quantity", req.quantity),
            vendor_id=vendor_id,
        )
        if "unit_price" not in changes and seller is not None:
            changes["unit_price"] = Decimal(str(seller.price))
        if "product_code" not in changes:
            changes["product_code"] = (
                seller.product_code if seller else None
            ) or variant.default_code

    for field, value in changes.items():
        setattr(req, field, value)
    safe_commit(db)
    db.refresh(req)
    return req


# ── Approve / reject ──────────────────────────────────────────────────────────


def _notify(
    db: Session,
    req: ItemRequest,
    *,
    actor_id: UUID | None,
    body: str,
    mention: bool,
) -> None:
    """Post a note on the request's thread. Mentioning the requester is what
    carries it to their inbox — Odoo's `post_message` ("Your Item Request has
    been approved") was written for this and never wired up."""
    mentioned = (
        [req.requester_id]
        if mention and req.requester_id and req.requester_id != actor_id
        else []
    )
    chatter_services.post_message(
        db,
        res_model=ItemRequest.__chatter_model__,
        res_id=req.id,
        company_id=req.company_id,
        author_id=actor_id,
        data=MessageCreate(
            body=body,
            is_internal=True,
            message_type=MessageType.note,
            mentioned_user_ids=mentioned,
        ),
        # Acting on a request is not the same as caring about its thread.
        auto_follow=False,
    )


def _describe(req: ItemRequest, *, vendor: bool = True) -> str:
    qty = Decimal(str(req.quantity)).normalize()
    qty_text = f"{qty:f}"
    what = f"{qty_text} × {_product_name(req.product)}"
    if not vendor:
        return what
    name = req.vendor.name if req.vendor else "the vendor"
    return f"{what} from {name}"


def _mark_approved(req: ItemRequest, actor_id: UUID) -> None:
    req.state = ItemRequestState.approved
    req.approved_by_id = actor_id
    req.approved_at = datetime.now(UTC)
    req.rejected_by_id = None
    req.rejected_at = None


def _stock_short(req: ItemRequest, held: Decimal, can_order: bool) -> HTTPException:
    """The refusal that makes the screen ask (Nii, 2026-10-20): the shelf holds
    less than was asked, so the approver chooses whether the rest is bought.
    It names the product and the vendor, so the dialog can say what each
    choice does ("puts 7 on a draft RFQ to VWR", 2026-10-21)."""
    quantity = Decimal(str(req.quantity))
    have = (
        f"Only {_qty_text(held)} of {_qty_text(quantity)}"
        if held > 0
        else (f"None of {_qty_text(quantity)}")
    )
    return HTTPException(
        status.HTTP_409_CONFLICT,
        {
            "code": "stock_short",
            "message": f"{have} in stock for {req.name}. Choose whether to order the rest.",
            "name": req.name,
            "held": str(held),
            "quantity": str(quantity),
            "can_order": can_order,
            "product_name": _product_name(req.product),
            "vendor_name": req.vendor.name if req.vendor else None,
        },
    )


def _qty_text(value) -> str:
    return f"{Decimal(str(value)).normalize():f}"


def approve_item_request(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID,
    request_id: UUID,
    rest: str | None = None,
) -> ItemRequest:
    """Approve, taking from stock first (stock_link.py).

    When the shelf holds less than was asked, the approver chooses (Nii,
    2026-10-20): `rest="order"` issues what is there and puts the rest on an
    RFQ; `rest="stock_only"` issues what is there and buys nothing. Without a
    choice such an approval is refused with code "stock_short" and nothing
    changes, so the screen can ask. "PO on approval" is a choice made in
    advance: the rest is ordered without asking. A product Inventory does not
    track is approved as before and bought through Create RFQ."""
    from .purchase_link import create_rfqs, sync_from_purchase
    from .stock_link import (
        _chain,
        _info,
        describe_hold,
        eligible,
        keep_only_held,
        measure,
    )

    req = get_item_request(db, company_id, request_id)
    if req.state not in _APPROVABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{req.name} is {STATE_LABELS[req.state].lower()}; only a submitted "
            "or rejected request can be approved.",
        )
    perms = actor_perms(db, actor_id)
    if rest == "order" and not perms.order:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Only an approver who places orders may order the rest.",
        )

    stock_line = None
    if eligible(db, req):
        # Goods already received for earlier requests are held for them
        # first, so they never read as free to this one.
        sync_from_purchase(db, company_id)
        db.refresh(req)
        _mark_approved(req, actor_id)
        try:
            measure(db, req, actor_id)
        except HTTPException as exc:
            # Inventory could not open an issue (no warehouse, say): the
            # request is approved and bought, as before stock first.
            db.rollback()
            db.refresh(req)
            _mark_approved(req, actor_id)
            stock_line = f"Stock was not checked: {exc.detail}"
        else:
            quantity = Decimal(str(req.quantity))
            held = Decimal(str(req.qty_from_stock))
            if held < quantity and not req.auto_create_po:
                if rest is None:
                    db.rollback()
                    raise _stock_short(req, held, perms.order)
                if rest == "stock_only":
                    if held <= 0:
                        db.rollback()
                        raise HTTPException(
                            status.HTTP_409_CONFLICT,
                            f"Nothing is in stock for {req.name}; order it instead.",
                        )
                    keep_only_held(db, req)
                    req.stock_only = True
                    req.state = ItemRequestState.to_issue
    else:
        _mark_approved(req, actor_id)
    safe_commit(db)
    db.refresh(req)

    if req.issue_picking_id is not None:
        info = _info(_chain(db, req.issue_picking_id))
        stock_line = describe_hold(req, info.picking_name if info else None)
    # Nothing comes from the vendor when nothing is bought.
    bought = req.state != ItemRequestState.to_issue
    body = f"{req.name} approved: {_describe(req, vendor=bought)}."
    if stock_line:
        body = f"{body} {stock_line}"
    _notify(db, req, actor_id=actor_id, body=body, mention=True)

    if (
        (rest == "order" or req.auto_create_po)
        and req.state == ItemRequestState.approved
        and to_order(req) > 0
    ):
        # The approver's "order the rest", or Odoo's "Auto Create PO upon
        # Approval" chosen in advance. The approval stands whatever happens to
        # the RFQ; if purchase refuses (no price, vendor not flagged), the
        # reason is posted where the approver will read it.
        result = create_rfqs(db, company_id=company_id, actor_id=actor_id, ids=[req.id])
        for skipped in result.skipped:
            _notify(
                db,
                req,
                actor_id=actor_id,
                body=f"No RFQ was raised on approval: {skipped.reason}",
                mention=False,
            )
        db.refresh(req)
    return req


def _release_stock(db: Session, req: ItemRequest) -> None:
    """Let go of what the request's issue holds, before a rejection or a
    deletion. Refused once part of it has been issued."""
    if req.issue_picking_id is None:
        return
    from .stock_link import release

    refusal = release(db, req)
    if refusal:
        raise HTTPException(status.HTTP_409_CONFLICT, refusal)


def reject_item_request(
    db: Session,
    *,
    company_id: UUID,
    actor_id: UUID,
    request_id: UUID,
    reason: str | None,
) -> ItemRequest:
    req = get_item_request(db, company_id, request_id)
    if req.state not in _REJECTABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{req.name} is {STATE_LABELS[req.state].lower()}; only a submitted, "
            "approved or ready-to-issue request can be rejected.",
        )
    _release_stock(db, req)
    req.state = ItemRequestState.rejected
    req.rejected_by_id = actor_id
    req.rejected_at = datetime.now(UTC)
    req.approved_by_id = None
    req.approved_at = None
    safe_commit(db)
    db.refresh(req)
    body = f"{req.name} rejected: {_describe(req)}."
    if reason and reason.strip():
        body = f"{body} Reason: {reason.strip()}"
    _notify(db, req, actor_id=actor_id, body=body, mention=True)
    return req


# ── Archive / delete ──────────────────────────────────────────────────────────


def set_archived(
    db: Session, *, company_id: UUID, request_id: UUID, archived: bool
) -> ItemRequest:
    req = get_item_request(db, company_id, request_id)
    req.is_active = not archived
    safe_commit(db)
    db.refresh(req)
    return req


def delete_item_request(
    db: Session, *, company_id: UUID, actor_id: UUID, request_id: UUID
) -> None:
    req = get_item_request(db, company_id, request_id)
    if req.state in LOCKED_STATES:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{req.name} is {STATE_LABELS[req.state].lower()} and cannot be "
            "deleted; archive it instead.",
        )
    _release_stock(db, req)
    db.delete(req)
    safe_commit(db)


# ── Bulk ──────────────────────────────────────────────────────────────────────


def bulk_apply(
    db: Session, *, company_id: UUID, ids: list[UUID], action
) -> BulkActionResponse:
    """Run `action(request_id)` over the ids, one commit each, and report the
    rows it refused by name and reason. A board that approves twelve requests
    should not fail all twelve because one is already on a purchase order."""
    done = 0
    skipped: list[BulkSkipped] = []
    for request_id in ids:
        req = (
            db.query(ItemRequest)
            .filter(ItemRequest.id == request_id, ItemRequest.company_id == company_id)
            .first()
        )
        if req is None:
            skipped.append(
                BulkSkipped(id=request_id, name="?", reason="Item request not found")
            )
            continue
        name = req.name
        try:
            action(request_id)
            done += 1
        except HTTPException as exc:
            db.rollback()
            detail = exc.detail
            if isinstance(detail, dict):
                # An approval short of stock: the figures come along, so the
                # board can ask the approver about all of them at once.
                skipped.append(
                    BulkSkipped(
                        id=request_id,
                        name=name,
                        reason=str(detail.get("message", detail)),
                        code=detail.get("code"),
                        held=detail.get("held"),
                        quantity=detail.get("quantity"),
                        product_name=detail.get("product_name"),
                        vendor_name=detail.get("vendor_name"),
                    )
                )
            else:
                skipped.append(
                    BulkSkipped(id=request_id, name=name, reason=str(detail))
                )
    return BulkActionResponse(done=done, skipped=skipped)
