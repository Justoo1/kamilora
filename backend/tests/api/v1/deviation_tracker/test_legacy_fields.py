"""The Odoo addon's deviation fields Kamilora was missing (2026-11-26): Study
Director (SD), Responsible Party, Assigned To, Sponsor, Date Completed, and
Description as rich text, as legacy's `fields.Html` had it."""

import uuid

from api.v1.partners.models import Partner, PartnerType
from tests.api.v1.document_management.conftest import make_study

from .conftest import auth_only, user_id
from .test_signature_integrity import _walk_deviation_to_completed

DVT = "/deviation_tracker/deviations"


def _study(db, company, *, number, director_id=None):
    sponsor = Partner(
        company_id=company.id,
        name=f"Sponsor of {number}",
        partner_type=PartnerType.company,
        is_customer=True,
        is_vendor=False,
    )
    db.add(sponsor)
    db.flush()
    study = make_study(
        db,
        company,
        number=number,
        sponsor=sponsor,
        director_id=director_id,
        order_number=None,
    )
    db.commit()
    return study


def _create(client, headers, **fields):
    return client.post(
        DVT,
        headers=auth_only(headers),
        json={
            "record_type": "deviation",
            "description": "<p>Missed <b>dose</b></p>",
            "date_of_occurrence": "2026-01-01",
            **fields,
        },
    )


def test_the_study_brings_its_director_and_sponsor(
    client, db, seeded_company, seeded_config, dvt_admin_headers, dvt_reporter_headers
):
    director = user_id(dvt_admin_headers)
    study = _study(db, seeded_company, number="S-LEG-1", director_id=director)

    created = _create(client, dvt_reporter_headers, study_id=str(study.id))

    assert created.status_code == 200, created.text
    body = created.json()
    assert body["study_director_id"] == director
    assert body["sponsor_name"] == "Sponsor of S-LEG-1"
    # Assigned To defaults to whoever raised it, as legacy's did.
    assert body["assigned_to_id"] == user_id(dvt_reporter_headers)
    assert body["description"] == "<p>Missed <b>dose</b></p>"


def test_a_method_deviation_keeps_its_study_director_by_hand(
    client, db, seeded_company, seeded_config, dvt_admin_headers, dvt_reporter_headers
):
    study = _study(
        db, seeded_company, number="S-LEG-2", director_id=user_id(dvt_admin_headers)
    )

    created = _create(
        client,
        dvt_reporter_headers,
        study_id=str(study.id),
        classification="study",
        secondary_classification="method",
        external_study_director="Dr. Outside",
    )

    assert created.status_code == 200, created.text
    assert created.json()["study_director_id"] is None


def test_the_people_fields_save_and_a_new_study_refills_the_director(
    client,
    db,
    seeded_company,
    seeded_config,
    dvt_admin_headers,
    dvt_investigator_headers,
    dvt_reporter_headers,
):
    first = _study(db, seeded_company, number="S-LEG-3")
    second = _study(
        db, seeded_company, number="S-LEG-4", director_id=user_id(dvt_admin_headers)
    )
    created = _create(client, dvt_reporter_headers, study_id=str(first.id))
    assert created.status_code == 200, created.text
    url = f"{DVT}/{created.json()['id']}"
    investigator = user_id(dvt_investigator_headers)

    saved = client.patch(
        url,
        headers=auth_only(dvt_admin_headers),
        json={"responsible_party_id": investigator, "assigned_to_id": investigator},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["responsible_party_id"] == investigator
    assert saved.json()["assigned_to_id"] == investigator

    moved = client.patch(
        url, headers=auth_only(dvt_admin_headers), json={"study_id": str(second.id)}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["study_director_id"] == user_id(dvt_admin_headers)


def test_an_empty_description_editor_is_refused(
    client, seeded_config, dvt_reporter_headers
):
    refused = _create(client, dvt_reporter_headers, description="<p><br></p>")

    assert refused.status_code == 422, refused.text
    assert refused.json()["details"]["fields"]["description"] == (
        "Description is required."
    )


def test_a_user_of_another_company_cannot_be_named(
    client, db, seeded_config, dvt_reporter_headers
):
    import uuid

    from tests.helpers.users import create_verified_user

    stranger = create_verified_user(
        db, email=f"dvt_stranger_{uuid.uuid4().hex[:8]}@lab-test.org"
    )

    refused = _create(
        client, dvt_reporter_headers, responsible_party_id=str(stranger.id)
    )

    assert refused.status_code == 422, refused.text


def test_completing_stamps_the_date_completed(
    client,
    seeded_config,
    dvt_investigator_headers,
    dvt_qa_reviewer_headers,
):
    created = _create(
        client,
        dvt_investigator_headers,
        reported_by_id=user_id(dvt_investigator_headers),
        severity="none",
    )
    assert created.status_code == 200, created.text
    assert created.json()["date_completed"] is None

    _walk_deviation_to_completed(
        client,
        created.json()["id"],
        investigator_headers=dvt_investigator_headers,
        qa_reviewer_headers=dvt_qa_reviewer_headers,
    )

    done = client.get(
        f"{DVT}/{created.json()['id']}", headers=auth_only(dvt_qa_reviewer_headers)
    ).json()
    assert done["date_completed"] is not None


def test_a_protocol_deviation_carries_sop_fields_as_legacy_did(
    client, seeded_config, dvt_reporter_headers
):
    created = _create(
        client,
        dvt_reporter_headers,
        classification="study",
        secondary_classification="protocol",
        sop_number="AG:015:4",
        protocol_section="10",
    )
    assert created.status_code == 200, created.text

    refused = _create(
        client,
        dvt_reporter_headers,
        secondary_classification="sop",
        protocol_section="10",
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["details"]["fields"]["protocol_section"] == (
        "Protocol Section can only be filled in when Secondary Classification "
        "is Protocol."
    )


def test_the_capa_list_filters_by_deviation(
    client, seeded_config, dvt_reporter_headers, dvt_qa_reviewer_headers
):
    created = _create(client, dvt_reporter_headers, severity="major")
    assert created.status_code == 200, created.text
    deviation_id = created.json()["id"]
    spawned = client.post(
        f"{DVT}/{deviation_id}/convert-to-capa",
        headers=auth_only(dvt_qa_reviewer_headers),
    )
    assert spawned.status_code == 200, spawned.text

    listed = client.get(
        f"/deviation_tracker/capas?deviation_id={deviation_id}",
        headers=auth_only(dvt_qa_reviewer_headers),
    )

    assert listed.status_code == 200, listed.text
    assert [c["id"] for c in listed.json()["items"]] == [spawned.json()["id"]]


def test_a_capa_takes_the_descriptions_text_not_its_markup(
    client, seeded_config, dvt_reporter_headers, dvt_qa_reviewer_headers
):
    created = _create(
        client,
        dvt_reporter_headers,
        severity="critical",
        description="<p>Missed <b>dose</b></p><p>Animal 1004</p>",
    )
    assert created.status_code == 200, created.text
    assert created.json()["capa_required"] is True

    spawned = client.post(
        f"{DVT}/{created.json()['id']}/convert-to-capa",
        headers=auth_only(dvt_qa_reviewer_headers),
    )

    assert spawned.status_code == 200, spawned.text
    problem = spawned.json()["problem_description"]
    assert "<" not in problem
    assert "Missed dose" in problem and "Animal 1004" in problem
    assert spawned.json()["priority"] == "urgent"


# ── A study not in Study Radar yet, named by its number ───────────────────


def test_a_deviation_names_a_study_not_in_study_radar_yet_and_links_to_it_later(
    client, db, seeded_company, seeded_config, dvt_admin_headers, dvt_reporter_headers
):
    from api.v1.chatter.models import Message
    from api.v1.deviation_tracker.services import study_links

    number = f"S-PEND-{uuid.uuid4().hex[:6]}"
    created = _create(
        client,
        dvt_reporter_headers,
        classification="study",
        secondary_classification="protocol",
        study_number=f"  {number} ",
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert (body["study_id"], body["study_number"], body["study_label"]) == (
        None,
        number,
        number,
    )
    found = client.get(
        f"{DVT}?q={number}", headers=auth_only(dvt_reporter_headers)
    ).json()["items"]
    assert [d["id"] for d in found] == [body["id"]]

    director = user_id(dvt_admin_headers)
    study = _study(db, seeded_company, number=number, director_id=director)
    linked = study_links.link_pending_studies(db, company_id=seeded_company.id)
    db.commit()

    assert body["deviation_number"] in [x.deviation_number for x in linked]
    after = client.get(
        f"{DVT}/{body['id']}", headers=auth_only(dvt_reporter_headers)
    ).json()
    assert (after["study_id"], after["study_director_id"]) == (str(study.id), director)
    note = (
        db.query(Message)
        .filter(Message.res_id == uuid.UUID(body["id"]), Message.body.like("Study %"))
        .one()
    )
    assert note.is_system and f"Study {number} linked" in note.body


def test_choosing_or_removing_a_study_sets_its_number(
    client, db, seeded_company, seeded_config, dvt_admin_headers, dvt_reporter_headers
):
    study = _study(db, seeded_company, number=f"S-SET-{uuid.uuid4().hex[:6]}")
    created = _create(client, dvt_reporter_headers, study_number="TYPED-1")
    url = f"{DVT}/{created.json()['id']}"
    admin = auth_only(dvt_admin_headers)

    chosen = client.patch(url, headers=admin, json={"study_id": str(study.id)})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["study_number"] == study.study_number
    # A linked study's number is not typed over.
    kept = client.patch(url, headers=admin, json={"study_number": "OTHER"})
    assert kept.json()["study_number"] == study.study_number

    removed = client.patch(url, headers=admin, json={"study_id": None})
    assert (removed.json()["study_id"], removed.json()["study_number"]) == (None, None)


def test_the_migration_moves_every_wording_of_the_imported_study_line():
    import importlib.util
    from pathlib import Path

    path = next(
        Path(__file__)
        .resolve()
        .parents[4]
        .glob("app/alembic/versions/f3a5c7e9b1d4_*.py")
    )
    spec = importlib.util.spec_from_file_location("dvt_study_number_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    for system in ("Odoo", "the legacy system", "V1.0"):
        text = (
            "Typed by hand.\n\n"
            f"Study (as recorded in {system}, not in Study Radar yet): 2122-6064\n\n"
            "Date of occurrence (as written in Odoo): 3/4 - 3/6"
        )
        match = migration.STUDY_LINE.search(text)
        assert match.group("number") == "2122-6064"
        assert migration._without_line(text) == (
            "Typed by hand.\n\nDate of occurrence (as written in Odoo): 3/4 - 3/6"
        )
    assert (
        migration._without_line(
            "Study (as recorded in Odoo, not in Study Radar yet): X-1"
        )
        is None
    )


def test_the_link_command_is_a_dry_run_unless_applied(
    db, seeded_company, seeded_config, client, dvt_reporter_headers, capsys
):
    import importlib.util
    from pathlib import Path

    number = f"S-CMD-{uuid.uuid4().hex[:6]}"
    created = _create(client, dvt_reporter_headers, study_number=number)
    _study(db, seeded_company, number=number)
    path = (
        Path(__file__).resolve().parents[4]
        / "scripts"
        / "deviation_tracker"
        / "link_studies.py"
    )
    spec = importlib.util.spec_from_file_location("dvt_link_studies", path)
    command = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(command)

    assert command.main([]) == 0
    assert "DRY RUN: would link" in capsys.readouterr().out
    still = client.get(
        f"{DVT}/{created.json()['id']}", headers=auth_only(dvt_reporter_headers)
    )
    assert still.json()["study_id"] is None
