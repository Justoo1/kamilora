"""Bulk product import: template, preview, then the good rows created.

The decisions pinned here:

* an Internal Reference that already exists is **skipped** (so is one repeated
  further down the same file);
* a category that does not exist puts the product **in Default itself** —
  nothing is created, and the preview names what was not found;
* good rows are imported and bad rows are **left out**, each with its reason —
  even a row the database refuses at the last moment;
* the preview writes nothing.

The tenant is shared and never rolled back, so every test names its products
and categories with a run token.
"""

import csv
import io
import uuid
from decimal import Decimal

import pytest
from openpyxl import Workbook, load_workbook

from api.v1.products.models import (
    ProductCategory,
    ProductSupplier,
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)

from .conftest import _login, _make_role_user

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

HEADER = [
    "Name",
    "Internal Reference",
    "Barcode",
    "Product Type",
    "Track Inventory",
    "Tracking",
    "Category",
    "Unit of Measure",
    "Sales Price",
    "Cost",
    "Units per Batch",
]


# ── Fixtures and helpers ──────────────────────────────────────────────────────


@pytest.fixture
def token():
    return uuid.uuid4().hex[:8]


@pytest.fixture
def units(db, seeded_company):
    """The tenant's "Units", made if the shared tenant has none yet."""
    uom = db.query(UoM).filter_by(company_id=seeded_company.id, name="Units").first()
    if uom is None:
        cat = UoMCategory(
            company_id=seeded_company.id, name=f"Unit {uuid.uuid4().hex[:6]}"
        )
        db.add(cat)
        db.flush()
        uom = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(uom)
        db.commit()
    return uom


@pytest.fixture
def default_category(db, seeded_company):
    from api.v1.products.services import _default_category

    root = _default_category(db, seeded_company.id)
    if root is None:
        root = ProductCategory(
            company_id=seeded_company.id,
            name="Default",
            complete_name="Default",
            is_seed=True,
        )
        db.add(root)
        db.commit()
    return root


@pytest.fixture
def inventory_user_headers(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("inventory", "Inventory User")]
    )
    return _login(client, creds)


def _xlsx(rows) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _csv(rows, delimiter=",", bom=False) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter)
    for row in rows:
        writer.writerow(row)
    text = out.getvalue()
    return (("﻿" if bom else "") + text).encode("utf-8")


def _send(client, headers, url, content, filename="products.xlsx"):
    mime = XLSX if filename.endswith(".xlsx") else "text/csv"
    return client.post(url, files={"file": (filename, content, mime)}, headers=headers)


def _preview(client, headers, content, filename="products.xlsx"):
    resp = _send(client, headers, "/products/import/preview", content, filename)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _import(client, headers, content, filename="products.xlsx"):
    resp = _send(client, headers, "/products/import", content, filename)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _template(db, company_id, name):
    return (
        db.query(ProductTemplate)
        .filter_by(company_id=company_id, name=name)
        .one_or_none()
    )


def _existing(db, company_id, units, *, name, code=None, barcode=None):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        uom_id=units.id,
        uom_po_id=units.id,
    )
    db.add(template)
    db.flush()
    db.add(
        ProductVariant(
            company_id=company_id,
            product_tmpl_id=template.id,
            active=True,
            default_code=code,
            barcode=barcode,
        )
    )
    db.commit()
    return template


# ── The template ──────────────────────────────────────────────────────────────


def test_the_template_has_the_columns_and_this_tenants_categories(
    client, db, seeded_company, product_admin_headers, token, default_category
):
    cat = ProductCategory(
        company_id=seeded_company.id,
        name=f"Tpl {token}",
        complete_name=f"Tpl {token}",
    )
    db.add(cat)
    db.commit()

    resp = client.get("/products/import/template", headers=product_admin_headers)

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith(XLSX)
    book = load_workbook(io.BytesIO(resp.content))
    products = book["Products"]
    header = [c.value for c in products[1]]
    assert header[0] == "Name *"
    assert "Internal Reference" in header and "Vendor Price" in header
    listed = [
        row[0]
        for row in book["Your categories, units, vendors"].iter_rows(values_only=True)
    ]
    assert f"Tpl {token}" in listed


def test_the_filled_in_template_imports_as_it_stands(
    client, db, seeded_company, product_admin_headers, units, default_category
):
    """The example row the template ships with is itself a valid product."""
    template = client.get("/products/import/template", headers=product_admin_headers)
    preview = _preview(client, product_admin_headers, template.content)

    assert preview["errors"] == 0, preview["rows"]
    assert preview["total_rows"] == 1


# ── The preview ───────────────────────────────────────────────────────────────


def test_the_preview_counts_every_row_and_writes_nothing(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    _existing(db, seeded_company.id, units, name=f"Old {token}", code=f"OLD-{token}")
    rows = [
        HEADER,
        [
            f"New {token}",
            f"NEW-{token}",
            None,
            "Goods",
            "Yes",
            "None",
            None,
            "Units",
            10,
            6,
            None,
        ],
        [
            f"Dup {token}",
            f"OLD-{token}",
            None,
            "Goods",
            "Yes",
            None,
            None,
            "Units",
            1,
            1,
            None,
        ],
        [
            f"Twice {token}",
            f"NEW-{token}",
            None,
            "Goods",
            None,
            None,
            None,
            None,
            1,
            1,
            None,
        ],
        [
            f"Bad {token}",
            f"BAD-{token}",
            None,
            "Goods",
            None,
            None,
            None,
            "Crates",
            1,
            1,
            None,
        ],
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))

    assert preview["imported"] is False
    assert (preview["to_create"], preview["to_skip"], preview["errors"]) == (1, 2, 1)
    by_row = {r["row"]: r for r in preview["rows"]}
    assert by_row[3]["messages"] == [f"Internal Reference OLD-{token} already exists."]
    assert by_row[4]["messages"] == [
        f"Internal Reference NEW-{token} is already on row 2."
    ]
    assert "Crates" in by_row[5]["messages"][0]
    assert _template(db, seeded_company.id, f"New {token}") is None


def test_headings_are_matched_loosely_and_unknown_ones_are_reported(
    client, product_admin_headers, units, token, default_category
):
    rows = [
        ["product name *", "SKU", "Price", "Colour"],
        [f"Loose {token}", f"L-{token}", "4.50", "Blue"],
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))

    assert preview["to_create"] == 1
    assert preview["ignored_columns"] == ["Colour"]
    assert preview["rows"][0]["default_code"] == f"L-{token}"


def test_an_imported_product_starts_with_no_stock(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    """Opening stock is zero: an import makes products, and nothing has been
    received yet. A quantity column is reported as ignored, never booked."""
    from api.v1.inventory.models import StockMove, StockQuant

    rows = [
        ["Name", "Track Inventory", "Quantity On Hand"],
        [f"Fresh {token}", "yes", "40"],
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))
    assert preview["ignored_columns"] == ["Quantity On Hand"]

    _import(client, product_admin_headers, _xlsx(rows))

    template = _template(db, seeded_company.id, f"Fresh {token}")
    assert template.is_storable
    variant_ids = [
        v.id for v in db.query(ProductVariant).filter_by(product_tmpl_id=template.id)
    ]
    quants = db.query(StockQuant).filter(StockQuant.product_id.in_(variant_ids))
    moves = db.query(StockMove).filter(StockMove.product_id.in_(variant_ids))
    assert quants.count() == 0
    assert moves.count() == 0


# ── Importing ─────────────────────────────────────────────────────────────────


def test_the_import_creates_the_good_rows_as_described(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    rows = [
        HEADER,
        [
            f"Tips {token}",
            f"TIP-{token}",
            f"B{token}",
            "Goods",
            "Yes",
            "Batch",
            None,
            "Units",
            "12.50",
            "7.25",
            96,
        ],
        [
            f"Setup fee {token}",
            None,
            None,
            "Service",
            None,
            None,
            None,
            None,
            50,
            None,
            None,
        ],
        [
            f"Broken {token}",
            None,
            None,
            "Goods",
            None,
            "Serial",
            None,
            "Nope",
            1,
            1,
            None,
        ],
    ]

    result = _import(client, product_admin_headers, _xlsx(rows))

    assert result["imported"] is True
    assert (result["to_create"], result["errors"]) == (2, 1)
    tips = _template(db, seeded_company.id, f"Tips {token}")
    assert tips is not None
    assert tips.is_storable is True
    assert tips.tracking == ProductTracking.lot
    assert tips.list_price == Decimal("12.5")
    assert tips.units_per_batch == Decimal("96")
    assert tips.categ_id == default_category.id
    variant = db.query(ProductVariant).filter_by(product_tmpl_id=tips.id).one()
    assert variant.default_code == f"TIP-{token}"
    assert variant.barcode == f"B{token}"
    assert variant.standard_price == Decimal("7.25")

    fee = _template(db, seeded_company.id, f"Setup fee {token}")
    assert fee.type == ProductType.service
    # Blank Track Inventory on a service means No, not Yes.
    assert fee.is_storable is False
    assert _template(db, seeded_company.id, f"Broken {token}") is None
    created = {
        r["name"]: r["product_id"] for r in result["rows"] if r["action"] == "create"
    }
    assert created[f"Tips {token}"] == str(tips.id)


def test_an_unknown_category_puts_the_product_in_default(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    """No category is created by an import. The names that matched nothing
    are listed once each, so a typo is caught before anything is written."""

    def row(name, category):
        return [name, None, None, None, None, None, category, None, 1, 1, None]

    rows = [
        HEADER,
        row(f"A {token}", f"Reagents {token}"),
        row(f"B {token}", f"reagents {token}"),
        row(f"C {token}", f"Media {token} / Agar"),
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))

    assert preview["errors"] == 0
    assert preview["unknown_categories"] == [
        f"Media {token} / Agar",
        f"Reagents {token}",
    ]
    default_path = default_category.complete_name or default_category.name
    assert preview["rows"][0]["category"] == default_path
    assert preview["rows"][0]["messages"] == [
        f"Category “Reagents {token}” not found — goes into {default_path}."
    ]

    _import(client, product_admin_headers, _xlsx(rows))

    for name in (f"A {token}", f"B {token}", f"C {token}"):
        assert _template(db, seeded_company.id, name).categ_id == default_category.id
    created = (
        db.query(ProductCategory)
        .filter(
            ProductCategory.company_id == seeded_company.id,
            ProductCategory.name.ilike(f"%{token}%"),
        )
        .count()
    )
    assert created == 0


def test_an_existing_category_is_found_by_name_or_path(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    cat = ProductCategory(
        company_id=seeded_company.id,
        name=f"Glass {token}",
        parent_id=default_category.id,
        complete_name=f"{default_category.complete_name} / Glass {token}",
    )
    db.add(cat)
    db.commit()
    rows = [
        HEADER,
        [
            f"By name {token}",
            None,
            None,
            None,
            None,
            None,
            f"glass {token}",
            None,
            1,
            1,
            None,
        ],
        [
            f"By path {token}",
            None,
            None,
            None,
            None,
            None,
            f"Default / Glass {token}",
            None,
            1,
            1,
            None,
        ],
    ]

    result = _import(client, product_admin_headers, _xlsx(rows))

    assert result["unknown_categories"] == []
    for name in (f"By name {token}", f"By path {token}"):
        assert _template(db, seeded_company.id, name).categ_id == cat.id


def test_a_name_two_categories_share_asks_for_the_path(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    for parent in ("One", "Two"):
        db.add(
            ProductCategory(
                company_id=seeded_company.id,
                name=f"Shared {token}",
                complete_name=f"{parent} {token} / Shared {token}",
            )
        )
    db.commit()
    rows = [
        HEADER,
        [
            f"X {token}",
            None,
            None,
            None,
            None,
            None,
            f"Shared {token}",
            None,
            1,
            1,
            None,
        ],
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))

    assert preview["errors"] == 1
    assert "Use the full path" in preview["rows"][0]["messages"][0]


def test_inventory_rules_are_checked_per_row(
    client, product_admin_headers, units, token, default_category
):
    rows = [
        HEADER,
        [f"S {token}", None, None, "Service", "Yes", None, None, None, 1, 1, None],
        [f"T {token}", None, None, "Goods", "No", "Serial", None, None, 1, 1, None],
        [f"N {token}", None, None, "Goods", None, None, None, None, -3, 1, None],
        [f"Q {token}", None, None, "Gadget", None, None, None, None, 1, 1, None],
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))

    messages = [r["messages"][0] for r in preview["rows"]]
    assert preview["errors"] == 4
    assert "service cannot track inventory" in messages[0]
    assert "needs Track Inventory set to Yes" in messages[1]
    assert "Sales Price cannot be negative" in messages[2]
    assert "Product Type" in messages[3]


def test_a_barcode_is_refused_when_taken_or_repeated(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    _existing(db, seeded_company.id, units, name=f"Has {token}", barcode=f"BC{token}")
    rows = [
        HEADER,
        [f"One {token}", None, f"BC{token}", None, None, None, None, None, 1, 1, None],
        [f"Two {token}", None, f"NB{token}", None, None, None, None, None, 1, 1, None],
        [
            f"Three {token}",
            None,
            f"NB{token}",
            None,
            None,
            None,
            None,
            None,
            1,
            1,
            None,
        ],
    ]

    preview = _preview(client, product_admin_headers, _xlsx(rows))

    actions = [r["action"] for r in preview["rows"]]
    assert actions == ["error", "create", "error"]
    assert "already belongs to another product" in preview["rows"][0]["messages"][0]
    assert "already on row 3" in preview["rows"][2]["messages"][0]


def test_a_vendor_price_is_added_with_the_product(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    from api.v1.partners.models import Partner

    vendor = Partner(
        company_id=seeded_company.id, name=f"Supplier {token}", is_vendor=True
    )
    db.add(vendor)
    db.commit()
    rows = [
        ["Name", "Vendor", "Vendor Price", "Vendor Product Code", "Lead Time (days)"],
        [f"Bought {token}", f"supplier {token}", "3.40", f"V-{token}", 5],
        [f"Nobody {token}", f"Ghost {token}", 1, None, None],
        [f"Orphan price {token}", None, 2, None, None],
    ]

    result = _import(client, product_admin_headers, _xlsx(rows))

    assert [r["action"] for r in result["rows"]] == ["create", "error", "error"]
    bought = _template(db, seeded_company.id, f"Bought {token}")
    supplier = db.query(ProductSupplier).filter_by(product_tmpl_id=bought.id).one()
    assert supplier.partner_id == vendor.id
    assert supplier.price == Decimal("3.4")
    assert supplier.product_code == f"V-{token}"
    assert supplier.delay == 5
    assert "need a Vendor" in result["rows"][2]["messages"][0]


def test_a_european_csv_reads_as_well_as_an_xlsx(
    client, db, seeded_company, product_admin_headers, units, token, default_category
):
    """Semicolons, a byte-order mark and decimal commas — what Excel writes
    on a machine set to a European locale."""
    content = _csv(
        [["Name", "Sales Price", "Cost"], [f"Euro {token}", "12,50", "7,25"]],
        delimiter=";",
        bom=True,
    )

    _import(client, product_admin_headers, content, filename="products.csv")

    made = _template(db, seeded_company.id, f"Euro {token}")
    assert made.list_price == Decimal("12.5")


def test_one_row_the_database_refuses_does_not_take_the_rest(
    client,
    db,
    seeded_company,
    product_admin_headers,
    units,
    token,
    default_category,
    monkeypatch,
):
    from sqlalchemy.exc import IntegrityError

    from api.v1.products import services

    real = services.insert_product_template

    def flaky(db_, company_id, data):
        if data.name.startswith("Refused"):
            raise IntegrityError("insert", {}, Exception("duplicate barcode"))
        return real(db_, company_id, data)

    monkeypatch.setattr(services, "insert_product_template", flaky)
    rows = [["Name"], [f"Kept {token}"], [f"Refused {token}"], [f"Also kept {token}"]]

    result = _import(client, product_admin_headers, _xlsx(rows))

    assert [r["action"] for r in result["rows"]] == ["create", "error", "create"]
    assert _template(db, seeded_company.id, f"Kept {token}") is not None
    assert _template(db, seeded_company.id, f"Also kept {token}") is not None
    assert _template(db, seeded_company.id, f"Refused {token}") is None


# ── Files that cannot be imported at all ──────────────────────────────────────


@pytest.mark.parametrize(
    ("content", "filename", "says"),
    [
        (b"", "products.csv", "empty"),
        (_csv([["Title", "Price"], ["x", 1]]), "products.csv", "Name column"),
        (_csv([["Name"]]), "products.csv", "no products"),
        (b"PK-old", "products.xls", ".xls"),
        (b"not a zip", "products.xlsx", "not a spreadsheet"),
        (b"%PDF", "products.pdf", ".xlsx or .csv"),
    ],
)
def test_an_unusable_file_is_refused_with_the_reason(
    client, product_admin_headers, content, filename, says
):
    resp = _send(
        client, product_admin_headers, "/products/import/preview", content, filename
    )

    assert resp.status_code == 422, resp.text
    assert says in resp.json()["message"]


def test_a_file_over_the_row_limit_is_refused(client, product_admin_headers):
    from api.v1.products.bulk_import import MAX_ROWS

    rows = [["Name"]] + [[f"P{i}"] for i in range(MAX_ROWS + 1)]
    resp = _send(
        client, product_admin_headers, "/products/import/preview", _csv(rows), "big.csv"
    )

    assert resp.status_code == 422, resp.text
    assert "split it" in resp.json()["message"]


# ── Who can import ────────────────────────────────────────────────────────────


def test_an_inventory_user_can_import(
    client, db, seeded_company, inventory_user_headers, units, token, default_category
):
    """Everyone with an Inventory role — User, Manager or Admin — can."""
    _import(client, inventory_user_headers, _xlsx([["Name"], [f"By user {token}"]]))

    assert _template(db, seeded_company.id, f"By user {token}") is not None


def test_someone_without_create_cannot(client, db, seeded_company):
    creds = _make_role_user(
        client, db, seeded_company, groups=[("users", "Internal User")]
    )
    headers = _login(client, creds)

    resp = _send(client, headers, "/products/import", _xlsx([["Name"], ["x"]]))

    assert resp.status_code == 403, resp.text


# ── Found while building it ───────────────────────────────────────────────────


def test_units_per_batch_given_at_create_is_kept(
    client, db, product_admin_headers, token
):
    """The create schema accepted it and the service dropped it on the floor."""
    resp = client.post(
        "/products",
        json={
            "name": f"Batched {token}",
            "is_storable": True,
            "units_per_batch": "500",
        },
        headers=product_admin_headers,
    )

    assert resp.status_code == 201, resp.text
    made = db.get(ProductTemplate, uuid.UUID(resp.json()["id"]))
    assert made.units_per_batch == Decimal("500")
