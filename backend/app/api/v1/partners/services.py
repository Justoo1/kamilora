from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, inspect, or_, select
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.attributes import set_committed_value

from api.v1.users.models import User
from core.db import safe_commit

from .filters import PartnerFilter, PartnerSortField
from .models import Partner, PartnerTagLink, PartnerType
from .schemas import PartnerCreate, PartnerUpdate

# The details an individual takes from its parent company when it is put under
# one. They are copied, not linked: each stays the contact's own to edit, and a
# later change on the company reaches only the contacts still carrying the
# company's old value.
INHERITED_FIELDS = (
    "address_line1",
    "address_line2",
    "city",
    "state",
    "postal_code",
    "country",
    "phone",
    "website",
    "tax_id",
    "currency",
    "payment_terms",
)


def _blank(value) -> bool:
    return value is None or value == ""


def _same(a, b) -> bool:
    return a == b or (_blank(a) and _blank(b))


def _validate_parent(
    db: Session,
    *,
    partner_type: PartnerType,
    parent_id: UUID | None,
    company_id: UUID,
) -> Partner | None:
    if parent_id is None:
        return None
    if partner_type == PartnerType.company:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="parent_id may only be set on individual partners",
        )
    parent = (
        db.query(Partner)
        .filter(Partner.id == parent_id, Partner.company_id == company_id)
        .first()
    )
    if (
        not parent
        or parent.partner_type != PartnerType.company
        or parent.parent_id is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="parent_id must reference a top-level company-type partner in the same tenant",
        )
    return parent


def _validate_pricelist(db: Session, *, pricelist_id: UUID, company_id: UUID) -> None:
    from api.v1.products.models import Pricelist

    active = (
        db.query(Pricelist)
        .filter_by(id=pricelist_id, company_id=company_id, active=True)
        .first()
    )
    if active is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="pricelist_id must reference an active pricelist",
        )


_CHILD_PRICELIST = "The pricelist is managed on the parent company for child contacts."


def _validate_ref_unique(
    db: Session,
    *,
    ref: str | None,
    company_id: UUID,
    exclude_partner_id: UUID | None = None,
) -> None:
    if not ref:
        return
    query = db.query(Partner).filter(
        Partner.company_id == company_id, Partner.ref == ref
    )
    if exclude_partner_id is not None:
        query = query.filter(Partner.id != exclude_partner_id)
    if query.first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Partner ref '{ref}' is already in use within this tenant",
        )


def _validate_user_link(
    db: Session,
    *,
    user_id: UUID | None,
    company_id: UUID,
    exclude_partner_id: UUID | None = None,
) -> None:
    """Enforce that ``user_id`` belongs to this tenant and is not already linked
    to another partner. Shared by ``create_partner`` and ``link_user`` so the
    same guards apply whichever path assigns the link."""
    if user_id is None:
        return
    user = (
        db.query(User).filter(User.id == user_id, User.company_id == company_id).first()
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="User not found in this tenant",
        )
    if user.portal_kind is not None:
        # Portal sign-ins are linked by School → Portal's invitation only.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="That is a family's portal sign-in; it is linked from "
            "School → Portal.",
        )
    query = db.query(Partner).filter(
        Partner.user_id == user_id, Partner.company_id == company_id
    )
    if exclude_partner_id is not None:
        query = query.filter(Partner.id != exclude_partner_id)
    existing = query.first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This user is already linked to partner '{existing.name}'",
        )


def create_partner(db: Session, data: PartnerCreate, *, company_id: UUID) -> Partner:
    parent = _validate_parent(
        db,
        partner_type=data.partner_type,
        parent_id=data.parent_id,
        company_id=company_id,
    )
    _validate_ref_unique(db, ref=data.ref, company_id=company_id)
    _validate_user_link(db, user_id=data.user_id, company_id=company_id)

    values = data.model_dump()
    if parent is not None:
        if data.pricelist_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=_CHILD_PRICELIST,
            )
        # A contact starts with its company's details. What the request sent
        # is kept, blanks included; only the fields it left out are copied.
        for field in INHERITED_FIELDS:
            if field not in data.model_fields_set:
                values[field] = getattr(parent, field)
        # Commercial field (§8.12): the contact follows its company from the
        # start, not from the company's next pricelist change.
        values["pricelist_id"] = parent.pricelist_id
    elif data.pricelist_id is not None:
        _validate_pricelist(db, pricelist_id=data.pricelist_id, company_id=company_id)

    partner = Partner(company_id=company_id, **values)
    db.add(partner)
    safe_commit(db)
    db.refresh(partner)
    return partner


def get_partner(db: Session, partner_id: UUID, *, company_id: UUID) -> Partner:
    partner = (
        db.query(Partner)
        .options(
            joinedload(Partner.tags),
            joinedload(Partner.user),
            joinedload(Partner.parent),
        )
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if not partner:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found"
        )

    children_q = db.query(Partner).filter(
        Partner.parent_id == partner.id, Partner.company_id == company_id
    )
    partner.children_count = children_q.count()
    # Set as loaded, not assigned: assigning the first 20 to the relationship
    # made the next commit (any company edit) unlink every contact past them.
    set_committed_value(
        partner,
        "children",
        children_q.order_by(Partner.created_at.desc()).limit(20).all(),
    )

    # §5.5 resolved pricelist (read-time; children resolve via the parent's
    # commercial value, which propagation keeps in sync).
    from api.v1.products.partner_pricelist import resolve_partner_pricelist

    resolved = resolve_partner_pricelist(db, partner)
    partner.resolved_pricelist_id = resolved.id if resolved else None
    partner.resolved_pricelist_name = resolved.name if resolved else None
    return partner


_SORT_MAP = {
    PartnerSortField.name_asc: Partner.name.asc(),
    PartnerSortField.name_desc: Partner.name.desc(),
    PartnerSortField.created_at_asc: Partner.created_at.asc(),
    PartnerSortField.created_at_desc: Partner.created_at.desc(),
}


def list_partners(
    db: Session,
    *,
    company_id: UUID,
    filter: PartnerFilter,
) -> list[Partner]:
    query = (
        db.query(Partner)
        .options(joinedload(Partner.parent), joinedload(Partner.tags))
        .filter(Partner.company_id == company_id)
    )

    if filter.is_active is not None:
        query = query.filter(Partner.is_active.is_(filter.is_active))
    elif not filter.include_inactive:
        query = query.filter(Partner.is_active.is_(True))

    if filter.type is not None:
        query = query.filter(Partner.partner_type == filter.type)
    if filter.is_customer is not None:
        query = query.filter(Partner.is_customer.is_(filter.is_customer))
    if filter.is_vendor is not None:
        query = query.filter(Partner.is_vendor.is_(filter.is_vendor))
    if filter.country:
        query = query.filter(func.lower(Partner.country) == filter.country.lower())
    if filter.tag_id is not None:
        query = query.join(
            PartnerTagLink, PartnerTagLink.partner_id == Partner.id
        ).filter(PartnerTagLink.tag_id == filter.tag_id)
    if filter.q:
        like = f"%{filter.q}%"
        query = query.filter(
            or_(
                Partner.name.ilike(like),
                Partner.email.ilike(like),
                Partner.ref.ilike(like),
                Partner.tax_id.ilike(like),
            )
        )

    return query.order_by(_SORT_MAP[filter.sort]).all()


def update_partner(
    db: Session,
    partner_id: UUID,
    data: PartnerUpdate,
    *,
    company_id: UUID,
) -> Partner:
    partner = get_partner(db, partner_id, company_id=company_id)

    payload = data.model_dump(exclude_unset=True)

    new_type = payload.get("partner_type", partner.partner_type)
    new_parent = payload.get("parent_id", partner.parent_id)

    if new_type == PartnerType.company and new_parent is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="parent_id may only be set on individual partners",
        )

    if (
        partner.partner_type == PartnerType.company
        and new_type == PartnerType.individual
    ):
        child_count = (
            db.query(Partner)
            .filter(Partner.parent_id == partner.id, Partner.company_id == company_id)
            .count()
        )
        if child_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Reassign {child_count} child contact(s) "
                    "before changing this partner to an individual"
                ),
            )

    new_parent_row = None
    if "parent_id" in payload:
        new_parent_row = _validate_parent(
            db,
            partner_type=new_type,
            parent_id=new_parent,
            company_id=company_id,
        )

    if "ref" in payload:
        _validate_ref_unique(
            db,
            ref=payload["ref"],
            company_id=company_id,
            exclude_partner_id=partner.id,
        )

    # Linking/unlinking a user is a delete-gated operation handled by the
    # dedicated /partners/{id}/link-user endpoints; refuse to do it via PUT so
    # the body can't escalate update → delete. An unchanged value is a no-op.
    if "user_id" in payload and payload["user_id"] != partner.user_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Manage user links via the /partners/{id}/link-user endpoint",
        )
    payload.pop("user_id", None)

    # §4.14 (Phase 2) — partner-pricelist write rules (res_partner.py:35,
    # 44-45), kept surgical:
    if "pricelist_id" in payload:
        if new_parent is not None:
            # Commercial field: children carry no independent value (§8.12).
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=_CHILD_PRICELIST,
            )
        if payload["pricelist_id"] is not None:
            _validate_pricelist(
                db, pricelist_id=payload["pricelist_id"], company_id=company_id
            )
    elif (
        "country" in payload
        and payload["country"] != partner.country
        and partner.pricelist_id is not None
    ):
        # Country change clears a STALE country-derived pricelist so §5.5
        # re-resolves (res_partner.py:35). A manual pick — a pricelist with
        # no country targeting — is kept.
        from api.v1.products.models import pricelist_countries

        stored_codes = {
            row[0]
            for row in db.execute(
                select(pricelist_countries.c.country_code).where(
                    pricelist_countries.c.pricelist_id == partner.pricelist_id
                )
            ).fetchall()
        }
        if stored_codes:
            new_country = (payload["country"] or "").strip().upper()
            new_code = new_country if len(new_country) == 2 else None
            if new_code not in stored_codes:
                payload["pricelist_id"] = None

    if new_parent_row is not None and new_parent_row.id != partner.parent_id:
        # Put under a company, or moved to another: a detail still blank, or
        # still the previous company's, becomes the new company's. One the
        # contact made its own stays, and a field the request sends wins.
        before = partner.parent
        for field in INHERITED_FIELDS:
            if field in payload:
                continue
            mine = getattr(partner, field)
            if _blank(mine) or (
                before is not None and _same(mine, getattr(before, field))
            ):
                payload[field] = getattr(new_parent_row, field)
        payload["pricelist_id"] = new_parent_row.pricelist_id

    # A company's changed details reach the contacts still carrying the old
    # value, as Odoo keeps a contact in step with its company; a contact that
    # changed the field keeps its own.
    cascade = {}
    if partner.partner_type == PartnerType.company:
        cascade = {
            field: getattr(partner, field)
            for field in INHERITED_FIELDS
            if field in payload and not _same(payload[field], getattr(partner, field))
        }

    for field, value in payload.items():
        setattr(partner, field, value)

    if cascade:
        children = db.query(Partner).filter(
            Partner.parent_id == partner.id, Partner.company_id == company_id
        )
        for child in children:
            for field, old in cascade.items():
                if _same(getattr(child, field), old):
                    setattr(child, field, getattr(partner, field))

    # Commercial-field propagation (res_partner.py:44-45): a parent-company
    # pricelist change flows to child contacts.
    if "pricelist_id" in payload and partner.parent_id is None:
        db.query(Partner).filter(
            Partner.parent_id == partner.id, Partner.company_id == company_id
        ).update({"pricelist_id": payload["pricelist_id"]})

    safe_commit(db)
    db.refresh(partner)
    return partner


def get_children(
    db: Session,
    partner_id: UUID,
    *,
    company_id: UUID,
    include_inactive: bool = False,
) -> list[Partner]:
    parent = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if not parent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found"
        )
    if parent.partner_type != PartnerType.company:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Only company-type partners have child contacts",
        )
    q = db.query(Partner).filter(
        Partner.parent_id == parent.id, Partner.company_id == company_id
    )
    if not include_inactive:
        q = q.filter(Partner.is_active.is_(True))
    return q.order_by(Partner.name.asc()).all()


def deactivate_partner(db: Session, partner_id: UUID, *, company_id: UUID) -> Partner:
    partner = get_partner(db, partner_id, company_id=company_id)

    inspector = inspect(db.get_bind())
    if "account_moves" in inspector.get_table_names():
        # The accounting module exists in this deployment — block deactivation
        # if there are posted invoices/bills referencing this partner so that
        # historical accounting links remain valid.
        from sqlalchemy import text

        posted_count = db.execute(
            text(
                "SELECT COUNT(*) FROM account_moves "
                "WHERE partner_id = :pid AND state = 'posted'"
            ),
            {"pid": str(partner.id)},
        ).scalar_one()
        if posted_count and posted_count > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"This partner has {posted_count} posted invoice(s). "
                    "Deactivate after settling outstanding balances."
                ),
            )

    partner.is_active = False
    safe_commit(db)
    db.refresh(partner)
    return partner


def activate_partner(db: Session, partner_id: UUID, *, company_id: UUID) -> Partner:
    """Restore a deactivated partner.

    The inverse of ``deactivate_partner``, and gated on the same right, so
    archiving is one capability rather than a one-way door: before this existed
    nothing could set ``is_active`` back to True — ``PartnerUpdate`` has no such
    field — so a deactivated partner was unreachable through the UI (NAP-199).

    None of deactivation's guards apply in reverse. The posted-invoice check
    exists to stop history being orphaned; restoring a partner can only make
    those links valid again.
    """
    partner = get_partner(db, partner_id, company_id=company_id)

    if partner.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This partner is already active",
        )

    partner.is_active = True
    safe_commit(db)
    db.refresh(partner)
    return partner


def link_user(
    db: Session,
    partner_id: UUID,
    user_id: UUID,
    *,
    company_id: UUID,
) -> Partner:
    partner = get_partner(db, partner_id, company_id=company_id)
    if partner.user_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This partner is already linked to a user. "
                "Unlink the existing user first."
            ),
        )
    _validate_user_link(
        db, user_id=user_id, company_id=company_id, exclude_partner_id=partner_id
    )
    partner.user_id = user_id
    safe_commit(db)
    db.refresh(partner)
    return get_partner(db, partner_id, company_id=company_id)


def unlink_user(db: Session, partner_id: UUID, *, company_id: UUID) -> Partner:
    partner = get_partner(db, partner_id, company_id=company_id)
    if partner.user_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This partner has no linked user account",
        )
    linked = db.get(User, partner.user_id)
    if linked is not None and linked.portal_kind is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is the guardian's portal sign-in. Switch it off in "
            "School → Portal instead.",
        )
    partner.user_id = None
    safe_commit(db)
    db.refresh(partner)
    return get_partner(db, partner_id, company_id=company_id)


def set_partner_tags(
    db: Session,
    partner_id: UUID,
    tag_ids: list[UUID],
    *,
    company_id: UUID,
) -> Partner:
    from .models import PartnerTag, PartnerTagLink

    partner = get_partner(db, partner_id, company_id=company_id)

    if tag_ids:
        unique_ids = list({tid for tid in tag_ids})
        valid = (
            db.query(PartnerTag.id)
            .filter(
                PartnerTag.id.in_(unique_ids),
                PartnerTag.company_id == company_id,
            )
            .all()
        )
        valid_ids = {row[0] for row in valid}
        missing = set(unique_ids) - valid_ids
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="One or more tags do not belong to this tenant",
            )
    else:
        unique_ids = []

    db.query(PartnerTagLink).filter(PartnerTagLink.partner_id == partner.id).delete()
    for tid in unique_ids:
        db.add(PartnerTagLink(partner_id=partner.id, tag_id=tid))
    safe_commit(db)
    return get_partner(db, partner_id, company_id=company_id)


# ── Tag CRUD (manage the PartnerTag catalog) ──────────────────────────────────
# Transferred from the standalone partner_tags module so the routes live under
# /partners/tags (where the frontend calls them) and inherit partners RBAC.


def _attach_tag_partner_count(db: Session, tag):
    count = (
        db.query(func.count(PartnerTagLink.partner_id))
        .join(Partner, Partner.id == PartnerTagLink.partner_id)
        .filter(PartnerTagLink.tag_id == tag.id, Partner.is_active.is_(True))
        .scalar()
    )
    tag.partner_count = count or 0
    return tag


def list_tags(db: Session, *, company_id: UUID, q: str | None = None):
    from .models import PartnerTag

    query = db.query(PartnerTag).filter(PartnerTag.company_id == company_id)
    if q:
        query = query.filter(PartnerTag.name.ilike(f"%{q}%"))
    tags = query.order_by(PartnerTag.name.asc()).all()
    for t in tags:
        _attach_tag_partner_count(db, t)
    return tags


def create_tag(db: Session, data, *, company_id: UUID):
    from .models import PartnerTag

    existing = (
        db.query(PartnerTag)
        .filter(PartnerTag.company_id == company_id, PartnerTag.name == data.name)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Tag '{data.name}' already exists",
        )
    tag = PartnerTag(company_id=company_id, **data.model_dump())
    db.add(tag)
    safe_commit(db)
    db.refresh(tag)
    return _attach_tag_partner_count(db, tag)


def update_tag(db: Session, tag_id: UUID, data, *, company_id: UUID):
    from .models import PartnerTag

    tag = (
        db.query(PartnerTag)
        .filter(PartnerTag.id == tag_id, PartnerTag.company_id == company_id)
        .first()
    )
    if not tag:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found"
        )
    payload = data.model_dump(exclude_unset=True)
    if "name" in payload and payload["name"] != tag.name:
        clash = (
            db.query(PartnerTag)
            .filter(
                PartnerTag.company_id == company_id,
                PartnerTag.name == payload["name"],
                PartnerTag.id != tag_id,
            )
            .first()
        )
        if clash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Tag '{payload['name']}' already exists",
            )
    for k, v in payload.items():
        setattr(tag, k, v)
    safe_commit(db)
    db.refresh(tag)
    return _attach_tag_partner_count(db, tag)


def delete_tag(db: Session, tag_id: UUID, *, company_id: UUID) -> None:
    from .models import PartnerTag

    tag = (
        db.query(PartnerTag)
        .filter(PartnerTag.id == tag_id, PartnerTag.company_id == company_id)
        .first()
    )
    if not tag:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found"
        )
    db.delete(tag)  # cascade removes partner_tag_links per ERP-101 schema
    safe_commit(db)
