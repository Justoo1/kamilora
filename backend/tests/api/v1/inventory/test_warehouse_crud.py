"""Warehouses and operation types as things people create (NAP-142).

The seed still hands every new company a warehouse. What these pin down is
that it is no longer the only way to get one — and that a warehouse created
through the API is a real, usable warehouse, not a shell.
"""

import uuid

import pytest

from api.v1.inventory.models import (
    LocationUsage,
    PickingTypeCode,
    StockLocation,
    StockPickingType,
    StockWarehouse,
)
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from tests.api.v1.inventory.conftest import with_counterparty


@pytest.fixture
def uom(db, seeded_company):
    row = db.query(UoM).filter_by(company_id=seeded_company.id).first()
    if row is None:
        cat = UoMCategory(company_id=seeded_company.id, name=f"C{uuid.uuid4().hex[:6]}")
        db.add(cat)
        db.flush()
        row = UoM(company_id=seeded_company.id, category_id=cat.id, name="Units")
        db.add(row)
        db.commit()
    return row


@pytest.fixture
def widget(db, seeded_company, uom, seeded_inventory):
    template = ProductTemplate(
        company_id=seeded_company.id,
        name=f"W {uuid.uuid4().hex[:5]}",
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=seeded_company.id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


def _code():
    """Unique per test — the suite shares one tenant and codes must not clash.

    6 hex chars, not 3: this is drawn ~20 times per run against one tenant, and
    4096 values collide often enough to fail a run at random. Warehouse.code is
    String(8), so "W" + 6 is the widest that still fits.
    """
    return f"W{uuid.uuid4().hex[:6].upper()}"


def _create(client, headers, code=None, name="Lab Store"):
    return client.post(
        "/inventory/warehouses",
        json={"name": name, "code": code or _code()},
        headers=headers,
    )


# ── Creating scaffolds a working warehouse ───────────────────────────────────


def test_creating_a_warehouse_builds_its_locations_and_operation_types(
    client, db, seeded_company, inventory_admin_headers, seeded_inventory
):
    """AC — code LAB gives LAB, LAB/Stock, LAB/Input and two operation types."""
    code = _code()
    resp = _create(client, inventory_admin_headers, code=code)
    assert resp.status_code == 201, resp.text
    body = resp.json()

    view = db.query(StockLocation).filter_by(id=body["view_location_id"]).first()
    stock = db.query(StockLocation).filter_by(id=body["lot_stock_id"]).first()
    wh_input = (
        db.query(StockLocation).filter_by(id=body["wh_input_stock_loc_id"]).first()
    )

    assert view.name == code
    assert view.usage == LocationUsage.view
    assert stock.complete_name == f"{code}/Stock"
    assert wh_input.complete_name == f"{code}/Input"
    assert stock.usage == LocationUsage.internal

    types = (
        db.query(StockPickingType).filter_by(warehouse_id=uuid.UUID(body["id"])).all()
    )
    assert {t.code for t in types} == {
        PickingTypeCode.incoming,
        PickingTypeCode.outgoing,
    }
    assert body["in_type_id"] is not None
    assert body["out_type_id"] is not None


def test_the_scaffolded_types_point_at_the_shared_virtual_locations(
    client, db, inventory_admin_headers, seeded_inventory
):
    """Every warehouse trades with the same global Vendors and Customers."""
    body = _create(client, inventory_admin_headers).json()

    in_type = db.query(StockPickingType).filter_by(id=body["in_type_id"]).first()
    out_type = db.query(StockPickingType).filter_by(id=body["out_type_id"]).first()

    source = (
        db.query(StockLocation).filter_by(id=in_type.default_location_src_id).first()
    )
    dest = (
        db.query(StockLocation).filter_by(id=out_type.default_location_dest_id).first()
    )

    assert source.usage == LocationUsage.supplier
    assert source.company_id is None
    assert dest.usage == LocationUsage.customer
    assert dest.company_id is None


def test_stock_can_be_received_into_a_warehouse_created_through_the_api(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    """The Definition of Done, in one test.

    A warehouse nobody seeded, receiving real stock, numbered from its own code.
    """
    code = _code()
    warehouse = _create(client, inventory_admin_headers, code=code).json()
    in_type = db.query(StockPickingType).filter_by(id=warehouse["in_type_id"]).first()

    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": str(in_type.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "6"}],
            }
        ),
        headers=inventory_admin_headers,
    )
    assert receipt.status_code == 201, receipt.text
    assert receipt.json()["name"] == f"{code}/IN/00001"

    done = client.post(
        f"/inventory/receipts/{receipt.json()['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done"


def test_the_first_warehouse_is_the_default_and_later_ones_are_not(
    client, db, fresh_company, other_tenant_headers
):
    """A tenant with nothing gets its first warehouse marked default."""
    first = _create(client, other_tenant_headers, name="First").json()
    second = _create(client, other_tenant_headers, name="Second").json()

    assert first["is_default"] is True
    assert second["is_default"] is False


# ── Codes ────────────────────────────────────────────────────────────────────


def test_a_duplicate_code_is_refused(client, inventory_admin_headers, seeded_inventory):
    """AC — codes prefix every reference, so two the same is two documents
    called the same thing."""
    code = _code()
    assert _create(client, inventory_admin_headers, code=code).status_code == 201

    resp = _create(client, inventory_admin_headers, code=code)
    assert resp.status_code == 422, resp.text
    assert code in resp.json()["message"]


def test_a_code_is_upper_cased(client, inventory_admin_headers, seeded_inventory):
    code = _code()
    resp = client.post(
        "/inventory/warehouses",
        json={"name": "Lower", "code": code.lower()},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["code"] == code


def test_renaming_the_code_renames_the_location_tree(
    client, db, inventory_admin_headers, seeded_inventory
):
    body = _create(client, inventory_admin_headers).json()
    new_code = _code()

    resp = client.patch(
        f"/inventory/warehouses/{body['id']}",
        json={"code": new_code},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    db.expire_all()
    stock = db.query(StockLocation).filter_by(id=body["lot_stock_id"]).first()
    assert stock.complete_name == f"{new_code}/Stock"


def test_renaming_a_sequence_code_does_not_renumber_existing_transfers(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    """Edge case — a reference records what happened; it is not a formula."""
    code = _code()
    warehouse = _create(client, inventory_admin_headers, code=code).json()
    in_type = db.query(StockPickingType).filter_by(id=warehouse["in_type_id"]).first()

    first = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": str(in_type.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    assert first["name"] == f"{code}/IN/00001"

    client.patch(
        f"/inventory/picking-types/{in_type.id}",
        json={"sequence_code": "RECV"},
        headers=inventory_admin_headers,
    )

    unchanged = client.get(
        f"/inventory/receipts/{first['id']}", headers=inventory_admin_headers
    ).json()
    assert unchanged["name"] == f"{code}/IN/00001"

    second = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": str(in_type.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    assert second["name"] == f"{code}/RECV/00002"


# ── Deleting ─────────────────────────────────────────────────────────────────


def test_an_empty_warehouse_can_be_deleted(
    client, db, inventory_admin_headers, seeded_inventory
):
    body = _create(client, inventory_admin_headers).json()

    resp = client.delete(
        f"/inventory/warehouses/{body['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 204, resp.text

    assert db.query(StockWarehouse).filter_by(id=body["id"]).first() is None
    assert db.query(StockLocation).filter_by(id=body["lot_stock_id"]).first() is None


def test_a_warehouse_with_transfers_cannot_be_deleted(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    """AC — refused, naming what is in the way."""
    body = _create(client, inventory_admin_headers).json()
    in_type = db.query(StockPickingType).filter_by(id=body["in_type_id"]).first()

    client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": str(in_type.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "2"}],
            }
        ),
        headers=inventory_admin_headers,
    )

    resp = client.delete(
        f"/inventory/warehouses/{body['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 409, resp.text
    assert "transfer" in resp.json()["message"].lower()


def test_a_warehouse_holding_stock_cannot_be_deleted(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    body = _create(client, inventory_admin_headers).json()
    in_type = db.query(StockPickingType).filter_by(id=body["in_type_id"]).first()

    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": str(in_type.id),
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "3"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    client.post(
        f"/inventory/receipts/{receipt['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )

    resp = client.delete(
        f"/inventory/warehouses/{body['id']}", headers=inventory_admin_headers
    )
    assert resp.status_code == 409, resp.text


# ── Operation types ──────────────────────────────────────────────────────────


def test_an_operation_type_can_be_edited(
    client, inventory_admin_headers, seeded_inventory
):
    warehouse = _create(client, inventory_admin_headers).json()

    updated = client.patch(
        f"/inventory/picking-types/{warehouse['in_type_id']}",
        json={"name": "Goods In", "sequence_code": "GI"},
        headers=inventory_admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Goods In"
    assert updated.json()["sequence_code"] == "GI"
    assert updated.json()["warehouse_name"] == warehouse["name"]


def test_a_warehouse_can_hold_two_types_in_the_same_direction(
    client, inventory_admin_headers, seeded_inventory
):
    """Odoo's model — Receipts and Returns are both incoming."""
    warehouse = _create(client, inventory_admin_headers).json()

    resp = client.post(
        "/inventory/picking-types",
        json={
            "name": "Returns",
            "code": "incoming",
            "warehouse_id": warehouse["id"],
            "sequence_code": "RET",
            "default_location_dest_id": warehouse["lot_stock_id"],
        },
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["sequence_code"] == "RET"

    listed = client.get(
        "/inventory/picking-types", headers=inventory_admin_headers
    ).json()["items"]
    incoming = [
        t
        for t in listed
        if t["warehouse_id"] == warehouse["id"] and t["code"] == "incoming"
    ]
    assert {t["name"] for t in incoming} == {"Receipts", "Returns"}


def test_two_types_cannot_share_a_sequence_code(
    client, inventory_admin_headers, seeded_inventory
):
    """What actually has to be unique.

    Each type keeps its own counter, so two coded IN would both issue
    WH/IN/00001 and collide on the picking name mid-transfer.
    """
    warehouse = _create(client, inventory_admin_headers).json()

    resp = client.post(
        "/inventory/picking-types",
        json={
            "name": "Returns",
            "code": "incoming",
            "warehouse_id": warehouse["id"],
            "sequence_code": "IN",
        },
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "already uses the code IN" in resp.json()["message"]


def test_renaming_a_code_onto_a_taken_one_is_refused(
    client, inventory_admin_headers, seeded_inventory
):
    warehouse = _create(client, inventory_admin_headers).json()

    resp = client.patch(
        f"/inventory/picking-types/{warehouse['out_type_id']}",
        json={"sequence_code": "IN"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_a_second_incoming_type_numbers_its_own_documents(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    """Two counters, two reference series, no collision."""
    code = _code()
    warehouse = _create(client, inventory_admin_headers, code=code).json()

    returns = client.post(
        "/inventory/picking-types",
        json={
            "name": "Returns",
            "code": "incoming",
            "warehouse_id": warehouse["id"],
            "sequence_code": "RET",
            "default_location_dest_id": warehouse["lot_stock_id"],
        },
        headers=inventory_admin_headers,
    ).json()

    def receive(type_id):
        return client.post(
            "/inventory/receipts",
            json=with_counterparty(
                {
                    "picking_type_id": type_id,
                    "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
                }
            ),
            headers=inventory_admin_headers,
        ).json()["name"]

    assert receive(warehouse["in_type_id"]) == f"{code}/IN/00001"
    assert receive(returns["id"]) == f"{code}/RET/00001"
    assert receive(warehouse["in_type_id"]) == f"{code}/IN/00002"


def test_an_operation_type_with_transfers_cannot_be_deleted(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    warehouse = _create(client, inventory_admin_headers).json()
    in_type_id = warehouse["in_type_id"]

    client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": in_type_id,
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
            }
        ),
        headers=inventory_admin_headers,
    )

    resp = client.delete(
        f"/inventory/picking-types/{in_type_id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 409, resp.text


# ── Permissions & tenancy ────────────────────────────────────────────────────


def test_creating_a_warehouse_needs_configure(
    client, inventory_user_headers, seeded_inventory
):
    """An operator who receives goods all day does not reshape the warehouse."""
    resp = _create(client, inventory_user_headers)
    assert resp.status_code == 403, resp.text


def test_reading_warehouses_needs_only_read(
    client, inventory_user_headers, seeded_inventory
):
    """Module rule (NAP-136): a GET never demands write rights."""
    assert (
        client.get("/inventory/warehouses", headers=inventory_user_headers).status_code
        == 200
    )
    assert (
        client.get(
            "/inventory/picking-types", headers=inventory_user_headers
        ).status_code
        == 200
    )


def test_another_tenants_warehouse_is_404(
    client, inventory_admin_headers, other_tenant_headers, seeded_inventory
):
    body = _create(client, inventory_admin_headers).json()

    resp = client.get(
        f"/inventory/warehouses/{body['id']}", headers=other_tenant_headers
    )
    assert resp.status_code == 404, resp.text


def test_the_seed_still_gives_a_new_company_a_warehouse(db, fresh_company):
    """AC — creating a company still gets one automatically."""
    from api.v1.inventory.seed import seed_inventory_defaults

    seed_inventory_defaults(db)

    warehouses = db.query(StockWarehouse).filter_by(company_id=fresh_company.id).all()
    assert len(warehouses) == 1
    assert warehouses[0].is_default is True


# ── The issued counter ───────────────────────────────────────────────────────


def test_the_counter_can_be_moved_forward_for_a_migration(
    client, db, inventory_admin_headers, widget, seeded_inventory
):
    """References ran to 4500 in the old system, so the next one continues.

    Safe because a picking's name is a stored string fixed at creation —
    moving the counter cannot touch a document that already exists.
    """
    code = _code()
    warehouse = _create(client, inventory_admin_headers, code=code).json()

    resp = client.patch(
        f"/inventory/picking-types/{warehouse['in_type_id']}",
        json={"sequence_number": 4500},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    receipt = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": warehouse["in_type_id"],
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()
    assert receipt["name"] == f"{code}/IN/04501"


def test_the_counter_cannot_be_moved_backward(
    client, inventory_admin_headers, widget, seeded_inventory
):
    """The one genuinely unsafe direction: it re-issues numbers that exist,
    and the collision would land on a failed transfer rather than here."""
    warehouse = _create(client, inventory_admin_headers).json()

    for _ in range(2):
        client.post(
            "/inventory/receipts",
            json=with_counterparty(
                {
                    "picking_type_id": warehouse["in_type_id"],
                    "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
                }
            ),
            headers=inventory_admin_headers,
        )

    resp = client.patch(
        f"/inventory/picking-types/{warehouse['in_type_id']}",
        json={"sequence_number": 1},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 422, resp.text
    assert "already issued 2" in resp.json()["message"]


def test_moving_the_counter_leaves_existing_references_alone(
    client, inventory_admin_headers, widget, seeded_inventory
):
    code = _code()
    warehouse = _create(client, inventory_admin_headers, code=code).json()

    first = client.post(
        "/inventory/receipts",
        json=with_counterparty(
            {
                "picking_type_id": warehouse["in_type_id"],
                "moves": [{"product_id": str(widget.id), "product_uom_qty": "1"}],
            }
        ),
        headers=inventory_admin_headers,
    ).json()

    client.patch(
        f"/inventory/picking-types/{warehouse['in_type_id']}",
        json={"sequence_number": 900},
        headers=inventory_admin_headers,
    )

    unchanged = client.get(
        f"/inventory/receipts/{first['id']}", headers=inventory_admin_headers
    ).json()
    assert unchanged["name"] == f"{code}/IN/00001"
