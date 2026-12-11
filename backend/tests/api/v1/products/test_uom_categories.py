"""A unit category is created with its base unit, and keeps it.

Every other unit in a category is measured against its reference unit, and none
can be added until it exists. Creating the two separately left a category that
could take no units, with nothing on screen to say why, so the API now takes
both at once — and will not let the base unit go on its own afterwards.
"""

import uuid

import pytest

from api.v1.products.models import UoM, UoMCategory


@pytest.fixture
def token():
    return uuid.uuid4().hex[:6]


def _create(client, headers, name, base="each", **base_fields):
    return client.post(
        "/products/uom-categories",
        json={"name": name, "reference_uom": {"name": base, **base_fields}},
        headers=headers,
    )


def _units(client, headers, category_id):
    resp = client.get(f"/products/uoms?category_id={category_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def test_a_category_is_created_with_its_base_unit(client, product_admin_headers, token):
    resp = _create(
        client, product_admin_headers, f"sam {token}", f"sergio {token}", rounding="1"
    )
    assert resp.status_code == 201, resp.text

    units = _units(client, product_admin_headers, resp.json()["id"])
    assert [
        (u["name"], u["uom_type"], float(u["factor"]), float(u["rounding"]))
        for u in units
    ] == [(f"sergio {token}", "reference", 1.0, 1.0)]


@pytest.mark.parametrize(
    "body",
    [
        {"name": "No base"},
        {"name": "Blank base", "reference_uom": {"name": "  "}},
        {"name": "   ", "reference_uom": {"name": "each"}},
        {"name": "Zero rounding", "reference_uom": {"name": "each", "rounding": "0"}},
    ],
)
def test_a_category_without_a_proper_base_unit_is_refused(
    client, product_admin_headers, body
):
    resp = client.post(
        "/products/uom-categories", json=body, headers=product_admin_headers
    )
    assert resp.status_code == 422, resp.text


def test_a_refused_category_leaves_no_unit_behind(
    client, db, seeded_company, product_admin_headers, token
):
    assert _create(client, product_admin_headers, f"Twice {token}").status_code == 201

    again = _create(client, product_admin_headers, f"Twice {token}", f"stray {token}")

    assert again.status_code == 409, again.text
    assert f"A unit category named Twice {token} already exists." in again.text
    stray = db.query(UoM).filter_by(company_id=seeded_company.id, name=f"stray {token}")
    assert stray.count() == 0


def test_the_base_unit_cannot_be_deleted_on_its_own(
    client, product_admin_headers, token
):
    cat = _create(
        client, product_admin_headers, f"sam {token}", f"sergio {token}"
    ).json()
    base = _units(client, product_admin_headers, cat["id"])[0]
    bigger = client.post(
        "/products/uoms",
        json={
            "category_id": cat["id"],
            "name": f"megasergio {token}",
            "uom_type": "bigger",
            "factor_inv": "10",
        },
        headers=product_admin_headers,
    )
    assert bigger.status_code == 201, bigger.text

    refused = client.delete(
        f"/products/uoms/{base['id']}", headers=product_admin_headers
    )
    assert refused.status_code == 409, refused.text
    assert f"sergio {token} is the base unit of sam {token}" in refused.text

    # Any other unit can go.
    gone = client.delete(
        f"/products/uoms/{bigger.json()['id']}", headers=product_admin_headers
    )
    assert gone.status_code == 204, gone.text


def test_deleting_a_category_takes_its_units_with_it(
    client, db, product_admin_headers, token
):
    cat = _create(
        client, product_admin_headers, f"Temp {token}", f"temp {token}"
    ).json()

    resp = client.delete(
        f"/products/uom-categories/{cat['id']}", headers=product_admin_headers
    )

    assert resp.status_code == 204, resp.text
    assert db.query(UoM).filter_by(category_id=uuid.UUID(cat["id"])).count() == 0


def test_a_category_products_are_counted_in_cannot_be_deleted(
    client, db, product_admin_headers, token
):
    cat = _create(
        client, product_admin_headers, f"Used {token}", f"used {token}"
    ).json()
    base = _units(client, product_admin_headers, cat["id"])[0]
    product = client.post(
        "/products",
        json={
            "name": f"Counted {token}",
            "uom_id": base["id"],
            "uom_po_id": base["id"],
        },
        headers=product_admin_headers,
    )
    assert product.status_code == 201, product.text

    resp = client.delete(
        f"/products/uom-categories/{cat['id']}", headers=product_admin_headers
    )

    assert resp.status_code == 409, resp.text
    assert f"1 product use units in Used {token}" in resp.text
    assert db.get(UoMCategory, uuid.UUID(cat["id"])) is not None


@pytest.mark.parametrize(
    "fields, message",
    [
        (
            {"uom_type": "bigger", "factor_inv": "10", "rounding": "-0.01"},
            "Rounding must be greater than zero.",
        ),
        (
            {"uom_type": "bigger", "factor_inv": "10", "rounding": "0"},
            "Rounding must be greater than zero.",
        ),
        (
            {"uom_type": "bigger", "factor_inv": "-10"},
            "A unit's size must be greater than zero.",
        ),
        (
            {"uom_type": "smaller", "factor": "-1000"},
            "A unit's size must be greater than zero.",
        ),
    ],
)
def test_a_unit_needs_a_positive_size_and_rounding(
    client, product_admin_headers, token, fields, message
):
    cat = _create(client, product_admin_headers, f"Pos {token}", f"pos {token}").json()

    resp = client.post(
        "/products/uoms",
        json={"category_id": cat["id"], "name": f"bad {token}", **fields},
        headers=product_admin_headers,
    )

    assert resp.status_code == 422, resp.text
    assert message in resp.text


def test_an_edit_cannot_make_the_rounding_negative(
    client, product_admin_headers, token
):
    cat = _create(
        client, product_admin_headers, f"Edit {token}", f"edit {token}"
    ).json()
    base = _units(client, product_admin_headers, cat["id"])[0]

    resp = client.patch(
        f"/products/uoms/{base['id']}",
        json={"rounding": "-1"},
        headers=product_admin_headers,
    )

    assert resp.status_code == 422, resp.text
    assert "Rounding must be greater than zero." in resp.text


def test_a_negative_base_unit_rounding_is_refused(client, product_admin_headers, token):
    resp = _create(client, product_admin_headers, f"Neg {token}", rounding="-0.5")

    assert resp.status_code == 422, resp.text
    assert "Rounding must be greater than zero." in resp.text


def test_a_unit_products_use_says_so_when_refused(client, product_admin_headers, token):
    cat = _create(
        client, product_admin_headers, f"Pack {token}", f"each {token}"
    ).json()
    base = _units(client, product_admin_headers, cat["id"])[0]
    box = client.post(
        "/products/uoms",
        json={
            "category_id": cat["id"],
            "name": f"box {token}",
            "uom_type": "bigger",
            "factor_inv": "10",
        },
        headers=product_admin_headers,
    ).json()
    bought = client.post(
        "/products",
        json={"name": f"Bought {token}", "uom_id": base["id"], "uom_po_id": box["id"]},
        headers=product_admin_headers,
    )
    assert bought.status_code == 201, bought.text

    refused = client.delete(
        f"/products/uoms/{box['id']}", headers=product_admin_headers
    )

    assert refused.status_code == 409, refused.text
    assert (
        f"box {token} cannot be deleted: 1 product is bought in it. "
        "Move those products to another unit first."
    ) in refused.text

    counted = client.post(
        "/products",
        json={"name": f"Counted {token}", "uom_id": box["id"], "uom_po_id": box["id"]},
        headers=product_admin_headers,
    )
    assert counted.status_code == 201, counted.text
    refused = client.delete(
        f"/products/uoms/{box['id']}", headers=product_admin_headers
    )
    assert (
        f"box {token} cannot be deleted: 1 product is counted in it and "
        "1 product is bought in it."
    ) in refused.text
