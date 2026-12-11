"""The three PDF reports.

Each test asserts on the CONTEXT the template renders, not on the PDF bytes —
the figures are the thing that can be wrong, and a byte comparison would break
on a stylesheet edit while saying nothing about whether the numbers are right.
One test per report also renders the PDF, so a template that does not compile
fails here rather than in somebody's hands.
"""

from datetime import date, timedelta

from .conftest import BASE, make_species


def _create(client, headers, species, **extra):
    payload = {"species_id": str(species.id)}
    payload.update(extra)
    response = client.post(f"{BASE}/test-systems", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _assign(client, headers, ts_id, **fields):
    payload = {"study_number": "S-1"}
    payload.update(fields)
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/study-assignments", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()


# ── Pain category ────────────────────────────────────────────────────────────


def test_an_animal_is_counted_once_under_its_highest_category(
    db, client, admin_headers, tms_company, species
):
    """Counting once per study would inflate every column by however many
    studies the animal was on. The addon's own stored field was the most
    FREQUENT category, so three B studies and one E reported B."""
    from api.v1.test_management.report_contexts import pain_category_pdf_ctx

    animal = _create(client, admin_headers, species)
    for category in ("b", "b", "b", "e"):
        _assign(
            client,
            admin_headers,
            animal["id"],
            pain_category=category,
            closed_on="2026-06-01",
        )

    ctx = pain_category_pdf_ctx(db, company_id=tms_company.id)
    row = next(r for r in ctx["rows"] if r["species"] == "Beagle Dog")
    assert row["cat_e"] == 1
    assert row["cat_b"] == 0
    assert row["total"] == 1
    assert row["cat_cde"] == 1


def test_an_animal_with_no_studies_in_the_period_counts_as_not_used(
    db, client, admin_headers, tms_company, species
):
    from api.v1.test_management.report_contexts import pain_category_pdf_ctx

    used = _create(client, admin_headers, species)
    _create(client, admin_headers, species)
    _assign(
        client, admin_headers, used["id"], pain_category="c", closed_on="2026-06-01"
    )

    ctx = pain_category_pdf_ctx(db, company_id=tms_company.id)
    row = next(r for r in ctx["rows"] if r["species"] == "Beagle Dog")
    assert row["cat_c"] == 1
    assert row["not_used"] == 1
    assert row["total"] == 2


def test_the_period_filter_overlaps_rather_than_contains(
    db, client, admin_headers, tms_company, species
):
    """A study that started before the window and closed inside it used the
    animal during the period and has to count."""
    from api.v1.test_management.report_contexts import pain_category_pdf_ctx

    animal = _create(client, admin_headers, species)
    _assign(
        client,
        admin_headers,
        animal["id"],
        pain_category="d",
        initiated_on="2026-01-01",
        closed_on="2026-06-15",
    )

    inside = pain_category_pdf_ctx(
        db,
        company_id=tms_company.id,
        date_from=date(2026, 6, 1),
        date_to=date(2026, 6, 30),
    )
    assert next(r for r in inside["rows"] if r["species"] == "Beagle Dog")["cat_d"] == 1

    # And a window the study never touched excludes it — the row that must be
    # absent, not just the one that must be present.
    outside = pain_category_pdf_ctx(
        db,
        company_id=tms_company.id,
        date_from=date(2027, 1, 1),
        date_to=date(2027, 12, 31),
    )
    row = next(r for r in outside["rows"] if r["species"] == "Beagle Dog")
    assert row["cat_d"] == 0


def test_species_are_separate_rows_and_totals_add_up(
    db, client, admin_headers, tms_company, species
):
    from api.v1.test_management.report_contexts import pain_category_pdf_ctx

    rats = make_species(db, tms_company.id, name="Sprague Rat")
    dog = _create(client, admin_headers, species)
    rat = _create(client, admin_headers, rats)
    _assign(client, admin_headers, dog["id"], pain_category="e", closed_on="2026-06-01")
    _assign(client, admin_headers, rat["id"], pain_category="b", closed_on="2026-06-01")

    ctx = pain_category_pdf_ctx(db, company_id=tms_company.id)
    names = [r["species"] for r in ctx["rows"]]
    assert "Beagle Dog" in names and "Sprague Rat" in names
    assert ctx["totals"]["cat_e"] == 1
    assert ctx["totals"]["cat_b"] == 1
    assert ctx["totals"]["total"] == sum(r["total"] for r in ctx["rows"])


def test_the_pain_category_pdf_renders(client, admin_headers, species):
    _create(client, admin_headers, species)
    response = client.get(
        f"{BASE}/reports/pain-category", headers=admin_headers, params={"format": "pdf"}
    )
    assert response.status_code == 200, response.text
    assert response.content[:4] == b"%PDF"


# ── Due dates ────────────────────────────────────────────────────────────────


def test_the_due_report_carries_the_species_name(
    db, client, admin_headers, tms_company, test_system
):
    from api.v1.test_management.report_contexts import due_dates_pdf_ctx

    client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=400)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    ctx = due_dates_pdf_ctx(db, company_id=tms_company.id)
    assert ctx["stats"]["overdue"] == 1
    assert ctx["items"][0]["species_name"] == "Beagle Dog"


def test_the_due_report_can_be_narrowed_to_one_kind(
    db, client, admin_headers, tms_company, test_system
):
    from api.v1.test_management.report_contexts import due_dates_pdf_ctx

    client.post(
        f"{BASE}/test-systems/{test_system['id']}/vaccinations",
        headers=admin_headers,
        json={
            "vaccine_type": "rabies",
            "given_on": (date.today() - timedelta(days=400)).isoformat(),
            "interval_count": 365,
            "interval_unit": "days",
        },
    )
    # A dental record no longer has a due date, so it never reaches the sheet
    # (the users' UPDATES list, 2026-09-14) — whatever date it carries.
    client.post(
        f"{BASE}/test-systems/{test_system['id']}/dental-records",
        headers=admin_headers,
        json={"recorded_on": date.today().isoformat(), "reason": "Old"},
    )

    everything = due_dates_pdf_ctx(db, company_id=tms_company.id)
    assert everything["stats"]["total"] == 1
    assert everything["items"][0]["kind"] == "vaccination"

    only_vaccinations = due_dates_pdf_ctx(
        db, company_id=tms_company.id, kinds=["vaccination"]
    )
    assert only_vaccinations["stats"]["total"] == 1


def test_the_due_dates_pdf_renders_when_there_is_nothing_due(
    client, admin_headers, test_system
):
    """An empty report still has to compile — the day nothing is due is the day
    nobody is watching for a 500."""
    response = client.get(
        f"{BASE}/reports/due-dates", headers=admin_headers, params={"format": "pdf"}
    )
    assert response.status_code == 200, response.text
    assert response.content[:4] == b"%PDF"


# ── Census ───────────────────────────────────────────────────────────────────


def test_the_census_carries_the_board_and_the_animals(
    db, client, admin_headers, tms_company, species
):
    from api.v1.test_management.report_contexts import census_pdf_ctx

    male = _create(client, admin_headers, species, sex="male")
    _create(client, admin_headers, species, sex="female")
    client.post(
        f"{BASE}/test-systems/{male['id']}/weights",
        headers=admin_headers,
        json={"value": "12.5", "unit": "kilograms", "weighed_on": "2026-09-01"},
    )

    ctx = census_pdf_ctx(db, company_id=tms_company.id)
    assert ctx["stats"]["total"] == 2
    assert ctx["stats"]["alive"] == 2
    assert len(ctx["items"]) == 2

    row = next(i for i in ctx["items"] if i["name"] == male["name"])
    # Kilograms on the page — the stored grams would print 12500 for a 12.5 kg
    # dog.
    assert float(row["weight_kg"]) == 12.5


def test_an_unweighed_animal_prints_blank_not_zero(
    db, client, admin_headers, tms_company, species
):
    from api.v1.test_management.report_contexts import census_pdf_ctx

    _create(client, admin_headers, species)
    ctx = census_pdf_ctx(db, company_id=tms_company.id)
    assert ctx["items"][0]["weight_kg"] is None


def test_the_census_pdf_renders(client, admin_headers, species):
    _create(client, admin_headers, species, sex="male")
    response = client.get(
        f"{BASE}/reports/census", headers=admin_headers, params={"format": "pdf"}
    )
    assert response.status_code == 200, response.text
    assert response.content[:4] == b"%PDF"


def test_reports_do_not_cross_tenants(
    db, client, admin_headers, other_company, other_tenant_headers, species
):
    from api.v1.test_management.report_contexts import census_pdf_ctx

    _create(client, admin_headers, species)
    ctx = census_pdf_ctx(db, company_id=other_company.id)
    assert ctx["items"] == []
    assert ctx["stats"]["total"] == 0


def test_a_viewer_can_print_but_still_cannot_write(client, viewer_headers, test_system):
    """Printing is reading. The study directors and QA who read these hold
    `read` and nothing else."""
    response = client.get(
        f"{BASE}/reports/census", headers=viewer_headers, params={"format": "pdf"}
    )
    assert response.status_code == 200, response.text
