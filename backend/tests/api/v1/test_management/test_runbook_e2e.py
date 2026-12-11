"""The colony runbook, executed.

One tenant, from an empty database to a colony with dosing history, health
records and a due-date board — in the order a vivarium actually does it.

Feature-by-feature tests pass while the module is still broken, because the
failures that matter live at the seams: HR owns the species, Products owns the
flag that makes a purchase line an animal, Purchase owns the line, and every
derived figure on the colony board reads across all of them. Each scenario
carries the tenant it built into the next, so a break surfaces where it
happens rather than as a mass failure in whatever ran first.

Run in file order. `pytest -k runbook` gives the whole chain; a single scenario
alone will fail on preconditions it did not build, which is the point.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core.security import generate_otp

# One worker for the whole chain. CI runs `pytest -n 4` and a worker is a
# separate process, so the default scatter would open s3 on an empty STATE.
pytestmark = pytest.mark.xdist_group("test_management_runbook")

BASE = "/test_management"

# Carried between scenarios — each leaves the tenant in the state the next
# assumes.
STATE: dict = {}

TODAY = date.today()


# ── The tenant ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def tenant(db):
    """A company of this module's own.

    Not the shared test tenant: this runbook counts animals, reads the whole
    species board and asserts a due list is empty, none of which survives
    another suite committing its own colony into the same company.
    """
    from api.v1.company.models import Company
    from api.v1.products.seed import seed_products_defaults
    from api.v1.sequences.seed import seed_sequences_for_company
    from api.v1.test_management.seed import _seed_colony_statuses, _seed_exam_parts

    company = Company(id=uuid.uuid4(), company_name=f"Runbook {uuid.uuid4().hex[:8]}")
    db.add(company)
    db.commit()

    # The startup seeds, structural defaults only. No business data — that is
    # what the scenarios below build.
    seed_sequences_for_company(db, company.id)
    _seed_exam_parts(db, company.id)
    _seed_colony_statuses(db, company.id)
    seed_products_defaults(db)
    db.commit()
    return company


def _user(client, db, company, groups):
    from api.v1.security_groups.models import SecurityGroup, UserGroup
    from api.v1.users.models import User

    email = f"run_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    client.post(
        "/auth/verify-email",
        json={"email": email, "otp": generate_otp(user.secret)},
    )
    db.refresh(user)
    user.company_id = company.id
    for app_name, group_name in groups:
        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == app_name, SecurityGroup.name == group_name
            )
            .first()
        )
        db.add(UserGroup(user_id=user.id, group_id=group.id, company_id=company.id))
    db.flush()
    # As granting them in Settings does: the technician is a Veterinary User
    # and the vet a Veterinary Manager, where the records are entered.
    from api.v1.security_groups.services import sync_companion_groups

    sync_companion_groups(db, user)
    db.commit()

    token = client.post("/auth/token", data={"username": email, "password": password})
    assert token.status_code == 200, token.text
    return {"Authorization": f"Bearer {token.json()['access_token']}"}


@pytest.fixture(scope="module")
def vet(client, db, tenant):
    """The colony manager — configures, records, countersigns, and files the
    pain categories for the USDA."""
    return _user(
        client,
        db,
        tenant,
        [
            ("test_management", "Test System User"),
            ("test_management", "Test System Super User"),
            ("test_management", "Test System Archivist"),
            ("test_management", "Pain Reporting"),
        ],
    )


@pytest.fixture(scope="module")
def technician(client, db, tenant):
    """Records weights and exams. Cannot configure, cannot countersign."""
    return _user(client, db, tenant, [("test_management", "Test System User")])


# ── S1. Configure the species ─────────────────────────────────────────────────


def test_s1_the_vet_configures_a_species(client, db, tenant, vet):
    """Before anything else: what species, resting how long, examined how often.

    An unconfigured species is not an error — availability reads it as no rest
    period — but the board flags it, and this is the step that clears the flag.
    """
    from api.v1.hr.models import Species

    species = Species(company_id=tenant.id, name="Beagle Dog")
    db.add(species)
    db.commit()
    db.refresh(species)
    STATE["species_id"] = str(species.id)

    policy = client.put(
        f"{BASE}/species-policies",
        headers=vet,
        json={
            "species_id": STATE["species_id"],
            "rest_days_after_study": 30,
            "rest_days_after_routine_check": 3,
            "physical_interval_months": 12,
        },
    )
    assert policy.status_code == 200, policy.text

    strain = client.post(
        f"{BASE}/strains",
        headers=vet,
        json={"species_id": STATE["species_id"], "name": "Beagle"},
    )
    assert strain.status_code == 201, strain.text
    STATE["strain_id"] = strain.json()["id"]


# ── S2. Six beagles arrive against a purchase order ───────────────────────────


def test_s2_six_beagles_arrive_from_a_purchase_line(client, db, tenant, vet):
    """The seam: Products flags the product as a live animal, Purchase carries
    the order, and this module mints one colony record per unit."""
    from api.v1.partners.models import Partner
    from api.v1.products.models import ProductTemplate, ProductVariant
    from api.v1.products.services import _default_category, _default_uom
    from api.v1.purchase.models import (
        PurchaseOrder,
        PurchaseOrderLine,
        PurchaseOrderState,
    )
    from api.v1.test_management.models import Sex

    uom = _default_uom(db, tenant.id)
    category = _default_category(db, tenant.id)
    template = ProductTemplate(
        company_id=tenant.id,
        name="Beagle Dog, male",
        uom_id=uom.id,
        uom_po_id=uom.id,
        categ_id=category.id if category else None,
        is_test_system=True,
        species_id=uuid.UUID(STATE["species_id"]),
        sex=Sex.male,
    )
    db.add(template)
    db.flush()
    variant = ProductVariant(company_id=tenant.id, product_tmpl_id=template.id)
    db.add(variant)

    vendor = Partner(company_id=tenant.id, name="Marshall BioResources")
    db.add(vendor)
    db.flush()

    order = PurchaseOrder(
        company_id=tenant.id,
        name=f"PO-{uuid.uuid4().hex[:6]}",
        vendor_id=vendor.id,
        date_order=TODAY,
        # Confirmed — the beagles have been ordered, not merely quoted.
        state=PurchaseOrderState.purchase,
    )
    db.add(order)
    db.flush()
    line = PurchaseOrderLine(
        company_id=tenant.id,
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

    preview = client.get(f"{BASE}/intake/purchase-order-lines/{line.id}", headers=vet)
    assert preview.status_code == 200, preview.text
    assert preview.json()["quantity"] == 6
    assert preview.json()["already_created"] is False

    created = client.post(f"{BASE}/intake/purchase-order-lines/{line.id}", headers=vet)
    assert created.status_code == 201, created.text
    animals = created.json()
    assert len(animals) == 6
    assert len({a["name"] for a in animals}) == 6, "each needs its own number"

    STATE["line_id"] = str(line.id)
    STATE["animals"] = [a["id"] for a in animals]
    STATE["names"] = [a["name"] for a in animals]

    # Every one of them is available: alive, not archived, never on a study.
    # This is the branch the addon's cron never reached.
    assert all(a["is_available"] for a in animals)


def test_s3_the_same_line_cannot_be_taken_in_twice(client, vet):
    """The double-click. Odoo wrote its flag after creating the animals with
    nothing in between, so a second press produced twelve."""
    again = client.post(
        f"{BASE}/intake/purchase-order-lines/{STATE['line_id']}", headers=vet
    )
    assert again.status_code == 409, again.text

    listing = client.get(f"{BASE}/test-systems?size=100", headers=vet)
    assert listing.json()["total"] == 6


# ── S4. Chip and weigh the colony ─────────────────────────────────────────────


def test_s4_the_technician_chips_and_weighs_them(client, technician, vet):
    """A technician can record against an animal without being able to reshape
    the rules it lives under."""
    for index, animal_id in enumerate(STATE["animals"]):
        chip = f"98514100000{index:04d}"
        patched = client.patch(
            f"{BASE}/test-systems/{animal_id}",
            headers=technician,
            json={
                "chip_id": chip,
                "date_of_birth": (TODAY - timedelta(days=730)).isoformat(),
            },
        )
        assert patched.status_code == 200, patched.text

        weighed = client.post(
            f"{BASE}/test-systems/{animal_id}/weights",
            headers=technician,
            json={
                "value": str(Decimal("10") + index),
                "unit": "kilograms",
                "weighed_on": (TODAY - timedelta(days=7)).isoformat(),
            },
        )
        assert weighed.status_code == 201, weighed.text

    STATE["chips"] = [f"98514100000{i:04d}" for i in range(6)]

    # And cannot touch configuration.
    refused = client.post(
        f"{BASE}/strains",
        headers=technician,
        json={"species_id": STATE["species_id"], "name": "Invented"},
    )
    assert refused.status_code == 403


def test_s5_a_correction_sheet_updates_rather_than_duplicating(client, technician):
    """The bulk import. Re-weighed yesterday, uploaded as a sheet — the same
    animals on a new date, so six new rows; then the same sheet again, which
    must change nothing."""
    header = "id,weight,Weighing Date\n"
    rows = "\n".join(
        f"{chip},{11 + i},{(TODAY - timedelta(days=1)).isoformat()}"
        for i, chip in enumerate(STATE["chips"])
    )
    content = (header + rows).encode()

    first = client.post(
        f"{BASE}/weights/import",
        headers=technician,
        files={"file": ("bench.csv", content, "text/csv")},
        data={"match_by": "chip_id", "unit": "kilograms"},
    )
    assert first.status_code == 200, first.text
    assert first.json()["to_create"] == 6
    assert first.json()["errors"] == 0

    second = client.post(
        f"{BASE}/weights/import",
        headers=technician,
        files={"file": ("bench.csv", content, "text/csv")},
        data={"match_by": "chip_id", "unit": "kilograms"},
    )
    assert second.json()["to_create"] == 0
    assert second.json()["to_update"] == 6

    # The newest weighing is current, not the last row written — the import ran
    # twice and the second pass touched the same date.
    animal = client.get(
        f"{BASE}/test-systems/{STATE['animals'][0]}", headers=technician
    )
    assert Decimal(animal.json()["current_weight_grams"]) == Decimal("11000")


# ── S6. One animal goes on a study ────────────────────────────────────────────


def test_s6_an_animal_goes_on_a_study_and_stops_being_available(client, vet):
    animal_id = STATE["animals"][0]
    assignment = client.post(
        f"{BASE}/test-systems/{animal_id}/study-assignments",
        headers=vet,
        json={
            "study_number": "1125-9054",
            "initiated_on": (TODAY - timedelta(days=40)).isoformat(),
            "pain_category": "d",
            "dose_route": "Oral (Gavage)",
        },
    )
    assert assignment.status_code == 201, assignment.text
    STATE["assignment_id"] = assignment.json()["id"]

    read = client.get(f"{BASE}/test-systems/{animal_id}", headers=vet)
    assert read.json()["is_available"] is False
    assert read.json()["unavailable_reason"] == "On study 1125-9054"

    board = client.get(f"{BASE}/dashboard/species", headers=vet)
    row = board.json()[0]
    assert row["alive"] == 6
    assert row["available"] == 5, "the one on study has left the pool"
    assert row["has_policy"] is True


def test_s7_closing_the_study_starts_the_rest_period(client, vet):
    """Closed five days ago against a thirty-day policy — the animal is resting,
    and the reason says for how much longer."""
    closed = client.patch(
        f"{BASE}/test-systems/{STATE['animals'][0]}/study-assignments/{STATE['assignment_id']}",
        headers=vet,
        json={"closed_on": (TODAY - timedelta(days=5)).isoformat()},
    )
    assert closed.status_code == 200, closed.text

    read = client.get(f"{BASE}/test-systems/{STATE['animals'][0]}", headers=vet)
    assert read.json()["is_available"] is False
    assert read.json()["unavailable_reason"] == "Resting 5 of 30 days · 25 to go"
    assert read.json()["times_dosed"] == 1
    assert read.json()["highest_pain_category"] == "d"


def test_s8_the_same_animal_is_free_again_once_rested(client, vet):
    """Read as at a date past the rest period. Availability is derived, so the
    answer moves with the date without anything being rewritten — which is the
    whole reason it is not a column."""
    future = (TODAY + timedelta(days=26)).isoformat()
    listing = client.get(
        f"{BASE}/test-systems?available_only=true&on={future}&size=100", headers=vet
    )
    assert listing.status_code == 200, listing.text
    ids = {item["id"] for item in listing.json()["items"]}
    assert STATE["animals"][0] in ids


# ── S9. Health records and the countersignature ───────────────────────────────


def test_s9_the_technician_examines_and_the_vet_countersigns(client, technician, vet):
    parts = client.get(f"{BASE}/exam-parts", headers=technician).json()
    assert len(parts) == 8, "the eight seeded body parts"

    exam = client.post(
        f"{BASE}/test-systems/{STATE['animals'][1]}/physical-exams",
        headers=technician,
        json={
            "examined_on": TODAY.isoformat(),
            "findings": [
                {"part_id": parts[0]["id"], "appearance": "normal"},
                {
                    "part_id": parts[1]["id"],
                    "appearance": "abnormal",
                    "description": "Slight discharge, left eye",
                },
            ],
        },
    )
    assert exam.status_code == 201, exam.text
    exam_id = exam.json()["id"]

    # The examiner cannot sign their own work, and holds no `review_exam` verb
    # in any case.
    own = client.post(
        f"{BASE}/test-systems/{STATE['animals'][1]}/physical-exams/{exam_id}/review",
        headers=technician,
    )
    assert own.status_code == 403

    signed = client.post(
        f"{BASE}/test-systems/{STATE['animals'][1]}/physical-exams/{exam_id}/review",
        headers=vet,
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["is_reviewed"] is True

    # And the exam is frozen.
    edit = client.patch(
        f"{BASE}/test-systems/{STATE['animals'][1]}/physical-exams/{exam_id}",
        headers=vet,
        json={"comment": "second thoughts"},
    )
    assert edit.status_code == 409

    # The physical due date now follows the species policy — twelve months.
    read = client.get(f"{BASE}/test-systems/{STATE['animals'][1]}", headers=vet)
    assert read.json()["last_physical_on"] == TODAY.isoformat()
    assert read.json()["physical_due_on"] is not None


def test_s10_vaccinations_fall_due_and_reach_the_board(client, vet):
    """One animal vaccinated a year and a month ago, one vaccinated today."""
    overdue_animal = STATE["animals"][2]
    current_animal = STATE["animals"][3]

    for animal_id, given in (
        (overdue_animal, TODAY - timedelta(days=400)),
        (current_animal, TODAY),
    ):
        response = client.post(
            f"{BASE}/test-systems/{animal_id}/vaccinations",
            headers=vet,
            json={
                "vaccine_type": "rabies",
                "given_on": given.isoformat(),
                "interval_count": 1,
                "interval_unit": "years",
            },
        )
        assert response.status_code == 201, response.text

    due = client.get(f"{BASE}/dashboard/due", headers=vet)
    assert due.status_code == 200, due.text
    items = due.json()
    assert len(items) == 1, "only the overdue one is inside the window"
    assert items[0]["test_system_id"] == overdue_animal
    assert items[0]["is_overdue"] is True
    assert items[0]["label"] == "Rabies"

    # Boosting it clears it from the board — the superseded row's date was
    # satisfied by the dose that replaced it.
    boosted = client.post(
        f"{BASE}/test-systems/{overdue_animal}/vaccinations",
        headers=vet,
        json={
            "vaccine_type": "rabies",
            "given_on": TODAY.isoformat(),
            "interval_count": 1,
            "interval_unit": "years",
        },
    )
    assert boosted.status_code == 201, boosted.text
    assert client.get(f"{BASE}/dashboard/due", headers=vet).json() == []


# ── S11. One dies, and the figures follow ─────────────────────────────────────


def test_s11_a_death_leaves_the_living_figures(client, vet):
    dead = STATE["animals"][5]
    response = client.patch(
        f"{BASE}/test-systems/{dead}",
        headers=vet,
        json={"date_of_death": TODAY.isoformat()},
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_available"] is False
    assert response.json()["unavailable_reason"] == "Deceased"

    board = client.get(f"{BASE}/dashboard/species", headers=vet).json()[0]
    assert board["total"] == 6, "the colony record survives the animal"
    assert board["alive"] == 5
    # One dead, one resting.
    assert board["available"] == 4


# ── S12. The reports the regulator asks for ───────────────────────────────────


def test_s12_the_reports_read_the_colony_they_were_built_from(client, db, tenant, vet):
    from api.v1.test_management.report_contexts import (
        census_pdf_ctx,
        pain_category_pdf_ctx,
    )

    pain = pain_category_pdf_ctx(db, company_id=tenant.id)
    row = next(r for r in pain["rows"] if r["species"] == "Beagle Dog")
    assert row["cat_d"] == 1, "the one animal that was dosed, at its highest category"
    assert row["not_used"] == 5
    assert row["total"] == 6

    census = census_pdf_ctx(db, company_id=tenant.id)
    assert census["stats"]["total"] == 6
    assert census["stats"]["alive"] == 5
    assert len(census["items"]) == 6

    # And both PDFs compile against this tenant's real data. The census and
    # Pain Category are reports in the catalogue now, asked for as PDFs.
    for path in ("pain-category?format=pdf", "census?format=pdf"):
        pdf = client.get(f"{BASE}/reports/{path}", headers=vet)
        assert pdf.status_code == 200, pdf.text
        assert pdf.content[:4] == b"%PDF"


def test_s13_nothing_of_this_reached_another_tenant(client, db):
    """The last thing the runbook checks. Six animals, two users, a purchase
    order and a dozen records later, a second tenant sees none of it."""
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    other = Company(id=uuid.uuid4(), company_name=f"Bystander {uuid.uuid4().hex[:6]}")
    db.add(other)
    db.commit()
    seed_sequences_for_company(db, other.id)
    db.commit()

    headers = _user(
        client,
        db,
        other,
        [
            ("test_management", "Test System User"),
            ("test_management", "Test System Super User"),
            ("test_management", "Test System Archivist"),
        ],
    )

    assert client.get(f"{BASE}/test-systems", headers=headers).json()["total"] == 0
    assert client.get(f"{BASE}/dashboard/species", headers=headers).json() == []
    assert client.get(f"{BASE}/dashboard/due", headers=headers).json() == []
    assert client.get(f"{BASE}/strains", headers=headers).json() == []

    # Including by direct id — the animal exists, and is still 404 here.
    read = client.get(f"{BASE}/test-systems/{STATE['animals'][0]}", headers=headers)
    assert read.status_code == 404
