"""Creating colony records from a purchase order line.

The addon's `action_add_to_test_system` read its once-only flag, created the
animals, then wrote the flag — with nothing in between. Two clicks produced
twice the animals and the only way back was deleting half of them by hand.
"""

import uuid
from datetime import date
from decimal import Decimal

import pytest

from .conftest import ADMIN_GROUPS, BASE, SUPER_USER, _login, _make_role_user


@pytest.fixture
def po_line(db, tms_company, species):
    """A purchase order for six animals, built directly.

    Built through the ORM rather than the purchase API because this suite is
    about what intake does with a line, not about how a line comes to exist —
    and the purchase create path wants taxes, pricelists and a sequence that
    have nothing to do with the rule under test.
    """
    from api.v1.partners.models import Partner
    from api.v1.products.models import ProductTemplate, ProductVariant
    from api.v1.products.seed import seed_products_defaults
    from api.v1.products.services import _default_category, _default_uom
    from api.v1.purchase.models import (
        PurchaseOrder,
        PurchaseOrderLine,
        PurchaseOrderState,
    )
    from api.v1.test_management.models import Sex

    seed_products_defaults(db)
    db.commit()

    uom = _default_uom(db, tms_company.id)
    assert uom is not None, "products seed should provide a default UoM"
    category = _default_category(db, tms_company.id)

    template = ProductTemplate(
        company_id=tms_company.id,
        name="Beagle Dog, male",
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=category.id if category else None,
        is_test_system=True,
        species_id=species.id,
        sex=Sex.male,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(company_id=tms_company.id, product_tmpl_id=template.id)
    db.add(variant)

    vendor = Partner(company_id=tms_company.id, name="Marshall BioResources")
    db.add(vendor)
    db.flush()

    order = PurchaseOrder(
        company_id=tms_company.id,
        name=f"PO-{uuid.uuid4().hex[:6]}",
        vendor_id=vendor.id,
        date_order=date.today(),
        # Confirmed. Intake refuses a draft — a quotation is not a delivery,
        # and minting six animals from one invents a colony nobody has bought.
        state=PurchaseOrderState.purchase,
    )
    db.add(order)
    db.flush()
    line = PurchaseOrderLine(
        company_id=tms_company.id,
        order_id=order.id,
        description="Beagle Dog, male",
        product_id=variant.id,
        product_qty=Decimal("6"),
        price_unit=Decimal("1200"),
        product_uom_id=uom.id,
    )
    db.add(line)
    db.commit()
    db.refresh(line)
    return {"line": line, "order": order, "template": template, "vendor": vendor}


def _intake_headers(client, db, company):
    """Somebody who holds `intake` — the one verb the endpoint needs."""
    return _login(
        client,
        _make_role_user(
            client,
            db,
            company,
            groups=[SUPER_USER],
        ),
    )


def test_a_line_for_six_animals_creates_six(client, db, tms_company, po_line, species):
    headers = _intake_headers(client, db, tms_company)
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 201, response.text
    created = response.json()
    assert len(created) == 6

    # Species, sex and vendor come off the product and the order, and every
    # animal gets its own number — the addon created them all nameless.
    names = {ts["name"] for ts in created}
    assert len(names) == 6, "each animal needs its own ID number"
    for ts in created:
        assert ts["species"]["id"] == str(species.id)
        assert ts["sex"] == "male"
        assert ts["vendor"]["id"] == str(po_line["vendor"].id)
        assert ts["date_of_arrival"] is not None
        # The order's own number, so the animal is found by it on the list.
        assert ts["po_number"] == po_line["order"].name


def test_a_second_attempt_is_refused(client, db, tms_company, po_line):
    """Sequential, so it proves the guard and NOT the lock.

    What makes the guard hold under two simultaneous clicks is that the flag is
    re-read inside `SELECT ... FOR UPDATE` (intake._resolve_line), and a
    single-threaded TestClient cannot demonstrate that. Read this as covering
    the double-click a user actually makes, with the lock as the reason it also
    survives the race.
    """
    headers = _intake_headers(client, db, tms_company)
    first = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert first.status_code == 201, first.text

    second = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert second.status_code == 409, second.text

    # And the colony still holds exactly six, not twelve.
    listing = client.get(f"{BASE}/test-systems?size=100", headers=headers)
    assert listing.status_code == 200, listing.text
    assert len(listing.json()["items"]) == 6


def test_the_preview_says_what_the_button_would_do(client, db, tms_company, po_line):
    """A button that names its consequence and carries the figures is the
    difference between a considered click and a surprise."""
    headers = _intake_headers(client, db, tms_company)
    response = client.get(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["quantity"] == 6
    assert preview["is_test_system"] is True
    assert preview["already_created"] is False
    assert preview["product_name"] == "Beagle Dog, male"
    assert preview["can_create"] is True
    # Live means no reason. A reason that is always filled in stops being read.
    assert preview["blocked_reason"] is None


def test_the_preview_reports_a_line_already_taken_in(client, db, tms_company, po_line):
    headers = _intake_headers(client, db, tms_company)
    client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    preview = client.get(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert preview.json()["already_created"] is True
    assert preview.json()["can_create"] is False
    assert "already been created" in preview.json()["blocked_reason"]


def test_a_product_not_flagged_as_a_test_system_is_refused(
    client, db, tms_company, po_line
):
    po_line["template"].is_test_system = False
    db.commit()

    headers = _intake_headers(client, db, tms_company)
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 422, response.text
    # Quotes the checkbox label on the product form verbatim, so the reader can
    # go and find the thing the message names.
    assert "Is a test system" in response.json()["message"]


def test_a_product_with_no_species_names_the_missing_field(
    client, db, tms_company, po_line
):
    """Species is NOT NULL on a test system. Saying which field is missing
    beats a foreign key error nobody can act on."""
    po_line["template"].species_id = None
    db.commit()

    headers = _intake_headers(client, db, tms_company)
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 422, response.text
    assert "no species set" in response.json()["message"]


def test_a_fractional_quantity_creates_only_whole_animals(
    client, db, tms_company, po_line
):
    """`product_qty` is Numeric because most things are bought by the metre.
    Half an animal is not a thing, and rounding 5.5 up would invent one that
    was never bought."""
    po_line["line"].product_qty = Decimal("5.5")
    db.commit()

    headers = _intake_headers(client, db, tms_company)
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 201, response.text
    assert len(response.json()) == 5


def test_purchase_rights_alone_do_not_grant_intake(client, db, tms_company, po_line):
    """A Purchase Admin holding every purchase verb must not gain the power to
    mint colony records — that is why `intake` is its own verb."""
    headers = _login(
        client,
        _make_role_user(
            client, db, tms_company, groups=[("purchase", "Purchase Admin")]
        ),
    )
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 403, response.text


def test_test_system_rights_alone_do_not_grant_intake(
    client, db, tms_company, po_line, user_headers
):
    """And a technician who records weights all day cannot take in a delivery
    either — `intake` sits with Manager and Admin."""
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=user_headers
    )
    assert response.status_code == 403, response.text


def test_a_foreign_tenant_cannot_take_in_another_tenants_line(
    client, db, other_company, po_line
):
    headers = _login(
        client,
        _make_role_user(
            client,
            db,
            other_company,
            groups=ADMIN_GROUPS,
        ),
    )
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 404, response.text


def test_a_draft_order_cannot_be_taken_in(client, db, tms_company, po_line):
    """Odoo gates its button on the order being locked. Kamilora treats `purchase`
    and `done` alike as confirmed everywhere else it asks, so that is the line
    drawn — but a quotation is still a quotation."""
    from api.v1.purchase.models import PurchaseOrderState

    po_line["order"].state = PurchaseOrderState.draft
    db.commit()

    headers = _intake_headers(client, db, tms_company)
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 422, response.text
    assert "not confirmed yet" in response.json()["message"]


def test_the_preview_says_why_a_draft_order_is_blocked(
    client, db, tms_company, po_line
):
    """The button is replaced by the reason, not just removed. "Nothing here"
    sends somebody hunting through the purchase order to work out what is
    wrong with it."""
    from api.v1.purchase.models import PurchaseOrderState

    po_line["order"].state = PurchaseOrderState.draft
    db.commit()

    headers = _intake_headers(client, db, tms_company)
    preview = client.get(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["can_create"] is False
    assert body["order_state"] == "draft"
    assert "Confirm it" in body["blocked_reason"]
    # Still a test system, and still six of them — the line is fine, the order
    # is not, and the screen should say which.
    assert body["is_test_system"] is True
    assert body["quantity"] == 6


def test_a_locked_order_can_still_be_taken_in(client, db, tms_company, po_line):
    """`done` is Kamilora's locked state and counts as confirmed, the same way the
    purchase module's own guards read it."""
    from api.v1.purchase.models import PurchaseOrderState

    po_line["order"].state = PurchaseOrderState.done
    db.commit()

    headers = _intake_headers(client, db, tms_company)
    response = client.post(
        f"{BASE}/intake/purchase-order-lines/{po_line['line'].id}", headers=headers
    )
    assert response.status_code == 201, response.text
    assert len(response.json()) == 6
