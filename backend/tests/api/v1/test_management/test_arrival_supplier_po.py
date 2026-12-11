"""Date of arrival, supplier and PO number on the animal.

User feedback, 2026-11-18: the three were missing from the form, and the list
could only be searched by ID number and chip ID. Arrival date and supplier
were already on the record; the PO number is new. The list finds an animal by
its PO number, filters on a range of arrival dates and sorts by either.
"""

from datetime import date, timedelta

from api.v1.partners.models import Partner

from .conftest import BASE
from .test_audit_trail import _thread
from .test_qa_colony import _animal, _listed

TODAY = date.today()
TOMORROW = (TODAY + timedelta(days=1)).isoformat()


def _supplier(db, company, name="Marshall BioResources"):
    partner = Partner(company_id=company.id, name=name)
    db.add(partner)
    db.commit()
    return partner


def _patch(client, headers, animal, **body):
    return client.patch(
        f"{BASE}/test-systems/{animal['id']}", headers=headers, json=body
    )


def test_an_animal_is_created_with_its_arrival_details(
    client, db, admin_headers, tms_company, species
):
    supplier = _supplier(db, tms_company)
    animal = _animal(
        client,
        admin_headers,
        species,
        name="ARR-1",
        date_of_arrival="2026-03-02",
        vendor_id=str(supplier.id),
        po_number="  PO-00417  ",
    )
    assert animal["date_of_arrival"] == "2026-03-02"
    assert animal["vendor"] == {"id": str(supplier.id), "name": supplier.name}
    # Trimmed, as typed otherwise.
    assert animal["po_number"] == "PO-00417"
    assert _listed(client, admin_headers)["ARR-1"]["po_number"] == "PO-00417"


def test_a_blank_po_number_is_no_po_number(client, admin_headers, species):
    assert _animal(client, admin_headers, species, po_number="   ")["po_number"] is None


def test_a_po_number_longer_than_the_column_is_refused(client, admin_headers, species):
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "po_number": "P" * 65},
    )
    assert response.status_code == 422, response.text


def test_search_finds_an_animal_by_its_po_number(client, admin_headers, species):
    _animal(client, admin_headers, species, name="PO-A", po_number="PO-00417")
    _animal(client, admin_headers, species, name="PO-B", po_number="PO-00500")
    _animal(client, admin_headers, species, name="PO-NONE")

    assert set(_listed(client, admin_headers, q="00417")) == {"PO-A"}
    assert set(_listed(client, admin_headers, q="po-00")) == {"PO-A", "PO-B"}
    # Still by ID number, as before.
    assert set(_listed(client, admin_headers, q="PO-NONE")) == {"PO-NONE"}
    # A wildcard typed into the box is a character, not a pattern.
    assert set(_listed(client, admin_headers, q="00%17")) == set()


def test_the_list_filters_on_a_range_of_arrival_dates(client, admin_headers, species):
    _animal(client, admin_headers, species, name="JAN", date_of_arrival="2026-01-15")
    _animal(client, admin_headers, species, name="MAR", date_of_arrival="2026-03-02")
    _animal(client, admin_headers, species, name="NONE")

    def arrived(**params):
        return set(_listed(client, admin_headers, **params))

    assert arrived(arrived_from="2026-02-01") == {"MAR"}
    assert arrived(arrived_to="2026-02-01") == {"JAN"}
    # Both ends are included.
    assert arrived(arrived_from="2026-01-15", arrived_to="2026-03-02") == {
        "JAN",
        "MAR",
    }
    assert arrived(arrived_from="2026-03-03") == set()


def test_the_list_sorts_by_arrival_date_and_po_number(client, admin_headers, species):
    _animal(
        client,
        admin_headers,
        species,
        name="A",
        date_of_arrival="2026-03-02",
        po_number="po-2",
    )
    _animal(
        client,
        admin_headers,
        species,
        name="B",
        date_of_arrival="2026-01-15",
        po_number="PO-1",
    )
    _animal(client, admin_headers, species, name="C")

    def order(sort):
        return list(_listed(client, admin_headers, sort=sort))

    # Blanks last, whichever way the column runs.
    assert order("date_of_arrival") == ["B", "A", "C"]
    assert order("-date_of_arrival") == ["A", "B", "C"]
    # Ignoring case.
    assert order("po_number") == ["B", "A", "C"]
    assert order("-po_number") == ["A", "B", "C"]


def test_an_arrival_date_cannot_be_in_the_future(client, admin_headers, species):
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "date_of_arrival": TOMORROW},
    )
    assert response.status_code == 422, response.text
    assert "can't be in the future" in response.text

    animal = _animal(client, admin_headers, species)
    response = _patch(client, admin_headers, animal, date_of_arrival=TOMORROW)
    assert response.status_code == 422, response.text


def test_an_arrival_date_cannot_be_before_the_date_of_birth(
    client, admin_headers, species
):
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "date_of_birth": "2026-02-01",
            "date_of_arrival": "2026-01-01",
        },
    )
    assert response.status_code == 422, response.text
    assert "on or after Date of birth" in response.text

    animal = _animal(client, admin_headers, species, date_of_birth="2026-02-01")
    response = _patch(client, admin_headers, animal, date_of_arrival="2026-01-01")
    assert response.status_code == 422, response.text
    # Born in house: the day it was born is the day it arrived.
    response = _patch(client, admin_headers, animal, date_of_arrival="2026-02-01")
    assert response.status_code == 200, response.text


def test_an_imported_animal_with_an_odd_arrival_date_can_still_be_edited(
    client, db, admin_headers, species
):
    """The rule is on setting the arrival date. Imported animals hold arrival
    dates before their date of birth, and a form that sends the whole record
    back must not be refused for one it did not change."""
    from api.v1.test_management.models import TestSystem

    animal = _animal(client, admin_headers, species, date_of_birth="2026-02-01")
    row = db.query(TestSystem).filter(TestSystem.id == animal["id"]).one()
    row.date_of_arrival = date(2026, 1, 1)
    db.commit()

    response = _patch(
        client,
        admin_headers,
        animal,
        date_of_arrival="2026-01-01",
        temperament="Calm",
    )
    assert response.status_code == 200, response.text
    assert response.json()["temperament"] == "Calm"


def test_anyone_who_can_edit_fills_in_blank_arrival_details(
    client, db, admin_headers, user_headers, tms_company, species
):
    supplier = _supplier(db, tms_company)
    animal = _animal(client, admin_headers, species)

    response = _patch(
        client,
        user_headers,
        animal,
        date_of_arrival="2026-03-02",
        vendor_id=str(supplier.id),
        po_number="PO-00417",
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["po_number"] == "PO-00417"
    assert saved["vendor"]["name"] == supplier.name


def test_changing_a_recorded_arrival_date_or_supplier_needs_amend_identity(
    client, db, admin_headers, user_headers, tms_company, species
):
    supplier = _supplier(db, tms_company)
    other = _supplier(db, tms_company, name="Envigo")
    animal = _animal(
        client,
        admin_headers,
        species,
        date_of_arrival="2026-03-02",
        vendor_id=str(supplier.id),
    )

    refused = _patch(client, user_headers, animal, date_of_arrival="2026-03-03")
    assert refused.status_code == 403, refused.text
    assert "date of arrival" in refused.text
    refused = _patch(client, user_headers, animal, vendor_id=str(other.id))
    assert refused.status_code == 403, refused.text
    assert "supplier" in refused.text

    # Sending back what is already there is not a change.
    same = _patch(
        client,
        user_headers,
        animal,
        date_of_arrival="2026-03-02",
        vendor_id=str(supplier.id),
        temperament="Calm",
    )
    assert same.status_code == 200, same.text
    # The Super User corrects it.
    fixed = _patch(client, admin_headers, animal, date_of_arrival="2026-03-03")
    assert fixed.status_code == 200, fixed.text


def test_a_po_number_is_corrected_by_anyone_who_can_edit(
    client, admin_headers, user_headers, species
):
    """Not an identity field: a mistyped PO number is put right by the
    technician who typed it (Nii, 2026-11-18)."""
    animal = _animal(client, admin_headers, species, po_number="PO-00417")

    fixed = _patch(client, user_headers, animal, po_number="PO-00418")
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["po_number"] == "PO-00418"
    cleared = _patch(client, user_headers, animal, po_number="")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["po_number"] is None


def test_the_audit_trail_records_arrival_details_by_name(
    client, db, admin_headers, tms_company, species
):
    supplier = _supplier(db, tms_company)
    animal = _animal(client, admin_headers, species)
    response = _patch(
        client,
        admin_headers,
        animal,
        date_of_arrival="2026-03-02",
        vendor_id=str(supplier.id),
        po_number="PO-00417",
    )
    assert response.status_code == 200, response.text

    thread = " ".join(_thread(client, admin_headers, animal["id"]))
    assert "Date of arrival" in thread
    assert "PO Number" in thread and "PO-00417" in thread
    # The supplier by its name, never its id.
    assert "Supplier" in thread and supplier.name in thread
    assert str(supplier.id) not in thread


def test_another_tenants_supplier_is_not_accepted(
    client, db, admin_headers, other_company, species
):
    foreign = _supplier(db, other_company, name="Elsewhere Ltd")
    response = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "vendor_id": str(foreign.id)},
    )
    assert response.status_code == 404, response.text


def test_the_animals_record_types_leave_out_one_switched_off(
    client, admin_headers, test_system, monkeypatch
):
    """FEATURE_TB_TEST_TAB=false in a region's environment (2026-11-19)."""
    from core.config import config

    url = f"{BASE}/test-systems/{test_system['id']}/record-types"
    offered = client.get(url, headers=admin_headers).json()
    assert "tb-tests" in offered and len(offered) == 14

    monkeypatch.setattr(config, "FEATURE_TB_TEST_TAB", False)
    offered = client.get(url, headers=admin_headers).json()
    assert "tb-tests" not in offered and len(offered) == 13
