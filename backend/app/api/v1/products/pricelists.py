"""PROD-301b — pricelist + item CRUD (§4.12/§4.13).

Kept separate from the resolution engine (`pricing.py`, PROD-303a) per the
ticket. Ports the source rules:

- **Item scope hygiene** (product_pricelist.py:541-568): create/write
  force-NULL the target fields outside the chosen ``applied_on`` scope
  (variant level keeps ``product_tmpl_id``), and each level's required
  target is enforced (469-474) → 422.
- **Base-pricelist delete guard** (350-357): a pricelist cannot be deleted
  while any item of ANOTHER pricelist — including archived ones — uses it
  as ``base_pricelist_id`` → 409 naming the blocking pricelist.
- **Items cannot be archived independently** (576-577): ``item.active`` is
  related to ``pricelist.active``; toggling it alone → 422. Archiving a
  pricelist deactivates all its items (stored related column).
- **Cache-bust contract** (569-574): D-4 keeps no computed-price cache in
  v1, so item writes / pricelist archive have nothing to invalidate — if a
  cache ever lands, bust it HERE.
"""

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete as sa_delete
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import safe_commit

from .models import (
    Pricelist,
    PricelistAppliedOn,
    PricelistItem,
    ProductCategory,
    ProductTemplate,
    ProductVariant,
    pricelist_countries,
)
from .schemas import (
    PricelistCreate,
    PricelistItemCreate,
    PricelistItemResponse,
    PricelistItemUpdate,
    PricelistResponse,
    PricelistUpdate,
)

# ISO 3166-1 alpha-2 (D-15). Kept as a constant — the platform carries no
# country entity; partners store free-text countries, pricelists store codes.
ISO_3166_ALPHA2 = frozenset(
    """AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI
    BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO
    CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO
    FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT
    HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY
    KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP
    MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE
    PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH
    SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO
    TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM
    ZW""".split()
)

# §4.13 per-level required target (product_pricelist.py:469-474) and the
# scope-hygiene null map (541-568) — the variant level KEEPS product_tmpl_id.
_REQUIRED_TARGET = {
    "0_product_variant": "product_id",
    "1_product": "product_tmpl_id",
    "2_product_category": "categ_id",
    "3_global": None,
}
_NULLED_FIELDS = {
    "3_global": ("product_id", "product_tmpl_id", "categ_id"),
    "2_product_category": ("product_id", "product_tmpl_id"),
    "1_product": ("product_id", "categ_id"),
    "0_product_variant": ("categ_id",),
}


def _not_found(label: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _validation_error(detail: str):
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _pricelist_or_404(db: Session, company_id: UUID, pricelist_id: UUID) -> Pricelist:
    row = db.query(Pricelist).filter_by(id=pricelist_id, company_id=company_id).first()
    if not row:
        _not_found("Pricelist")
    return row


def _country_codes(db: Session, pricelist_id: UUID) -> list[str]:
    rows = db.execute(
        select(pricelist_countries.c.country_code).where(
            pricelist_countries.c.pricelist_id == pricelist_id
        )
    ).fetchall()
    return sorted(r[0] for r in rows)


def _normalize_country_codes(codes: list[str]) -> list[str]:
    normalized = {code.strip().upper() for code in codes if code and code.strip()}
    invalid = normalized - ISO_3166_ALPHA2
    if invalid:
        _validation_error(
            f"Invalid ISO 3166-1 alpha-2 country code(s): {', '.join(sorted(invalid))}"
        )
    return sorted(normalized)


def _write_country_codes(
    db: Session, company_id: UUID, pricelist_id: UUID, codes: list[str]
) -> None:
    db.execute(
        sa_delete(pricelist_countries).where(
            pricelist_countries.c.pricelist_id == pricelist_id
        )
    )
    if codes:
        db.execute(
            pricelist_countries.insert(),
            [
                {
                    "pricelist_id": pricelist_id,
                    "country_code": code,
                    "company_id": company_id,
                }
                for code in codes
            ],
        )


def _build_pricelist_response(db: Session, row: Pricelist) -> PricelistResponse:
    return PricelistResponse(
        id=row.id,
        name=row.name,
        active=row.active,
        currency=row.currency,
        sequence=row.sequence,
        discount_policy=row.discount_policy.value,
        country_codes=_country_codes(db, row.id),
        is_seed=row.is_seed,
        item_count=len(row.items),
    )


def _build_item_response(item: PricelistItem) -> PricelistItemResponse:
    return PricelistItemResponse(
        id=item.id,
        pricelist_id=item.pricelist_id,
        applied_on=item.applied_on.value,
        product_tmpl_id=item.product_tmpl_id,
        product_id=item.product_id,
        categ_id=item.categ_id,
        min_quantity=item.min_quantity,
        date_start=item.date_start,
        date_end=item.date_end,
        compute_price=item.compute_price.value,
        fixed_price=item.fixed_price,
        percent_price=item.percent_price,
        base=item.base.value,
        base_pricelist_id=item.base_pricelist_id,
        price_discount=item.price_discount,
        price_round=item.price_round,
        price_surcharge=item.price_surcharge,
        price_min_margin=item.price_min_margin,
        price_max_margin=item.price_max_margin,
        active=item.active,
    )


# ── Pricelist CRUD ────────────────────────────────────────────────────────────


def list_pricelists(
    db: Session, company_id: UUID, *, include_archived: bool = False
) -> list[PricelistResponse]:
    query = db.query(Pricelist).filter_by(company_id=company_id)
    if not include_archived:
        query = query.filter(Pricelist.active.is_(True))
    rows = query.order_by(Pricelist.sequence, Pricelist.created_at).all()
    return [_build_pricelist_response(db, r) for r in rows]


def get_pricelist(
    db: Session, company_id: UUID, pricelist_id: UUID
) -> PricelistResponse:
    return _build_pricelist_response(
        db, _pricelist_or_404(db, company_id, pricelist_id)
    )


def create_pricelist(
    db: Session, company_id: UUID, data: PricelistCreate
) -> PricelistResponse:
    codes = _normalize_country_codes(data.country_codes)
    row = Pricelist(
        company_id=company_id,
        name=data.name,
        active=data.active,
        currency=(data.currency or "USD").upper(),  # tenant currency default (D-3)
        sequence=data.sequence,
        discount_policy=data.discount_policy,
    )
    db.add(row)
    db.flush()
    _write_country_codes(db, company_id, row.id, codes)
    safe_commit(db)
    db.refresh(row)
    return _build_pricelist_response(db, row)


def update_pricelist(
    db: Session, company_id: UUID, pricelist_id: UUID, data: PricelistUpdate
) -> PricelistResponse:
    row = _pricelist_or_404(db, company_id, pricelist_id)
    payload = data.model_dump(exclude_unset=True)
    codes = payload.pop("country_codes", None)
    if "currency" in payload and payload["currency"]:
        payload["currency"] = payload["currency"].upper()
    for key, value in payload.items():
        setattr(row, key, value)
    if "active" in payload:
        # item.active is RELATED to pricelist.active (stored) — §4.13.
        for item in row.items:
            item.active = row.active
        # Cache-bust hook (product_pricelist.py:569-574): no computed-price
        # cache exists in v1 (D-4) — bust it here if one ever lands.
    if codes is not None:
        _write_country_codes(db, company_id, row.id, _normalize_country_codes(codes))
    safe_commit(db)
    db.refresh(row)
    return _build_pricelist_response(db, row)


def delete_pricelist(db: Session, company_id: UUID, pricelist_id: UUID) -> None:
    row = _pricelist_or_404(db, company_id, pricelist_id)
    # Guard (product_pricelist.py:350-357): sees ARCHIVED referencing items
    # of OTHER pricelists (D-6c).
    blocker = (
        db.query(PricelistItem)
        .filter(
            PricelistItem.company_id == company_id,
            PricelistItem.base_pricelist_id == pricelist_id,
            PricelistItem.pricelist_id != pricelist_id,
        )
        .first()
    )
    if blocker is not None:
        blocking_name = blocker.pricelist.name if blocker.pricelist else "?"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "You cannot delete this pricelist: pricelist "
                f"'{blocking_name}' uses it as a formula base."
            ),
        )
    db.delete(row)
    safe_commit(db)


# ── Item CRUD (scope hygiene, §4.13) ──────────────────────────────────────────


def _apply_scope_hygiene(db: Session, company_id: UUID, values: dict) -> dict:
    """Force-null out-of-scope targets and enforce the per-level required
    target (product_pricelist.py:469-474, 541-568)."""
    applied_on = values.get("applied_on")
    if applied_on is None:
        return values
    if isinstance(applied_on, PricelistAppliedOn):
        applied_on = applied_on.value
    if applied_on not in _REQUIRED_TARGET:
        _validation_error(f"Unknown applied_on level: {applied_on}")

    for field in _NULLED_FIELDS[applied_on]:
        values[field] = None

    required = _REQUIRED_TARGET[applied_on]
    if required and not values.get(required):
        _validation_error(f"A '{applied_on}' rule requires {required} to be set.")

    # Tenant-scoped target existence.
    checks = (
        ("product_tmpl_id", ProductTemplate, "Product"),
        ("product_id", ProductVariant, "Variant"),
        ("categ_id", ProductCategory, "Category"),
    )
    for field, model, label in checks:
        target_id = values.get(field)
        if target_id is not None:
            exists = (
                db.query(model.id)
                .filter_by(id=target_id, company_id=company_id)
                .first()
            )
            if exists is None:
                _not_found(label)
    return values


def list_pricelist_items(
    db: Session, company_id: UUID, pricelist_id: UUID
) -> list[PricelistItemResponse]:
    pricelist = _pricelist_or_404(db, company_id, pricelist_id)
    items = sorted(
        pricelist.items,
        key=lambda i: (
            i.applied_on.value,
            -(i.min_quantity or 0),
            i.created_at.isoformat() if i.created_at else "",
        ),
    )
    return [_build_item_response(i) for i in items]


def create_pricelist_item(
    db: Session, company_id: UUID, pricelist_id: UUID, data: PricelistItemCreate
) -> PricelistItemResponse:
    pricelist = _pricelist_or_404(db, company_id, pricelist_id)
    values = _apply_scope_hygiene(db, company_id, data.model_dump())
    if values.get("base_pricelist_id") == pricelist_id:
        _validation_error("A rule cannot chain to its own pricelist.")
    item = PricelistItem(
        company_id=company_id,
        pricelist_id=pricelist_id,
        active=pricelist.active,  # related column (§4.13)
        **values,
    )
    db.add(item)
    safe_commit(db)
    db.refresh(item)
    return _build_item_response(item)


def update_pricelist_item(
    db: Session,
    company_id: UUID,
    pricelist_id: UUID,
    item_id: UUID,
    data: PricelistItemUpdate,
) -> PricelistItemResponse:
    pricelist = _pricelist_or_404(db, company_id, pricelist_id)
    item = (
        db.query(PricelistItem)
        .filter_by(id=item_id, pricelist_id=pricelist_id, company_id=company_id)
        .first()
    )
    if not item:
        _not_found("Pricelist item")
    payload = data.model_dump(exclude_unset=True)

    if "active" in payload:
        # Items cannot be archived (or unarchived) independently —
        # product_pricelist.py:576-577.
        if payload["active"] != pricelist.active:
            _validation_error(
                "Pricelist items cannot be archived independently; archive "
                "the pricelist instead."
            )
        payload.pop("active")

    if payload.get("base_pricelist_id") == pricelist_id:
        _validation_error("A rule cannot chain to its own pricelist.")

    # Hygiene runs against the RESULTING state (merge current + payload).
    if "applied_on" in payload or any(
        f in payload for f in ("product_id", "product_tmpl_id", "categ_id")
    ):
        merged = {
            "applied_on": payload.get("applied_on", item.applied_on.value),
            "product_id": payload.get("product_id", item.product_id),
            "product_tmpl_id": payload.get("product_tmpl_id", item.product_tmpl_id),
            "categ_id": payload.get("categ_id", item.categ_id),
        }
        merged = _apply_scope_hygiene(db, company_id, merged)
        payload.update(merged)

    for key, value in payload.items():
        setattr(item, key, value)
    safe_commit(db)
    db.refresh(item)
    return _build_item_response(item)


def delete_pricelist_item(
    db: Session, company_id: UUID, pricelist_id: UUID, item_id: UUID
) -> None:
    item = (
        db.query(PricelistItem)
        .filter_by(id=item_id, pricelist_id=pricelist_id, company_id=company_id)
        .first()
    )
    if not item:
        _not_found("Pricelist item")
    db.delete(item)
    safe_commit(db)
