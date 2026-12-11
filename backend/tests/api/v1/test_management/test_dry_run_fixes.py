"""What the how-to guide's dry run found (Nii, 2026-10-12), each pinned so it
stays fixed. The dry run signed in as the module's own role users, not an
admin, which is how most of these showed:

- A Test System Manager could not save the Test System Products tab, and a
  Test System User got an empty Client picker: both went through another
  app's API, which needs that app's role too.
- Every Performed By, Examined By and Reviewed By read as an email address.
- An in-use catalogue entry was refused with "Deactivate it instead", and
  Configuration has no Deactivate.
- A weighing sheet dated 10/05/2026 was filed on 10 May in a month/day/year
  company.
- The Physical Exam Report described two sheets it no longer has.
"""

import uuid

from api.v1.company.models import Company
from api.v1.partners.models import Partner
from api.v1.products.models import ProductTemplate, ProductType, UoM, UoMCategory
from api.v1.user_profiles.models import UserProfile

from .conftest import BASE


def _product(db, company_id, name):
    category = UoMCategory(company_id=company_id, name=f"C{uuid.uuid4().hex[:6]}")
    db.add(category)
    db.flush()
    unit = UoM(company_id=company_id, category_id=category.id, name="Units")
    db.add(unit)
    db.flush()
    row = ProductTemplate(
        company_id=company_id,
        name=name,
        type=ProductType.consu,
        uom_id=unit.id,
        uom_po_id=unit.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# ── Test System Products, saved under this module's configure right ─────────


def test_a_manager_adds_a_product_and_sets_its_species_and_sex(
    client, db, manager_headers, tms_company, species
):
    product = _product(db, tms_company.id, "Common marmoset, adult")
    url = f"{BASE}/test-system-products/{product.id}"

    added = client.patch(url, headers=manager_headers, json={"is_test_system": True})
    assert added.status_code == 200, added.text
    assert added.json()["is_test_system"] is True

    set_up = client.patch(
        url,
        headers=manager_headers,
        json={"species_id": str(species.id), "sex": "female"},
    )
    assert set_up.status_code == 200, set_up.text
    assert set_up.json()["species"]["id"] == str(species.id)
    assert set_up.json()["sex"] == "female"
    listed = client.get(f"{BASE}/test-system-products", headers=manager_headers)
    assert [r["name"] for r in listed.json()] == ["Common marmoset, adult"]


def test_taking_a_product_off_the_list_clears_its_species_and_sex(
    client, db, manager_headers, tms_company, species
):
    product = _product(db, tms_company.id, "Beagle, male")
    url = f"{BASE}/test-system-products/{product.id}"
    client.patch(
        url,
        headers=manager_headers,
        json={"is_test_system": True, "species_id": str(species.id), "sex": "male"},
    )

    removed = client.patch(url, headers=manager_headers, json={"is_test_system": False})
    assert removed.status_code == 200, removed.text
    assert removed.json() | {"id": None} == {
        "id": None,
        "name": "Beagle, male",
        "default_code": None,
        "is_test_system": False,
        "species_id": None,
        "species": None,
        "sex": None,
    }


def test_the_products_save_needs_configure_and_stays_in_the_tenant(
    client, db, user_headers, manager_headers, other_company
):
    theirs = _product(db, other_company.id, "Their marmoset")
    assert (
        client.patch(
            f"{BASE}/test-system-products/{theirs.id}",
            headers=user_headers,
            json={"is_test_system": True},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"{BASE}/test-system-products/{theirs.id}",
            headers=manager_headers,
            json={"is_test_system": True},
        ).status_code
        == 404
    )


# ── Clients for a study record, under this module's read right ──────────────


def test_a_technician_without_a_contacts_role_lists_the_clients(
    client, db, user_headers, viewer_headers, tms_company, other_company
):
    db.add_all(
        [
            Partner(company_id=tms_company.id, name="Nova Pharma Ltd"),
            Partner(company_id=tms_company.id, name="Acme Biotech"),
            Partner(company_id=tms_company.id, name="Gone Ltd", is_active=False),
            Partner(company_id=other_company.id, name="Their Client"),
        ]
    )
    db.commit()

    for headers in (user_headers, viewer_headers):
        response = client.get(f"{BASE}/client-options", headers=headers)
        assert response.status_code == 200, response.text
        names = [row["name"] for row in response.json()]
        assert "Acme Biotech" in names and "Nova Pharma Ltd" in names
        assert names.index("Acme Biotech") < names.index("Nova Pharma Ltd")
        assert "Gone Ltd" not in names
        assert "Their Client" not in names


# ── People by name ──────────────────────────────────────────────────────────


def test_a_line_names_who_performed_it_not_their_email(
    client, db, user_headers, test_system
):
    url = f"{BASE}/test-systems/{test_system['id']}/weights"
    created = client.post(
        url,
        headers=user_headers,
        json={"weighed_on": "2026-10-01", "value": "469.3", "unit": "grams"},
    )
    assert created.status_code == 201, created.text
    performer = created.json()["recorded_by"]["id"]
    profile = db.query(UserProfile).filter(UserProfile.user_id == performer).one()
    profile.full_name = "Tom Technician"
    db.commit()

    rows = client.get(url, headers=user_headers).json()
    assert rows[0]["recorded_by"]["name"] == "Tom Technician"


# ── Catalogue entries in use ────────────────────────────────────────────────


def test_an_entry_in_use_is_refused_without_pointing_at_a_deactivate_button(
    client, manager_headers, admin_headers, species
):
    status_row = client.post(
        f"{BASE}/colony-statuses", headers=manager_headers, json={"name": "Quarantine"}
    ).json()
    location = client.post(
        f"{BASE}/locations", headers=manager_headers, json={"name": "Cage 142-3"}
    ).json()
    created = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={
            "species_id": str(species.id),
            "status_id": status_row["id"],
            "location_id": location["id"],
        },
    )
    assert created.status_code == 201, created.text

    refused = client.delete(
        f"{BASE}/colony-statuses/{status_row['id']}", headers=manager_headers
    )
    assert refused.status_code == 409
    message = refused.json()["message"]
    assert message == (
        "That status is in use by one or more test systems, so it cannot be deleted."
    )

    housed = client.delete(
        f"{BASE}/locations/{location['id']}", headers=manager_headers
    )
    assert housed.status_code == 409
    assert housed.json()["message"] == (
        "Test systems are housed at that location. Move them out before deleting it."
    )
    assert "eactivate" not in message + housed.json()["message"]


# ── Sheet dates read in the company's own order ─────────────────────────────


def _preview(client, headers, rows):
    content = "\n".join(",".join(row) for row in rows).encode("utf-8")
    response = client.post(
        f"{BASE}/weights/import/preview",
        headers=headers,
        files={"file": ("weights.csv", content, "application/octet-stream")},
        data={"match_by": "number", "unit": "grams"},
    )
    assert response.status_code == 200, response.text
    return response.json()["rows"]


def _set_date_format(db, company_id, date_format):
    company = db.query(Company).filter(Company.id == company_id).one()
    company.date_format = date_format
    db.commit()


def test_a_month_first_company_reads_10_05_as_5_october(
    client, db, user_headers, tms_company, test_system
):
    _set_date_format(db, tms_company.id, "MM/DD/YYYY")
    name = test_system["name"]
    rows = _preview(
        client,
        user_headers,
        [["ID number", "Weight", "Date"], [name, "473.5", "10/05/2026"]],
    )
    assert rows[0]["weighed_on"] == "2026-10-05"


def test_a_day_first_company_reads_10_05_as_10_may(
    client, db, user_headers, tms_company, test_system
):
    _set_date_format(db, tms_company.id, "DD/MM/YYYY")
    rows = _preview(
        client,
        user_headers,
        [["ID number", "Weight", "Date"], [test_system["name"], "473.5", "10/05/2026"]],
    )
    assert rows[0]["weighed_on"] == "2026-05-10"


def test_a_date_only_one_order_can_read_is_still_read(
    client, db, user_headers, tms_company, test_system
):
    _set_date_format(db, tms_company.id, "MM/DD/YYYY")
    rows = _preview(
        client,
        user_headers,
        [["ID number", "Weight", "Date"], [test_system["name"], "473.5", "25/10/2026"]],
    )
    assert rows[0]["weighed_on"] == "2026-10-25"


# ── The report picker describes the report it runs ──────────────────────────


def test_the_physical_exam_report_is_described_as_its_one_sheet(client, viewer_headers):
    reports = client.get(f"{BASE}/reports", headers=viewer_headers).json()
    physical = next(r for r in reports if r["key"] == "physical")
    assert physical["description"] == (
        "Every physical exam in the period, one row each, with every field of "
        "the exam form and who countersigned it."
    )
    assert "sheet of findings" not in physical["description"]


# ── Duplicates named, not "a conflicting record" ────────────────────────────


def test_a_second_animal_with_the_same_id_number_is_refused_by_name(
    client, admin_headers, species
):
    first = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "name": "M2519"},
    )
    assert first.status_code == 201, first.text
    second = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "name": "M2519"},
    )
    assert second.status_code == 409
    assert second.json()["message"] == (
        "There is already a test system with the ID number M2519."
    )
    other = client.post(
        f"{BASE}/test-systems",
        headers=admin_headers,
        json={"species_id": str(species.id), "name": "M2520"},
    ).json()
    renamed = client.patch(
        f"{BASE}/test-systems/{other['id']}",
        headers=admin_headers,
        json={"name": "M2519"},
    )
    assert renamed.status_code == 409
    assert "ID number M2519" in renamed.json()["message"]
    # Saving an animal under its own number is not a clash with itself.
    again = client.patch(
        f"{BASE}/test-systems/{first.json()['id']}",
        headers=admin_headers,
        json={"name": "M2519", "temperament": "Calm"},
    )
    assert again.status_code == 200, again.text


def test_a_second_catalogue_entry_with_the_same_name_is_refused_by_name(
    client, manager_headers, species
):
    for path, label in (
        ("locations", "location"),
        ("colony-statuses", "status"),
        ("procedure-types", "procedure type"),
    ):
        made = client.post(
            f"{BASE}/{path}", headers=manager_headers, json={"name": "Cage 143-1"}
        )
        assert made.status_code == 201, made.text
        again = client.post(
            f"{BASE}/{path}", headers=manager_headers, json={"name": "Cage 143-1"}
        )
        assert again.status_code == 409, path
        assert (
            again.json()["message"] == f"There is already a {label} named Cage 143-1."
        )

    strain = {"species_id": str(species.id), "name": "Beagle"}
    assert (
        client.post(f"{BASE}/strains", headers=manager_headers, json=strain).status_code
        == 201
    )
    twice = client.post(f"{BASE}/strains", headers=manager_headers, json=strain)
    assert twice.status_code == 409
    assert twice.json()["message"] == "That species already has a strain named Beagle."


# ── An animal's own changes, in words ───────────────────────────────────────


def test_editing_an_animal_notes_names_not_ids(client, manager_headers, species):
    statuses = {
        name: client.post(
            f"{BASE}/colony-statuses", headers=manager_headers, json={"name": name}
        ).json()
        for name in ("Holding", "Quarantine")
    }
    cages = {
        name: client.post(
            f"{BASE}/locations", headers=manager_headers, json={"name": name}
        ).json()
        for name in ("Cage 142-3", "Cage 143-1")
    }
    animal = client.post(
        f"{BASE}/test-systems",
        headers=manager_headers,
        json={
            "species_id": str(species.id),
            "name": "M2273",
            "status_id": statuses["Holding"]["id"],
            "location_id": cages["Cage 142-3"]["id"],
        },
    ).json()

    response = client.patch(
        f"{BASE}/test-systems/{animal['id']}",
        headers=manager_headers,
        json={
            "status_id": statuses["Quarantine"]["id"],
            "location_id": cages["Cage 143-1"]["id"],
            "temperament": "Dominant",
        },
    )
    assert response.status_code == 200, response.text

    thread = client.get(
        f"/chatter/tms.test_system/{animal['id']}/messages", headers=manager_headers
    ).json()
    text = " ".join(str(m) for m in thread)
    assert any(
        m["body"]
        == "M2273 edited: Current Status Holding → Quarantine; Location Cage 142-3 → Cage 143-1"
        for m in thread
    ), thread
    for row in (*statuses.values(), *cages.values()):
        assert row["id"] not in text
