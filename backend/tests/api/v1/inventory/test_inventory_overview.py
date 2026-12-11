"""Operation-type cards on the Inventory Overview (NAP-157).

The three counts are judgement calls, so they are pinned here rather than left
to be inferred from the query:

* **process**   — ``state IN (draft, confirmed)``. Draft counts.
* **late**      — open, and scheduled before *today*. By calendar day, not by
  clock: ``scheduled_date`` defaults to ``now()``, so a to-the-second rule would
  mark a receipt late the moment someone created it.
* **backorder** — open, and ``backorder_id IS NOT NULL``.

Pickings are built directly in the DB here. Going through the API would be more
end-to-end but ``state`` is derived from moves and never accepted from a
request, so there is no way to ask the API for a `done` picking dated last week
— which is exactly the case that has to be excluded.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from api.v1.inventory.models import (
    PickingState,
    PickingTypeCode,
    StockPicking,
    StockPickingType,
)
from tests.api.v1.inventory.conftest import picking_type_sequence_id


@pytest.fixture
def new_operation_type(db, seeded_company, seeded_inventory):
    """Mint a fresh incoming operation type, on the tenant's default warehouse.

    Every counting test below gets its own type. The tenant is shared across
    this module and pickings are not rolled back between tests, so asserting on
    the seeded Receipts type would mean asserting on everything every earlier
    test happened to leave behind. Counts are grouped BY type, so a type nobody
    else touches gives each test exact numbers.
    """
    seeded = (
        db.query(StockPickingType)
        .filter_by(company_id=seeded_company.id, code=PickingTypeCode.incoming)
        .first()
    )

    def _make(name_prefix="Receipts"):
        suffix = uuid.uuid4().hex[:5].upper()
        row = StockPickingType(
            company_id=seeded_company.id,
            name=f"{name_prefix} {suffix}",
            code=PickingTypeCode.incoming,
            sequence=50,
            sequence_code=f"I{suffix[:3]}",
            warehouse_id=seeded_inventory.id,
            default_location_src_id=seeded.default_location_src_id,
            default_location_dest_id=seeded.default_location_dest_id,
            sequence_id=picking_type_sequence_id(
                db, seeded_company.id, f"I{suffix[:3]}"
            ),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


@pytest.fixture
def own_type(new_operation_type):
    return new_operation_type()


@pytest.fixture
def make_picking(db, seeded_company, seeded_inventory):
    """Build a picking with an exact state, date and backorder link."""
    warehouse = seeded_inventory

    def _make(
        picking_type,
        *,
        state=PickingState.draft,
        days_ago=0,
        backorder_of=None,
        company_id=None,
    ):
        row = StockPicking(
            company_id=company_id or seeded_company.id,
            name=f"T/{uuid.uuid4().hex[:8].upper()}",
            picking_type_id=picking_type.id,
            picking_type_code=picking_type.code,
            state=state,
            location_id=picking_type.default_location_src_id or warehouse.lot_stock_id,
            location_dest_id=picking_type.default_location_dest_id
            or warehouse.lot_stock_id,
            scheduled_date=datetime.now(UTC) - timedelta(days=days_ago),
            backorder_id=backorder_of.id if backorder_of else None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    return _make


def _card(resp, picking_type_id):
    for row in resp.json():
        if row["picking_type_id"] == str(picking_type_id):
            return row
    raise AssertionError(f"no card for {picking_type_id} in {resp.json()}")


def _overview(client, headers):
    resp = client.get("/inventory/overview", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp


# ── Shape ─────────────────────────────────────────────────────────────────────


def test_one_card_per_operation_type(
    client, db, seeded_company, inventory_admin_headers, seeded_inventory
):
    resp = _overview(client, inventory_admin_headers)
    expected = (
        db.query(StockPickingType).filter_by(company_id=seeded_company.id).count()
    )
    assert len(resp.json()) == expected
    assert expected > 0, "the seed should have given this tenant operation types"


def test_a_type_with_no_transfers_reads_zero_rather_than_vanishing(
    client, own_type, inventory_admin_headers
):
    """AC: a tenant with no transfers sees zeroes, not an error or an empty
    page. An inner join would have dropped these rows entirely."""
    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["process_count"] == 0
    assert card["late_count"] == 0
    assert card["backorder_count"] == 0


def test_the_card_names_its_operation_type_and_warehouse(
    client, own_type, inventory_admin_headers, seeded_inventory
):
    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["name"] == own_type.name
    assert card["code"] == own_type.code.value
    assert card["warehouse_name"] == seeded_inventory.name


def test_an_operator_can_read_the_overview(
    client, inventory_user_headers, seeded_inventory
):
    """It is the landing page — gating it on `configure` would leave an operator
    with a blank dashboard."""
    assert (
        client.get("/inventory/overview", headers=inventory_user_headers).status_code
        == 200
    )


def test_the_overview_is_not_open_to_anonymous_callers(client, seeded_inventory):
    assert client.get("/inventory/overview").status_code in (401, 403)


# ── process ───────────────────────────────────────────────────────────────────


def test_draft_and_confirmed_both_count_as_to_process(
    client, own_type, make_picking, inventory_admin_headers
):
    make_picking(own_type, state=PickingState.draft)
    make_picking(own_type, state=PickingState.confirmed)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["process_count"] == 2


def test_done_and_cancelled_are_excluded(
    client, own_type, make_picking, inventory_admin_headers
):
    make_picking(own_type, state=PickingState.done)
    make_picking(own_type, state=PickingState.cancel)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["process_count"] == 0


# ── late ──────────────────────────────────────────────────────────────────────


def test_an_overdue_open_transfer_is_late(
    client, own_type, make_picking, inventory_admin_headers
):
    make_picking(own_type, state=PickingState.confirmed, days_ago=3)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["late_count"] == 1
    assert card["process_count"] == 1, "late transfers are still to-process"


def test_something_scheduled_today_is_not_late(
    client, own_type, make_picking, inventory_admin_headers
):
    """The calendar-day rule, and the reason for it: this picking is scheduled
    `now()`, which is already in the past by the time the query runs."""
    make_picking(own_type, state=PickingState.draft, days_ago=0)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["late_count"] == 0
    assert card["process_count"] == 1


def test_a_transfer_finished_late_is_not_counted(
    client, own_type, make_picking, inventory_admin_headers
):
    """Otherwise the number never falls, and the card stops being a to-do."""
    make_picking(own_type, state=PickingState.done, days_ago=10)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["late_count"] == 0


# ── backorder ─────────────────────────────────────────────────────────────────


def test_an_open_backorder_is_counted(
    client, own_type, make_picking, inventory_admin_headers
):
    original = make_picking(own_type, state=PickingState.done)
    make_picking(own_type, state=PickingState.confirmed, backorder_of=original)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["backorder_count"] == 1
    assert card["process_count"] == 1, (
        "the original is done; only the backorder is open"
    )


def test_a_completed_backorder_is_not_counted(
    client, own_type, make_picking, inventory_admin_headers
):
    original = make_picking(own_type, state=PickingState.done)
    make_picking(own_type, state=PickingState.done, backorder_of=original)

    card = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert card["backorder_count"] == 0


# ── tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenants_transfers_are_not_counted(
    client,
    db,
    fresh_company,
    own_type,
    make_picking,
    inventory_admin_headers,
    other_tenant_headers,
):
    """The join filters company_id on BOTH sides; this is what would catch it
    if that were ever relaxed."""
    make_picking(own_type, state=PickingState.confirmed, days_ago=5)

    ours = _card(_overview(client, inventory_admin_headers), own_type.id)
    assert ours["process_count"] == 1

    # The other tenant sees its own operation types only, and none of our counts.
    theirs = _overview(client, other_tenant_headers).json()
    assert all(row["picking_type_id"] != str(own_type.id) for row in theirs)
    assert all(row["process_count"] == 0 for row in theirs)


# ── the click-through the cards rely on ───────────────────────────────────────


def test_the_transfer_board_can_filter_to_one_operation_type(
    client, db, seeded_company, own_type, make_picking, inventory_admin_headers
):
    """The card's process count links to the list filtered by type, so the list
    has to actually support that filter."""
    code = f"R{uuid.uuid4().hex[:3].upper()}"
    other_type = StockPickingType(
        company_id=seeded_company.id,
        name=f"Returns {uuid.uuid4().hex[:4]}",
        code=PickingTypeCode.incoming,
        sequence=9,
        sequence_code=code,
        warehouse_id=own_type.warehouse_id,
        default_location_src_id=own_type.default_location_src_id,
        default_location_dest_id=own_type.default_location_dest_id,
        sequence_id=picking_type_sequence_id(db, seeded_company.id, code),
    )
    db.add(other_type)
    db.commit()
    db.refresh(other_type)

    mine = make_picking(own_type, state=PickingState.draft)
    theirs = make_picking(other_type, state=PickingState.draft)

    resp = client.get(
        f"/inventory/receipts?picking_type_id={own_type.id}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    names = {row["name"] for row in resp.json()["items"]}
    assert mine.name in names
    assert theirs.name not in names


def test_an_unknown_operation_type_filter_matches_nothing(
    client, own_type, make_picking, inventory_admin_headers
):
    """Same rule as the partner filter: the board is a view, not a place to
    discover that something was deleted."""
    make_picking(own_type, state=PickingState.draft)

    resp = client.get(
        f"/inventory/receipts?picking_type_id={uuid.uuid4()}",
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []
