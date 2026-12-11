"""Stock issued to a study or a facility room (NAP-213).

A lab issues stock for two reasons the warehouse cares about — a study is using
it, or a room is. Both are attributions on the move, not destinations: the
goods land on the shared Consumption virtual location and are gone.

The test that matters most here is the settlement one. An issue rides on an
ordinary outgoing picking so that reservations, posting and the Deliveries
board all work unchanged — and that same picking type is what makes
``settlement.py`` read it as stock awaiting a customer invoice. No invoice is
ever coming for consumed stock, so it must be excluded, or the reconciliation
report accrues an outstanding balance nobody can clear. That is NAP-160's
failure one step further on, and it is why that test exists.
"""

import uuid
from decimal import Decimal

import pytest

from api.v1.facility.models import Floor, Room
from api.v1.inventory.models import LocationUsage, StockLocation
from api.v1.inventory.services import update_available_quantity
from api.v1.products.models import (
    ProductTemplate,
    ProductTracking,
    ProductType,
    ProductVariant,
    UoM,
    UoMCategory,
)
from api.v1.study_radar.models import Study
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


def _variant(db, company_id, uom, *, name):
    template = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        is_storable=True,
        tracking=ProductTracking.none,
        uom_id=uom.id,
        uom_po_id=uom.id,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(
        company_id=company_id, product_tmpl_id=template.id, active=True
    )
    db.add(variant)
    db.commit()
    db.refresh(variant)
    return variant


@pytest.fixture
def stock_loc(db, seeded_company, seeded_inventory):
    return (
        db.query(StockLocation)
        .filter_by(company_id=seeded_company.id, complete_name="WH/Stock")
        .first()
    )


@pytest.fixture
def reagent(db, seeded_company, uom, seeded_inventory, stock_loc):
    """Something to issue, with 100 on the shelf."""
    variant = _variant(
        db, seeded_company.id, uom, name=f"Reagent {uuid.uuid4().hex[:4]}"
    )
    update_available_quantity(db, variant, stock_loc, 100)
    db.commit()
    return variant


def _study(db, company_id, *, number="NAP-8841", title="Toxicology, 28 day"):
    row = Study(company_id=company_id, study_number=number, title=title)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _room(db, company_id, *, name="Room 204"):
    """A room on its own floor — facility_rooms.floor_id is NOT NULL."""
    floor = Floor(company_id=company_id, name=f"Floor {uuid.uuid4().hex[:4]}")
    db.add(floor)
    db.flush()
    row = Room(company_id=company_id, name=name, floor_id=floor.id, capacity=4)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _issue(client, headers, product_id, qty, **move_extra):
    payload = {
        "origin": "ISSUE-TEST",
        "moves": [
            {
                "product_id": str(product_id),
                "product_uom_qty": str(qty),
                **move_extra,
            }
        ],
    }
    # Naming neither a study nor a room makes it a sale, which names its customer.
    if not (move_extra.get("study_id") or move_extra.get("room_id")):
        payload = with_counterparty(payload)
    return client.post("/inventory/deliveries", json=payload, headers=headers)


# ── The attribution is recorded ───────────────────────────────────────────────


def test_an_issue_records_both_the_study_and_the_room(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """Both at once — a reagent drawn for a study, in a room, is two facts.

    Requiring a choice between them would throw one away, and the reports the
    user asked for want either.
    """
    study = _study(db, seeded_company.id)
    room = _room(db, seeded_company.id)

    resp = _issue(
        client,
        inventory_admin_headers,
        reagent.id,
        10,
        study_id=str(study.id),
        room_id=str(room.id),
    )
    assert resp.status_code == 201, resp.text

    move = resp.json()["moves"][0]
    assert move["study_id"] == str(study.id)
    assert move["room_id"] == str(room.id)
    # The label is carried so a list does not fetch a study per row.
    assert move["study_label"] == "NAP-8841"
    assert move["room_label"] == "Room 204"

    # And it went to Consumption, not to Customers. Nobody received this and no
    # invoice is coming, so a location-based reading of the history has to say
    # so — reverting the endpoint swap in `_line_endpoints` puts it back on
    # Customers and fails here.
    endpoint = db.query(StockLocation).filter_by(id=move["location_dest_id"]).first()
    assert endpoint is not None
    assert endpoint.usage == LocationUsage.consumption


def test_a_study_with_no_number_yet_reads_by_title(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """A study has no number until it is won, and stock can go out before then.

    Showing a blank where the reason belongs would make the line unreadable,
    so the label falls back to the title.
    """
    study = _study(db, seeded_company.id, number=None, title="Unwon pilot")

    resp = _issue(
        client, inventory_admin_headers, reagent.id, 1, study_id=str(study.id)
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["moves"][0]["study_label"] == "Unwon pilot"


def test_an_ordinary_delivery_carries_neither(
    client, inventory_admin_headers, db, reagent
):
    """The overwhelming majority of movements are for neither.

    Included so the assertions above are not trivially true of every move.
    """
    resp = _issue(client, inventory_admin_headers, reagent.id, 5)
    assert resp.status_code == 201, resp.text

    move = resp.json()["moves"][0]
    assert move["study_id"] is None
    assert move["room_id"] is None
    assert move["study_label"] is None
    assert move["room_label"] is None

    # The control for the endpoint swap above: an untagged delivery still goes
    # to Customers, so that assertion is not true of every outgoing move.
    endpoint = db.query(StockLocation).filter_by(id=move["location_dest_id"]).first()
    assert endpoint.usage == LocationUsage.customer


def test_the_deliveries_board_names_what_an_issue_is_for(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """An issue has no customer, so its row names the study and room instead
    — and an ordinary delivery's row names nothing extra."""
    number = f"NAP-{uuid.uuid4().hex[:5]}"
    study = _study(db, seeded_company.id, number=number)
    room = _room(db, seeded_company.id)
    issue = _issue(
        client,
        inventory_admin_headers,
        reagent.id,
        2,
        study_id=str(study.id),
        room_id=str(room.id),
    ).json()
    sale = _issue(client, inventory_admin_headers, reagent.id, 1).json()

    def row(picking):
        resp = client.get(
            f"/inventory/deliveries?q={picking['name']}",
            headers=inventory_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        return next(r for r in resp.json()["items"] if r["id"] == picking["id"])

    assert row(issue)["issued_for"] == f"{number} · Room 204"
    assert row(sale)["issued_for"] is None


# ── Tenancy ───────────────────────────────────────────────────────────────────


def test_another_tenants_study_cannot_be_issued_to(
    client, inventory_admin_headers, db, fresh_company, reagent
):
    """404, not 403 — from in here it does not exist.

    Matches ``_assert_partner_allowed``. A 403 would confirm the id is real,
    which is itself a leak.
    """
    theirs = _study(db, fresh_company.id, number="THEIRS-1")

    resp = _issue(
        client, inventory_admin_headers, reagent.id, 1, study_id=str(theirs.id)
    )
    assert resp.status_code == 404, resp.text


def test_another_tenants_room_cannot_be_issued_to(
    client, inventory_admin_headers, db, fresh_company, reagent
):
    theirs = _room(db, fresh_company.id, name="Their Room")

    resp = _issue(
        client, inventory_admin_headers, reagent.id, 1, room_id=str(theirs.id)
    )
    assert resp.status_code == 404, resp.text


def test_the_study_picker_shows_only_this_companys_studies(
    client, inventory_admin_headers, db, seeded_company, fresh_company
):
    """The excluded row is the point — "mine is listed" is true of no filter."""
    mine = _study(db, seeded_company.id, number=f"MINE-{uuid.uuid4().hex[:4]}")
    theirs = _study(db, fresh_company.id, number=f"THEIRS-{uuid.uuid4().hex[:4]}")

    resp = client.get("/inventory/studies", headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text

    ids = {row["id"] for row in resp.json()}
    assert str(mine.id) in ids
    assert str(theirs.id) not in ids


# ── The attribution survives a backorder ──────────────────────────────────────


def test_a_backorder_keeps_what_the_stock_was_for(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """Issue 20 for a study, ship 12, and the outstanding 8 is still for it.

    Dropping it on the copy would leave the remainder untagged and the
    consumption report short by exactly the amount that was not shipped.

    Reverting the ``study_id=move.study_id`` line in the backorder branch of
    ``pickings.py`` makes this fail with None.
    """
    study = _study(db, seeded_company.id, number=f"BO-{uuid.uuid4().hex[:4]}")

    picking = _issue(
        client, inventory_admin_headers, reagent.id, 20, study_id=str(study.id)
    ).json()

    line = picking["moves"][0]["move_lines"][0]
    resp = client.patch(
        f"/inventory/deliveries/{picking['id']}/lines/{line['id']}",
        json={"qty_done": "12"},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    resp = client.post(
        f"/inventory/deliveries/{picking['id']}/validate",
        json={"create_backorder": True},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    backorder = resp.json().get("backorder")
    assert backorder, resp.text
    backorder_id = backorder["id"]

    resp = client.get(
        f"/inventory/deliveries/{backorder_id}", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text

    move = resp.json()["moves"][0]
    assert Decimal(move["product_uom_qty"]) == Decimal("8")
    assert move["study_id"] == str(study.id)


# ── The virtual endpoint ──────────────────────────────────────────────────────


def test_the_consumption_location_is_seeded_and_shared(db, seeded_inventory):
    """Existing tenants get it at startup, not from a backfill migration.

    It is company-shared like Customers and Vendors — ``company_id`` NULL — and
    seeded rather than migrated because PostgreSQL will not let a newly added
    enum value be used in the transaction that added it.
    """
    rows = (
        db.query(StockLocation)
        .filter(StockLocation.usage == LocationUsage.consumption)
        .all()
    )
    assert len(rows) == 1, "exactly one shared Consumption endpoint"
    assert rows[0].company_id is None
    assert rows[0].name == "Consumption"


# ── Reserved for a study or a room (NAP-219) ─────────────────────────────────


def _confirm(client, headers, picking_id):
    resp = client.post(
        f"/inventory/deliveries/{picking_id}/confirm", json={}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_a_confirmed_issue_is_stock_reserved_for_the_study(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """Confirm reserves, validate consumes — so a confirmed issue is a hold.

    This is what "reserve to a study" means: the stock is spoken for and still
    on the shelf, waiting for somebody to draw it. Nothing new had to be built
    to make that true; what was missing was any way to SEE it, which is what
    /inventory/reserved-for answers.

    What actually selects the row is `reserved_qty > 0`. Removing the
    `state == confirmed` filter beside it changes nothing, and I checked:
    a draft holds nothing and validation releases the hold, so both fall out
    on the quantity alone. The two tests below pin those two facts directly
    rather than through a filter that turns out to be the same statement
    twice.
    """
    study = _study(db, seeded_company.id, number=f"RES-{uuid.uuid4().hex[:4]}")

    picking = _issue(
        client, inventory_admin_headers, reagent.id, 15, study_id=str(study.id)
    ).json()
    _confirm(client, inventory_admin_headers, picking["id"])

    resp = client.get("/inventory/reserved-for", headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text

    mine = [r for r in resp.json() if r["study_id"] == str(study.id)]
    assert len(mine) == 1, resp.text
    assert Decimal(mine[0]["quantity"]) == Decimal("15")
    assert mine[0]["study_label"] == study.study_number


def test_a_draft_issue_reserves_nothing(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """A draft has promised nothing — it is a plan, not a hold.

    Not a filter test: it holds because confirm is what writes `reserved_qty`,
    so a draft's lines carry zero and the quantity predicate excludes them.
    Reverting `_reserve_picking` so that draft creation reserved would make
    this fail, which is the behaviour actually worth protecting.
    """
    study = _study(db, seeded_company.id, number=f"DRAFT-{uuid.uuid4().hex[:4]}")

    _issue(client, inventory_admin_headers, reagent.id, 9, study_id=str(study.id))

    resp = client.get("/inventory/reserved-for", headers=inventory_admin_headers)
    assert resp.status_code == 200, resp.text
    assert not [r for r in resp.json() if r["study_id"] == str(study.id)]


def test_a_validated_issue_stops_being_a_reservation(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """Once it is consumed it is history, not a hold.

    The stock has gone; reporting it as reserved would double-count it against
    a shelf that no longer has it.
    """
    study = _study(db, seeded_company.id, number=f"DONE-{uuid.uuid4().hex[:4]}")

    picking = _issue(
        client, inventory_admin_headers, reagent.id, 4, study_id=str(study.id)
    ).json()
    _confirm(client, inventory_admin_headers, picking["id"])

    held = client.get("/inventory/reserved-for", headers=inventory_admin_headers).json()
    assert [r for r in held if r["study_id"] == str(study.id)], (
        "not held before validate"
    )

    resp = client.post(
        f"/inventory/deliveries/{picking['id']}/validate",
        json={},
        headers=inventory_admin_headers,
    )
    assert resp.status_code == 200, resp.text

    after = client.get(
        "/inventory/reserved-for", headers=inventory_admin_headers
    ).json()
    assert not [r for r in after if r["study_id"] == str(study.id)]


def test_a_room_holds_stock_the_same_way(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """Rooms reserve exactly as studies do — the pair travels together."""
    room = _room(db, seeded_company.id, name=f"Room {uuid.uuid4().hex[:4]}")

    picking = _issue(
        client, inventory_admin_headers, reagent.id, 6, room_id=str(room.id)
    ).json()
    _confirm(client, inventory_admin_headers, picking["id"])

    rows = client.get("/inventory/reserved-for", headers=inventory_admin_headers).json()
    mine = [r for r in rows if r["room_id"] == str(room.id)]
    assert len(mine) == 1, rows
    assert mine[0]["room_label"] == room.name
    assert mine[0]["study_id"] is None


def test_the_shelf_says_who_it_is_held_for(
    client, inventory_admin_headers, db, seeded_company, reagent, stock_loc
):
    """A quant's holders name the study, not just the document.

    "140 held by WH/OUT/00007" names the paperwork; the question people
    actually ask is what it is held FOR. Reverting the study join in
    `holders_of` makes this fail with None.
    """
    from api.v1.inventory.models import StockQuant

    study = _study(db, seeded_company.id, number=f"HOLD-{uuid.uuid4().hex[:4]}")

    picking = _issue(
        client, inventory_admin_headers, reagent.id, 3, study_id=str(study.id)
    ).json()
    _confirm(client, inventory_admin_headers, picking["id"])

    quant = (
        db.query(StockQuant)
        .filter_by(
            company_id=seeded_company.id,
            product_id=reagent.id,
            location_id=stock_loc.id,
        )
        .first()
    )
    assert quant is not None

    resp = client.get(
        f"/inventory/quants/{quant.id}/reservations", headers=inventory_admin_headers
    )
    assert resp.status_code == 200, resp.text

    mine = [h for h in resp.json() if h["picking_id"] == picking["id"]]
    assert len(mine) == 1, resp.text
    assert mine[0]["study_label"] == study.study_number


# ── A study or room stock went to cannot be deleted ──────────────────────────


def test_a_study_stock_was_issued_to_cannot_be_deleted(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    """The stock line's link to its study is SET NULL on delete, so deleting
    the study would leave the issue saying it was for nobody — the record a
    GLP inspection asks for. Refused, naming the transfer."""
    from fastapi import HTTPException

    from api.v1.study_radar.services.studies import delete_study

    study = _study(db, seeded_company.id, number=f"NAP-{uuid.uuid4().hex[:5]}")
    issue = _issue(
        client, inventory_admin_headers, reagent.id, 1, study_id=str(study.id)
    ).json()

    with pytest.raises(HTTPException) as refused:
        delete_study(
            db, study.id, company_id=seeded_company.id, actor_id=None, reason="test"
        )
    assert refused.value.status_code == 409
    assert issue["name"] in refused.value.detail["message"]
    assert db.query(Study).filter_by(id=study.id).first() is not None


def test_a_study_nothing_was_issued_to_still_deletes(db, seeded_company):
    """The control: the guard asks about stock, not about studies in general."""
    from api.v1.study_radar.services.studies import delete_study

    study = _study(db, seeded_company.id, number=f"NAP-{uuid.uuid4().hex[:5]}")
    delete_study(
        db, study.id, company_id=seeded_company.id, actor_id=None, reason="test"
    )
    assert db.query(Study).filter_by(id=study.id).first() is None


def test_a_room_stock_was_issued_to_cannot_be_deleted(
    client, inventory_admin_headers, db, seeded_company, reagent
):
    from fastapi import HTTPException

    from api.v1.facility.services import delete_room

    room = _room(db, seeded_company.id, name=f"Room {uuid.uuid4().hex[:4]}")
    issue = _issue(
        client, inventory_admin_headers, reagent.id, 1, room_id=str(room.id)
    ).json()

    with pytest.raises(HTTPException) as refused:
        delete_room(db, room.id, company_id=seeded_company.id)
    assert refused.value.status_code == 409
    assert issue["name"] in refused.value.detail
    assert "deactivate it instead" in refused.value.detail
    assert db.query(Room).filter_by(id=room.id).first() is not None
