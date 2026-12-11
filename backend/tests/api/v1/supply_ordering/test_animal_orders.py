"""Animal orders raised and worked in Kamilora, as Odoo's `study.animal_order`:
the study fills species, strain, duration and director; an Animal Orderer
raises the item request; the order's status follows that request; anyone
prints the Animal Request form (Nii, 2026-10-11)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from .conftest import BASE, _login, _make_role_user, make_product

ORDERS = f"{BASE}/animal-orders"


def _ref(db, company_id, domain, label):
    from api.v1.study_radar.models import ReferenceValue

    row = ReferenceValue(
        company_id=company_id,
        domain=domain,
        code=f"{label[:20]}-{uuid.uuid4().hex[:6]}",
        label=label,
    )
    db.add(row)
    db.flush()
    return row


def _strain(db, company_id, species, label):
    from api.v1.study_radar.models import SpeciesStrain

    row = SpeciesStrain(
        company_id=company_id,
        species_id=species.id,
        code=f"{label[:20]}-{uuid.uuid4().hex[:6]}",
        label=label,
    )
    db.add(row)
    db.flush()
    return row


@pytest.fixture
def director(client, db, so_company):
    """A study director who raises requests: a plain Supply Ordering User."""
    creds = _make_role_user(
        client, db, so_company, groups=[("supply_ordering", "Supply Ordering User")]
    )
    return {"headers": _login(client, creds), **creds}


@pytest.fixture
def lists(db, so_company):
    """Study Radar's species / strain / duration lists, Rat and Dog."""
    rat = _ref(db, so_company.id, "species", "Rat")
    dog = _ref(db, so_company.id, "species", "Dog")
    found = {
        "rat": rat,
        "dog": dog,
        "sd": _strain(db, so_company.id, rat, "Sprague-Dawley"),
        "beagle": _strain(db, so_company.id, dog, "Beagle"),
        "four_weeks": _ref(db, so_company.id, "duration", "4 weeks"),
    }
    db.commit()
    return found


@pytest.fixture
def study(db, so_company, lists, director):
    from api.v1.study_radar.models import Study, StudyDesign, StudySchedule

    row = Study(
        company_id=so_company.id,
        study_number=f"11{uuid.uuid4().hex[:2].upper()}-0042",
        title="28-day oral toxicity in rats",
        is_glp=True,
        study_director_id=director["user_id"],
    )
    db.add(row)
    db.flush()
    db.add(
        StudyDesign(
            company_id=so_company.id,
            study_id=row.id,
            species_id=lists["rat"].id,
            species_strain_id=lists["sd"].id,
            duration_id=lists["four_weeks"].id,
        )
    )
    db.add(
        StudySchedule(
            company_id=so_company.id,
            study_id=row.id,
            date_estimated_initiated=date.today() + timedelta(days=30),
        )
    )
    db.commit()
    db.refresh(row)
    return row


@pytest.fixture
def rats(db, so_company, vendor):
    return make_product(
        db,
        so_company.id,
        name="Sprague-Dawley rat, male, 200-250 g",
        supplier=(vendor, "38.00", "HLA-SD-M"),
        code="SD-M-200",
    )


@pytest.fixture
def room(db, so_company):
    from api.v1.facility.models import Floor, Room

    floor = Floor(company_id=so_company.id, name="Ground")
    db.add(floor)
    db.flush()
    row = Room(company_id=so_company.id, name="Room 12", floor_id=floor.id, capacity=40)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _payload(study, lists, director, **overrides):
    return {
        "study_id": str(study.id),
        "study_director_id": str(director["user_id"]),
        "species_id": str(lists["rat"].id),
        "strain_id": str(lists["sd"].id),
        "male_count": 6,
        "female_count": 0,
        "male_characteristics": ["200 - 250 g", "JVC"],
        "duration_id": str(lists["four_weeks"].id),
        "date_needed": (date.today() + timedelta(days=14)).isoformat(),
        **overrides,
    }


def _raise(client, headers, study, lists, director, **overrides):
    response = client.post(
        ORDERS, headers=headers, json=_payload(study, lists, director, **overrides)
    )
    assert response.status_code == 201, response.text
    return response.json()


def _request_for(client, orderer, order, product):
    return client.post(
        f"{ORDERS}/{order['id']}/item-request",
        headers=orderer["headers"],
        json={"product_id": str(product.id)},
    )


# ── Raising an order ──────────────────────────────────────────────────────────


def test_picking_a_study_fills_what_odoos_onchange_filled(
    client, requester, study, lists, director
):
    response = client.get(
        f"{BASE}/lookups/studies/{study.id}/animal-defaults",
        headers=requester["headers"],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_glp"] is True
    assert body["species"]["label"] == "Rat"
    assert body["strain"]["label"] == "Sprague-Dawley"
    assert body["duration"]["label"] == "4 weeks"
    assert body["study_director"]["id"] == str(director["user_id"])
    assert body["date_study_start"] == (date.today() + timedelta(days=30)).isoformat()


def test_a_supply_user_raises_an_order_and_it_reads_submitted_by_study_director(
    client, director, study, lists
):
    order = _raise(client, director["headers"], study, lists, director)
    assert order["state"] == "submitted"
    assert order["status_label"] == "Submitted by Study Director"
    assert order["study_number"] == study.study_number
    assert order["is_glp"] is True
    assert order["species_label"] == "Rat"
    assert order["strain_label"] == "Sprague-Dawley"
    assert order["male_characteristics"] == ["200 - 250 g", "JVC"]
    assert order["item_request_id"] is None
    assert order["can_edit"] is True
    assert order["can_raise_request"] is False


def test_an_order_needs_animals_and_a_strain_of_its_own_species(
    client, director, study, lists
):
    none = client.post(
        ORDERS,
        headers=director["headers"],
        json=_payload(study, lists, director, male_count=0, female_count=0),
    )
    assert none.status_code == 422, none.text
    beagle_rat = client.post(
        ORDERS,
        headers=director["headers"],
        json=_payload(study, lists, director, strain_id=str(lists["beagle"].id)),
    )
    assert beagle_rat.status_code == 422, beagle_rat.text
    assert "different species" in beagle_rat.json()["message"]


def test_characteristics_are_tidied_and_offered_back_as_suggestions(
    client, director, study, lists
):
    order = _raise(
        client,
        director["headers"],
        study,
        lists,
        director,
        male_characteristics=["200 - 250 g", "  200  -  250 g ", "jvc", "JVC", ""],
    )
    assert order["male_characteristics"] == ["200 - 250 g", "jvc"]
    hits = client.get(
        f"{ORDERS}/characteristics", headers=director["headers"], params={"q": "25"}
    )
    assert hits.status_code == 200, hits.text
    assert hits.json() == ["200 - 250 g"]


# ── The Animal Orderer's part ─────────────────────────────────────────────────


def test_only_an_animal_orderer_raises_the_item_request(
    client, director, requester, approver, manager, animal_orderer, study, lists, rats
):
    order = _raise(client, director["headers"], study, lists, director, female_count=4)
    for who in (requester, approver, manager):
        response = _request_for(client, who, order, rats)
        assert response.status_code == 403, response.text

    response = _request_for(client, animal_orderer, order, rats)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "pending_approval"
    assert body["status_label"] == "Pending Management Approval"
    assert body["vendor_name"] == "VWR International"
    request = client.get(
        f"{BASE}/item-requests/{body['item_request_id']}", headers=approver["headers"]
    ).json()
    # Odoo's form context: quantity = males + females, the order's date and
    # study, "create the PO on approval" on; the requester is the orderer.
    assert Decimal(request["quantity"]) == Decimal("10")
    assert request["date_needed"] == order["date_needed"]
    assert request["study_id"] == str(study.id)
    assert request["auto_create_po"] is True
    assert request["requester_id"] == str(animal_orderer["user_id"])
    assert "6 males (200 - 250 g; JVC), 4 females" in request["comments"]

    again = _request_for(client, animal_orderer, order, rats)
    assert again.status_code == 409, again.text


def test_the_order_follows_its_request_through_approval_and_rejection(
    client, director, approver, animal_orderer, study, lists, rats
):
    first = _raise(client, director["headers"], study, lists, director)
    second = _raise(client, director["headers"], study, lists, director)
    first = _request_for(client, animal_orderer, first, rats).json()
    second = _request_for(client, animal_orderer, second, rats).json()

    approve = client.post(
        f"{BASE}/item-requests/{first['item_request_id']}/approve",
        headers=approver["headers"],
    )
    assert approve.status_code == 200, approve.text
    on_rfq = client.get(f"{ORDERS}/{first['id']}", headers=director["headers"]).json()
    assert on_rfq["state"] == "on_rfq", on_rfq
    assert on_rfq["purchase_order_name"]

    reject = client.post(
        f"{BASE}/item-requests/{second['item_request_id']}/reject",
        headers=approver["headers"],
        json={"reason": "Wrong strain."},
    )
    assert reject.status_code == 200, reject.text
    rejected = client.get(
        f"{ORDERS}/{second['id']}", headers=director["headers"]
    ).json()
    assert rejected["status_label"] == "Rejected / Closed"


def test_an_animal_orders_request_is_bought_even_with_animals_on_a_shelf(
    client, db, so_company, director, approver, animal_orderer, study, lists, rats
):
    """Live animals come from the vendor and are received into Test
    Management; a stocked strain product must not be held off a shelf the way
    an item request's gloves are (stock_link.eligible)."""
    from api.v1.inventory.models import StockLocation
    from api.v1.inventory.seed import _seed_for_company, _seed_shared_locations
    from api.v1.inventory.services import (
        get_default_warehouse,
        update_available_quantity,
    )

    _seed_shared_locations(db)
    _seed_for_company(db, so_company.id)
    db.commit()
    shelf = db.get(StockLocation, get_default_warehouse(db, so_company.id).lot_stock_id)
    rats.template.is_storable = True
    db.commit()
    update_available_quantity(db, rats, shelf, Decimal("20"))
    db.commit()

    order = _raise(client, director["headers"], study, lists, director)
    order = _request_for(client, animal_orderer, order, rats).json()
    approved = client.post(
        f"{BASE}/item-requests/{order['item_request_id']}/approve",
        headers=approver["headers"],
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["issue_picking_id"] is None
    assert approved.json()["state"] == "on_po"


def test_deleting_the_request_puts_the_order_back_to_submitted(
    client, director, manager, animal_orderer, study, lists, rats
):
    order = _request_for(
        client,
        animal_orderer,
        _raise(client, director["headers"], study, lists, director),
        rats,
    ).json()
    deleted = client.delete(
        f"{BASE}/item-requests/{order['item_request_id']}", headers=manager["headers"]
    )
    assert deleted.status_code == 204, deleted.text
    back = client.get(f"{ORDERS}/{order['id']}", headers=director["headers"]).json()
    assert back["state"] == "submitted"
    assert back["item_request_id"] is None


def test_the_directors_part_locks_once_the_request_exists_but_the_orderers_does_not(
    client, director, animal_orderer, study, lists, rats, room
):
    order = _request_for(
        client,
        animal_orderer,
        _raise(client, director["headers"], study, lists, director),
        rats,
    ).json()
    url = f"{ORDERS}/{order['id']}"
    locked = client.patch(
        url, headers=animal_orderer["headers"], json={"male_count": 8}
    )
    assert locked.status_code == 409, locked.text

    arrival = (date.today() + timedelta(days=12)).isoformat()
    filled = client.patch(
        url,
        headers=animal_orderer["headers"],
        json={
            "request_number": "AR-0007",
            "room_id": str(room.id),
            "date_scheduled_arrival": arrival,
            # The edit form sends the unchanged director fields back too.
            "male_count": order["male_count"],
        },
    )
    assert filled.status_code == 200, filled.text
    assert filled.json()["room_name"] == "Room 12"
    assert filled.json()["request_number"] == "AR-0007"

    director_tries = client.patch(
        url, headers=director["headers"], json={"request_number": "X"}
    )
    assert director_tries.status_code == 403, director_tries.text


def test_an_animal_orderer_fills_their_part_on_a_new_order(
    client, db, so_company, animal_orderer, study, lists, director, room
):
    """Odoo had one form, the same new and saved: the Animal Orderer's part was
    on it from the start, editable by that group only (Nii, 2026-10-22: "match
    odoo")."""
    arrival = (date.today() + timedelta(days=12)).isoformat()
    order = _raise(
        client,
        animal_orderer["headers"],
        study,
        lists,
        director,
        request_number="  AR-0008 ",
        room_id=str(room.id),
        date_scheduled_arrival=arrival,
    )

    assert order["request_number"] == "AR-0008"
    assert order["room_name"] == "Room 12"
    assert order["date_scheduled_arrival"] == arrival


def test_nobody_else_fills_it_on_a_new_order(
    client, db, so_company, director, study, lists, room
):
    from api.v1.supply_ordering.models import AnimalOrder

    before = db.query(AnimalOrder).filter_by(company_id=so_company.id).count()
    refused = client.post(
        ORDERS,
        headers=director["headers"],
        json=_payload(study, lists, director, room_id=str(room.id)),
    )

    assert refused.status_code == 403, refused.text
    assert "Animal Orderer's" in refused.json()["message"]
    db.expire_all()
    assert db.query(AnimalOrder).filter_by(company_id=so_company.id).count() == before
    # Left empty, as the form sends it to someone without the right: accepted.
    _raise(
        client,
        director["headers"],
        study,
        lists,
        director,
        request_number="  ",
        room_id=None,
        date_scheduled_arrival=None,
    )


def test_a_room_from_another_company_is_refused_on_a_new_order(
    client, animal_orderer, study, lists, director
):
    import uuid

    refused = client.post(
        ORDERS,
        headers=animal_orderer["headers"],
        json=_payload(study, lists, director, room_id=str(uuid.uuid4())),
    )

    assert refused.status_code == 422, refused.text


def test_who_may_change_the_directors_part_before_the_request(
    client, director, second_requester, animal_orderer, study, lists
):
    order = _raise(client, director["headers"], study, lists, director)
    url = f"{ORDERS}/{order['id']}"
    assert (
        client.patch(
            url, headers=director["headers"], json={"male_count": 7}
        ).status_code
        == 200
    )
    stranger = client.patch(
        url, headers=second_requester["headers"], json={"male_count": 9}
    )
    assert stranger.status_code == 403, stranger.text
    orderer = client.patch(
        url, headers=animal_orderer["headers"], json={"female_count": 2}
    )
    assert orderer.status_code == 200, orderer.text


def test_only_a_manager_deletes_and_only_before_the_request(
    client, director, manager, animal_orderer, study, lists, rats
):
    loose = _raise(client, director["headers"], study, lists, director)
    assert (
        client.delete(
            f"{ORDERS}/{loose['id']}", headers=director["headers"]
        ).status_code
        == 403
    )
    assert (
        client.delete(f"{ORDERS}/{loose['id']}", headers=manager["headers"]).status_code
        == 204
    )

    raised = _request_for(
        client,
        animal_orderer,
        _raise(client, director["headers"], study, lists, director),
        rats,
    ).json()
    refused = client.delete(f"{ORDERS}/{raised['id']}", headers=manager["headers"])
    assert refused.status_code == 409, refused.text


# ── Board, suggestions, print ─────────────────────────────────────────────────


def test_the_board_counts_and_filters_by_odoos_statuses(
    client, director, animal_orderer, study, lists, rats
):
    _raise(client, director["headers"], study, lists, director)
    raised = _request_for(
        client,
        animal_orderer,
        _raise(client, director["headers"], study, lists, director),
        rats,
    ).json()
    summary = client.get(f"{ORDERS}/summary", headers=director["headers"]).json()
    counts = {c["state"]: c["count"] for c in summary["columns"]}
    assert [c["label"] for c in summary["columns"]][0] == "Submitted by Study Director"
    assert counts["submitted"] == 1
    assert counts["pending_approval"] == 1
    assert summary["total"] == 2

    pending = client.get(
        ORDERS, headers=director["headers"], params={"state": "pending_approval"}
    ).json()
    assert [o["id"] for o in pending["items"]] == [raised["id"]]
    found = client.get(
        ORDERS, headers=director["headers"], params={"q": raised["item_request_name"]}
    ).json()
    assert [o["id"] for o in found["items"]] == [raised["id"]]


def test_the_product_last_used_for_a_strain_is_suggested(
    client, director, animal_orderer, study, lists, rats
):
    first = _raise(client, director["headers"], study, lists, director)
    none_yet = client.get(
        f"{ORDERS}/{first['id']}/product-suggestion", headers=animal_orderer["headers"]
    )
    assert none_yet.status_code == 200 and none_yet.json() is None
    _request_for(client, animal_orderer, first, rats)
    second = _raise(client, director["headers"], study, lists, director)
    suggestion = client.get(
        f"{ORDERS}/{second['id']}/product-suggestion", headers=animal_orderer["headers"]
    ).json()
    assert suggestion["product_id"] == str(rats.id)
    assert "Sprague-Dawley rat" in suggestion["display_name"]


def test_the_animal_request_form_prints(client, director, study, lists):
    order = _raise(client, director["headers"], study, lists, director)
    response = client.get(f"{ORDERS}/{order['id']}/pdf", headers=director["headers"])
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    # Inline: no filename header for a download manager to seize.
    assert "content-disposition" not in {k.lower() for k in response.headers}


def test_the_form_prints_the_days_the_company_saw_and_its_print_date(
    db, client, director, study, lists, so_company
):
    """Entered at 01:30 UTC on 10/12 is 8:30 PM on 10/11 in Chicago, which is
    what the screens show; the form printed 10/12, and its footer read
    "Printed" with no date (How-to Guide dry run, 2026-10-12)."""
    from datetime import UTC, datetime

    from api.v1.supply_ordering.animal_orders import animal_request_pdf_ctx
    from api.v1.supply_ordering.models import AnimalOrder
    from api.v1.supply_ordering.services import actor_perms
    from core.report_engine import _env

    so_company.timezone = "America/Chicago"
    order = _raise(client, director["headers"], study, lists, director)
    row = db.get(AnimalOrder, uuid.UUID(order["id"]))
    row.created_at = datetime(2026, 10, 12, 1, 30, tzinfo=UTC)
    db.commit()

    ctx = animal_request_pdf_ctx(
        db,
        company_id=so_company.id,
        order_id=row.id,
        perms=actor_perms(db, director["user_id"]),
    )
    assert ctx["entered_on"] == date(2026, 10, 11)
    assert ctx["report"]["print_date"] is not None
    html = _env.get_template("supply_ordering/animal_request.html").render(**ctx)
    assert "Above information entered by" in html
    assert "on 10/11/2026" in html
    assert "on 10/12/2026" not in html
    printed = ctx["report"]["print_date"].strftime("%m/%d/%Y")
    assert f"Printed {printed}" in html


def test_the_pickers_answer_a_plain_supply_user(
    client, requester, lists, room, director
):
    headers = requester["headers"]
    species = client.get(f"{BASE}/lookups/species", headers=headers).json()
    assert {"Rat", "Dog"} <= {s["label"] for s in species}
    strains = client.get(
        f"{BASE}/lookups/strains",
        headers=headers,
        params={"species_id": str(lists["rat"].id)},
    ).json()
    assert [s["label"] for s in strains] == ["Sprague-Dawley"]
    durations = client.get(f"{BASE}/lookups/durations", headers=headers).json()
    assert "4 weeks" in {d["label"] for d in durations}
    rooms = client.get(
        f"{BASE}/lookups/rooms", headers=headers, params={"q": "12"}
    ).json()
    assert [r["label"] for r in rooms] == ["Room 12"]
    people = client.get(f"{BASE}/lookups/users", headers=headers).json()
    assert str(director["user_id"]) in {p["id"] for p in people}


def test_another_tenant_sees_none_of_it(
    client, director, other_tenant_admin, study, lists
):
    order = _raise(client, director["headers"], study, lists, director)
    headers = other_tenant_admin["headers"]
    assert client.get(f"{ORDERS}/{order['id']}", headers=headers).status_code == 404
    assert client.get(f"{ORDERS}/{order['id']}/pdf", headers=headers).status_code == 404
    borrowed = client.post(
        ORDERS, headers=headers, json=_payload(study, lists, director)
    )
    assert borrowed.status_code in (404, 422), borrowed.text
    defaults = client.get(
        f"{BASE}/lookups/studies/{study.id}/animal-defaults", headers=headers
    )
    assert defaults.status_code == 404, defaults.text


def test_the_strain_plus_adds_to_study_radars_list_once(
    client, requester, other_tenant_admin, lists
):
    """Study Radar has no strain screen; the order form's plus adds one, as
    Odoo's form could. The same name again is the same strain."""
    url = f"{BASE}/lookups/strains"
    rat = str(lists["rat"].id)
    added = client.post(
        url,
        headers=requester["headers"],
        json={"species_id": rat, "label": "  Wistar   Han "},
    )
    assert added.status_code == 201, added.text
    assert added.json()["label"] == "Wistar Han"
    again = client.post(
        url,
        headers=requester["headers"],
        json={"species_id": rat, "label": "wistar han"},
    )
    assert again.json()["id"] == added.json()["id"]
    listed = client.get(
        url, headers=requester["headers"], params={"species_id": rat}
    ).json()
    assert [s["label"] for s in listed] == ["Sprague-Dawley", "Wistar Han"]

    not_a_species = client.post(
        url,
        headers=requester["headers"],
        json={"species_id": str(lists["four_weeks"].id), "label": "X"},
    )
    assert not_a_species.status_code == 422, not_a_species.text
    elsewhere = client.post(
        url,
        headers=other_tenant_admin["headers"],
        json={"species_id": rat, "label": "Y"},
    )
    assert elsewhere.status_code == 422, elsewhere.text
