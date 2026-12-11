"""Study records point at Study Radar's studies and Substance Tracker's
articles (tracker PR 6a).

Odoo linked ``test.study`` to ``study`` and ``test_substance``; Kamilora had the
text only. The text stays — it is what the import brings and what a study
the register does not hold is called — and the links sit beside it.
"""

from api.v1.study_radar.models import Study
from api.v1.substance_tracker.domain.custody import DeaSchedule, SubstanceKind
from api.v1.substance_tracker.models import Substance

from .conftest import BASE


def _study(db, company_id, *, number="S-2026-001", title="Tox 12", **extra):
    row = Study(company_id=company_id, study_number=number, title=title, **extra)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _substance(db, company_id, *, number="CS-0001", name="Ketamine", **extra):
    fields = {"kind": SubstanceKind.controlled, "barcode": number}
    fields.update(extra)
    # The register insists a controlled substance carries its DEA schedule.
    if fields["kind"] == SubstanceKind.controlled:
        fields.setdefault("dea_schedule", DeaSchedule.ii)
    row = Substance(company_id=company_id, number=number, name=name, **fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _assign(client, headers, ts_id, **fields):
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/study-assignments", headers=headers, json=fields
    )
    return response


# ── Studies ──────────────────────────────────────────────────────────────────


def test_picking_a_study_fills_the_number_and_sponsor_from_it(
    client, db, user_headers, test_system, tms_company
):
    partner = client.post(
        "/partners", headers=user_headers, json={"name": "Acme Pharma"}
    )
    sponsor_id = partner.json()["id"] if partner.status_code == 201 else None
    study = _study(db, tms_company.id, sponsor_id=sponsor_id)

    response = _assign(
        client, user_headers, test_system["id"], study_reference_id=str(study.id)
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["study_number"] == "S-2026-001"
    assert body["study"] == {"id": str(study.id), "name": "S-2026-001 · Tox 12"}
    if sponsor_id:
        assert body["sponsor"]["id"] == sponsor_id


def test_a_typed_number_beside_a_picked_study_is_kept(
    client, db, user_headers, test_system, tms_company
):
    study = _study(db, tms_company.id)
    response = _assign(
        client,
        user_headers,
        test_system["id"],
        study_reference_id=str(study.id),
        study_number="Tox 12 — day 3",
    )
    assert response.status_code == 201, response.text
    assert response.json()["study_number"] == "Tox 12 — day 3"


def test_a_study_record_needs_a_study_or_a_number(client, user_headers, test_system):
    response = _assign(client, user_headers, test_system["id"], pain_category="c")
    assert response.status_code == 422, response.text
    typed = _assign(client, user_headers, test_system["id"], study_number="Legacy 7")
    assert typed.status_code == 201, typed.text
    assert typed.json()["study"] is None


def test_another_tenants_study_is_not_found(
    client, db, user_headers, test_system, other_company
):
    theirs = _study(db, other_company.id)
    response = _assign(
        client, user_headers, test_system["id"], study_reference_id=str(theirs.id)
    )
    assert response.status_code == 404, response.text


def test_removing_the_study_leaves_the_record_and_its_number(
    client, db, user_headers, test_system, tms_company
):
    study = _study(db, tms_company.id)
    created = _assign(
        client, user_headers, test_system["id"], study_reference_id=str(study.id)
    ).json()

    db.delete(db.get(Study, study.id))
    db.commit()

    rows = client.get(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=user_headers,
    ).json()
    row = next(r for r in rows if r["id"] == created["id"])
    assert row["study"] is None
    assert row["study_reference_id"] is None
    assert row["study_number"] == "S-2026-001"


def test_picking_a_study_on_update_fills_a_blank_number(
    client, db, admin_headers, test_system, tms_company
):
    created = _assign(
        client, admin_headers, test_system["id"], study_number="Legacy 7"
    ).json()
    study = _study(db, tms_company.id, number="S-2026-002", title="Tox 13")
    updated = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments/{created['id']}",
        headers=admin_headers,
        json={"study_reference_id": str(study.id)},
    )
    assert updated.status_code == 200, updated.text
    # The typed number is what the row said; a pick does not overwrite it.
    assert updated.json()["study_number"] == "Legacy 7"
    assert updated.json()["study"]["name"] == "S-2026-002 · Tox 13"


# ── Substances ───────────────────────────────────────────────────────────────


def test_picking_a_substance_fills_its_name_and_kind(
    client, db, user_headers, test_system, tms_company
):
    article = _substance(db, tms_company.id)
    response = _assign(
        client,
        user_headers,
        test_system["id"],
        study_number="Legacy 7",
        substance_id=str(article.id),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["substance"] == {"id": str(article.id), "name": "CS-0001 · Ketamine"}
    assert body["substance_name"] == "Ketamine"
    assert body["substance_type"] == "controlled"


def test_a_reagent_is_dosed_as_a_test_article(
    client, db, user_headers, test_system, tms_company
):
    article = _substance(
        db, tms_company.id, number="RG-0001", name="Saline", kind=SubstanceKind.reagent
    )
    body = _assign(
        client,
        user_headers,
        test_system["id"],
        study_number="Legacy 7",
        substance_id=str(article.id),
    ).json()
    assert body["substance_type"] == "test_article"


def test_another_tenants_substance_is_not_found(
    client, db, user_headers, test_system, other_company
):
    theirs = _substance(db, other_company.id)
    response = _assign(
        client,
        user_headers,
        test_system["id"],
        study_number="Legacy 7",
        substance_id=str(theirs.id),
    )
    assert response.status_code == 404, response.text


# ── The pickers ──────────────────────────────────────────────────────────────


def test_the_study_picker_lists_active_studies_of_this_tenant_only(
    client, db, viewer_headers, tms_company, other_company
):
    _study(db, tms_company.id, number="S-2026-001", title="Tox 12")
    _study(db, tms_company.id, number="S-2026-002", title="PK 4")
    _study(db, tms_company.id, number="S-2025-009", title="Old", is_active=False)
    _study(db, other_company.id, number="S-9999", title="Theirs")

    response = client.get(f"{BASE}/study-options", headers=viewer_headers)
    assert response.status_code == 200, response.text
    assert [o["label"] for o in response.json()] == [
        "S-2026-002 · PK 4",
        "S-2026-001 · Tox 12",
    ]

    searched = client.get(
        f"{BASE}/study-options", headers=viewer_headers, params={"q": "tox"}
    ).json()
    assert [o["study_number"] for o in searched] == ["S-2026-001"]


def test_the_substance_picker_lists_active_articles_by_number(
    client, db, viewer_headers, tms_company, other_company
):
    _substance(db, tms_company.id, number="CS-0002", name="Ketamine")
    _substance(db, tms_company.id, number="CS-0001", name="Buprenorphine")
    _substance(db, tms_company.id, number="CS-0000", name="Gone", is_active=False)
    _substance(db, other_company.id, number="CS-0003", name="Theirs")

    response = client.get(f"{BASE}/substance-options", headers=viewer_headers)
    assert response.status_code == 200, response.text
    assert [o["label"] for o in response.json()] == [
        "CS-0001 · Buprenorphine",
        "CS-0002 · Ketamine",
    ]
    assert response.json()[0]["kind"] == "controlled"


def test_a_typed_study_number_links_the_study_radar_study(
    client, user_headers, test_system, db, tms_company
):
    """The form has one study field, "Name of the Study Date" (Nii,
    2026-10-09). Typing or picking a Study Radar number links the record and
    fills the client; anything else stays plain text."""
    study = Study(company_id=tms_company.id, title="Tox 12", study_number="DEMO-S-001")
    db.add(study)
    db.commit()

    linked = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=user_headers,
        json={"study_number": "demo-s-001", "initiated_on": "2026-09-01"},
    )
    assert linked.status_code == 201, linked.text
    assert linked.json()["study"]["id"] == str(study.id)

    retyped = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments/{linked.json()['id']}",
        headers=user_headers,
        json={"study_number": "Routine health check"},
    )
    assert retyped.status_code == 200, retyped.text
    assert retyped.json()["study"] is None
    assert retyped.json()["study_number"] == "Routine health check"


def test_a_typed_title_links_a_study_not_numbered_yet(
    client, user_headers, test_system, db, tms_company
):
    """Study Radar numbers a study only once it is won, so a pilot is found by
    its title."""
    study = Study(company_id=tms_company.id, title="Marmoset PK pilot")
    db.add(study)
    db.commit()

    linked = client.post(
        f"{BASE}/test-systems/{test_system['id']}/study-assignments",
        headers=user_headers,
        json={"study_number": "Marmoset PK pilot", "initiated_on": "2026-10-09"},
    )
    assert linked.status_code == 201, linked.text
    assert linked.json()["study"]["id"] == str(study.id)
