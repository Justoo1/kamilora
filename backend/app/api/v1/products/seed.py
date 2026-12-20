"""Seed default UoM categories, UoMs, and product categories per company.

The UoM seed is a faithful port of `modules/uom/data/uom_data.xml` (§4.15 /
PROD-101d): 5 categories and 22 units of measure with the EXACT Odoo factor
semantics (``1 reference unit = factor * this unit``; a ``factor_inv`` in the
source is stored as its inverse). All seeded rows are flagged ``is_seed`` so
they cannot be deleted (archive instead).
"""

import logging
from decimal import Decimal

from sqlalchemy.orm import Session

from api.v1.company.models import Company

from .models import Pricelist, ProductCategory, UoM, UoMCategory

logger = logging.getLogger(__name__)

_PUBLIC_PRICELIST = "Public Pricelist"


def _factor(value: str) -> Decimal:
    return Decimal(str(value))


def _factor_inv(value: str) -> Decimal:
    """Store the inverse of a source `factor_inv` (bigger units)."""
    return Decimal(1) / Decimal(str(value))


# (name, uom_type, factor)  — factor already resolved to Odoo's `factor` field.
_DEFAULT_UOM_CATEGORIES = [
    {
        "name": "Unit",
        "uoms": [
            {"name": "Units", "uom_type": "reference", "factor": _factor("1.0")},
            {"name": "Dozens", "uom_type": "bigger", "factor": _factor_inv("12")},
        ],
    },
    {
        "name": "Weight",
        "uoms": [
            {"name": "kg", "uom_type": "reference", "factor": _factor("1")},
            {"name": "g", "uom_type": "smaller", "factor": _factor("1000")},
            {"name": "t", "uom_type": "bigger", "factor": _factor_inv("1000")},
            {"name": "lb", "uom_type": "smaller", "factor": _factor("2.20462")},
            {"name": "oz", "uom_type": "smaller", "factor": _factor("35.274")},
        ],
    },
    {
        "name": "Working Time",
        "uoms": [
            {"name": "Days", "uom_type": "reference", "factor": _factor("1.0")},
            {"name": "Hours", "uom_type": "smaller", "factor": _factor("8.0")},
        ],
    },
    {
        "name": "Length / Distance",
        "uoms": [
            {"name": "m", "uom_type": "reference", "factor": _factor("1.0")},
            {"name": "km", "uom_type": "bigger", "factor": _factor_inv("1000")},
            {"name": "cm", "uom_type": "smaller", "factor": _factor("100")},
            {"name": "in", "uom_type": "smaller", "factor": _factor("39.3701")},
            {"name": "ft", "uom_type": "smaller", "factor": _factor("3.28084")},
            {"name": "mi", "uom_type": "bigger", "factor": _factor_inv("1609.34")},
        ],
    },
    {
        "name": "Volume",
        "uoms": [
            {"name": "L", "uom_type": "reference", "factor": _factor("1.0")},
            {"name": "m³", "uom_type": "bigger", "factor": _factor_inv("1000")},
            {"name": "fl oz (US)", "uom_type": "smaller", "factor": _factor("33.814")},
            {"name": "qt (US)", "uom_type": "smaller", "factor": _factor("1.05669")},
            {
                "name": "gal (US)",
                "uom_type": "bigger",
                "factor": _factor_inv("3.78541"),
            },
            {"name": "in³", "uom_type": "smaller", "factor": _factor("61.0237")},
            {"name": "ft³", "uom_type": "bigger", "factor": _factor_inv("28.3168")},
        ],
    },
]

# Product categories: one undeletable generic root (is_seed), and it is the ONLY
# category a tenant starts with — matching Odoo base data
# (`product/data/product_data.xml`, which defines just `product_category_all`).
#
# "Saleable" and "Expenses" used to be seeded alongside it. They are Odoo *demo*
# data, not defaults, and every tenant's real tree looks nothing like them — so
# they were furniture a user had to delete before building their own. Everything
# hangs off the root instead, and the tree is the tenant's to shape.
#
# Named "Default", not Odoo's "All". "All" reads as a filter — the row you click
# to clear a selection — rather than as the category a product lands in when
# nobody chose one, which is what it actually is. It is the only word on the
# screen that has to explain itself, so it says what it does.
_ROOT_CATEGORY = "Default"

# What it used to be called. A tenant that already has this root gets it
# renamed rather than a second one created beside it.
_LEGACY_ROOT_CATEGORIES = ("All",)


def seed_products_defaults(db: Session) -> None:
    companies = db.query(Company).all()
    for company in companies:
        _seed_for_company(db, company.id)
        _seed_root_category_for_company(db, company.id)
        _seed_pricelist_for_company(db, company.id)
        _repair_valuation_accounts_for_company(db, company.id)
    db.commit()


def seed_products_for_company(db: Session, company_id) -> None:
    """One company's units, root category and pricelist (idempotent)."""
    _seed_for_company(db, company_id)
    _seed_root_category_for_company(db, company_id)
    _seed_pricelist_for_company(db, company_id)
    _repair_valuation_accounts_for_company(db, company_id)
    db.commit()


def _repair_valuation_accounts_for_company(db: Session, company_id) -> None:
    """Fill the blanks on any category that is Automated but has no accounts.

    Valuation used to be settable from a screen that did not fill the accounts,
    so a tenant can be carrying a category that is Automated with a null Stock
    Valuation account. Nothing shows it: every configuration screen reads fine,
    and the failure surfaces later as a refused receipt naming a category the
    operator never touched.

    Both write paths backfill now, so this only repairs what predates that. It
    touches a blank and nothing else — a category the tenant deliberately
    pointed at its own account keeps it, and a Manual category is left alone
    because it has nothing to post.
    """
    from api.v1.products.models import ProductCategory
    from api.v1.products.services import resolve_default_valuation_accounts

    from .services import VALUATION_ACCOUNT_CODES

    broken = (
        db.query(ProductCategory)
        .filter(
            ProductCategory.company_id == company_id,
            ProductCategory.stock_valuation.is_(True),
        )
        .all()
    )
    if not broken:
        return

    defaults = None
    for category in broken:
        missing = [f for f in VALUATION_ACCOUNT_CODES if getattr(category, f) is None]
        if not missing:
            continue
        if defaults is None:
            defaults = resolve_default_valuation_accounts(db, company_id)
        for field in missing:
            if defaults.get(field) is not None:
                setattr(category, field, defaults[field])


def _seed_pricelist_for_company(db: Session, company_id) -> None:
    """§4.12 "Public Pricelist" per-tenant seed (PROD-301a, D-2 tenant
    provisioning) — one active row in the tenant default currency,
    idempotent (keyed on company_id + name). Own guard, separate from the
    UoM early-return, so pre-existing tenants get the row too."""
    existing = (
        db.query(Pricelist)
        .filter_by(company_id=company_id, name=_PUBLIC_PRICELIST)
        .first()
    )
    if existing is not None:
        return
    db.add(
        Pricelist(
            company_id=company_id,
            name=_PUBLIC_PRICELIST,
            active=True,
            currency="USD",  # tenant default currency (D-3, USD-only seed)
            is_seed=True,
        )
    )


def _seed_for_company(db: Session, company_id) -> None:
    if db.query(UoMCategory).filter_by(company_id=company_id).first():
        return

    logger.info("Seeding product defaults for company %s", company_id)

    for cat_data in _DEFAULT_UOM_CATEGORIES:
        cat = UoMCategory(
            company_id=company_id,
            name=cat_data["name"],
            active=True,
            is_seed=True,
        )
        db.add(cat)
        db.flush()

        for uom_data in cat_data["uoms"]:
            db.add(
                UoM(
                    company_id=company_id,
                    category_id=cat.id,
                    name=uom_data["name"],
                    factor=uom_data["factor"],
                    rounding=Decimal("0.01"),
                    uom_type=uom_data["uom_type"],
                    active=True,
                    is_seed=True,
                )
            )


def _seed_root_category_for_company(db: Session, company_id) -> None:
    """The generic root gets its own guard, separate from the UoM early-return
    above, so a tenant that predates this seed still picks the row up — the same
    reason ``_seed_pricelist_for_company`` is split out.

    Found by what it *is* — the seeded row with no parent — rather than by its
    name, so renaming it does not make a second one appear beside the first.
    """
    from .services import recompute_complete_name

    existing = (
        db.query(ProductCategory)
        .filter_by(company_id=company_id, is_seed=True)
        .filter(ProductCategory.parent_id.is_(None))
        .first()
    )
    if existing is not None:
        if existing.name in _LEGACY_ROOT_CATEGORIES:
            existing.name = _ROOT_CATEGORY
            # Children store "Parent / Child", so the rename has to reflow the
            # whole subtree or every descendant keeps quoting the old name.
            recompute_complete_name(db, existing)
        return

    root = ProductCategory(company_id=company_id, name=_ROOT_CATEGORY, is_seed=True)
    db.add(root)
    db.flush()
    recompute_complete_name(db, root)
