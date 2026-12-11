"""The Test System Products tab reads the product catalogue through this
module: only the flagged products are listed, and one is found by name to be
added — the whole catalogue is never loaded (Nii, 2026-10-06)."""

import uuid

from api.v1.products.models import ProductTemplate, ProductType, UoM, UoMCategory

from .conftest import BASE


def _unit(db, company_id):
    row = db.query(UoM).filter_by(company_id=company_id).first()
    if row is None:
        category = UoMCategory(company_id=company_id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(category)
        db.flush()
        row = UoM(company_id=company_id, category_id=category.id, name="Units")
        db.add(row)
        db.commit()
    return row


def _product(db, company_id, name, *, flagged=False, species_id=None):
    unit = _unit(db, company_id)
    row = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        uom_id=unit.id,
        uom_po_id=unit.id,
        is_test_system=flagged,
        species_id=species_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_only_flagged_products_are_listed(
    client, db, manager_headers, tms_company, species
):
    _product(db, tms_company.id, "Pipette tips")
    _product(db, tms_company.id, "Marmoset, male", flagged=True, species_id=species.id)
    _product(db, tms_company.id, "Beagle, female", flagged=True)

    response = client.get(f"{BASE}/test-system-products", headers=manager_headers)
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [r["name"] for r in rows] == ["Beagle, female", "Marmoset, male"]
    marmoset = rows[1]
    assert marmoset["species"] == {"id": str(species.id), "name": "Beagle Dog"}
    assert rows[0]["species"] is None


def test_a_product_is_found_by_name(client, db, manager_headers, tms_company):
    _product(db, tms_company.id, "Pipette tips")
    _product(db, tms_company.id, "Marmoset, male", flagged=True)

    by_name = client.get(
        f"{BASE}/product-options", headers=manager_headers, params={"q": "marm"}
    ).json()
    assert [r["name"] for r in by_name] == ["Marmoset, male"]
    assert (
        by_name[0]["is_test_system"] is True
    )  # offered as "already listed", not hidden

    other = client.get(
        f"{BASE}/product-options", headers=manager_headers, params={"q": "tips"}
    ).json()
    assert [r["name"] for r in other] == ["Pipette tips"]


def test_the_tab_needs_configure_and_stays_within_the_tenant(
    client, db, user_headers, manager_headers, other_company
):
    _product(db, other_company.id, "Their marmoset", flagged=True)
    assert (
        client.get(f"{BASE}/test-system-products", headers=user_headers).status_code
        == 403
    )
    assert (
        client.get(f"{BASE}/test-system-products", headers=manager_headers).json() == []
    )
    assert (
        client.get(
            f"{BASE}/product-options", headers=manager_headers, params={"q": "their"}
        ).json()
        == []
    )
