"""PPS programmes and study documents over HTTP (spec 4.4, 4.5).

The frequency truth table itself is covered without a database in
``domain/test_pps.py``. What is tested here is the wiring, and the two things
the legacy module could not do at all: say who confirmed a programme, and say
what a document used to contain.
"""

import io
from datetime import date

import pytest

PASSWORD = "TestPassword123!"


def _study(client, headers, *, title="PPS study"):
    response = client.post(
        "/study_radar/studies", headers=headers, json={"title": title}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _species_id(client, headers):
    rows = client.get(
        "/study_radar/reference-values?domain=species", headers=headers
    ).json()
    return rows[0]["id"]


def _time_slot_id(client, headers):
    rows = client.get(
        "/study_radar/reference-values?domain=pps_time_slot", headers=headers
    ).json()
    if rows:
        return rows[0]["id"]
    created = client.post(
        "/study_radar/reference-values",
        headers=headers,
        json={"domain": "pps_time_slot", "code": "am", "label": "Morning"},
    )
    assert created.status_code == 201, created.text
    return created.json()["id"]


def _animal_group(client, headers, study_id, species_id, *, males=20, females=20):
    response = client.post(
        f"/study_radar/studies/{study_id}/animal-groups",
        headers=headers,
        json={
            "name": "Group 1",
            "species_id": species_id,
            "male_count": males,
            "female_count": females,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _program(client, headers, species_id, *, minutes="2.50", code=None):
    import uuid

    response = client.post(
        "/study_radar/pps-programs",
        headers=headers,
        json={
            "code": code or f"prog_{uuid.uuid4().hex[:8]}",
            "name": "Clinical observations",
            "species_times": [
                {"species_id": species_id, "minutes_per_animal": minutes}
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _line(client, headers, study_id, program_id, slot_id, group_id, **overrides):
    payload = {
        "program_id": program_id,
        "frequency_mode": "daily",
        "frequencies": [2],
        "time_slot_ids": [slot_id],
        "animal_group_ids": [group_id],
        **overrides,
    }
    return client.post(
        f"/study_radar/studies/{study_id}/pps", headers=headers, json=payload
    )


@pytest.fixture
def pps_setup(client, seeded_config, sr_admin_headers):
    """A study with a group, a programme and a time slot — enough for a line."""
    species_id = _species_id(client, sr_admin_headers)
    slot_id = _time_slot_id(client, sr_admin_headers)
    study = _study(client, sr_admin_headers)
    group = _animal_group(client, sr_admin_headers, study["id"], species_id)
    program = _program(client, sr_admin_headers, species_id)
    return {
        "study": study,
        "group": group,
        "program": program,
        "slot_id": slot_id,
        "species_id": species_id,
    }


# ── Programmes ────────────────────────────────────────────────────────────────


def test_a_programme_carries_its_per_species_time(
    client, seeded_config, sr_admin_headers
):
    """The field the legacy model had and never read."""
    species_id = _species_id(client, sr_admin_headers)
    program = _program(client, sr_admin_headers, species_id, minutes="3.25")
    assert len(program["species_times"]) == 1
    assert program["species_times"][0]["minutes_per_animal"] == "3.25"


def test_a_programme_in_use_cannot_be_deleted(
    client, seeded_config, sr_admin_headers, pps_setup
):
    """A line has to keep saying which programme it runs; a study's in-life
    schedule is not something to lose to a tidy-up."""
    created = _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    )
    assert created.status_code == 201, created.text

    response = client.delete(
        f"/study_radar/pps-programs/{pps_setup['program']['id']}",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "pps_program.in_use"


# ── Lines ─────────────────────────────────────────────────────────────────────


def test_a_line_returns_its_frequencies_flattened(
    client, seeded_config, sr_admin_headers, pps_setup
):
    created = _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
        frequency_mode="weekly",
        frequencies=[3, 1, 5],
    )
    assert created.status_code == 201, created.text
    # Sorted and de-duplicated by the domain layer: the same schedule has one
    # representation.
    assert created.json()["frequencies"] == [1, 3, 5]
    assert created.json()["time_slot_ids"] == [pps_setup["slot_id"]]


def test_an_invalid_weekday_is_refused_at_the_api(
    client, seeded_config, sr_admin_headers, pps_setup
):
    """The legacy rule was "Day(s) of the Week (1-7 Only)" in a tooltip."""
    response = _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
        frequency_mode="weekly",
        frequencies=[9],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "pps.weekday_out_of_range"


def test_a_daily_line_with_two_numbers_is_refused(
    client, seeded_config, sr_admin_headers, pps_setup
):
    response = _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
        frequencies=[2, 3],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "pps.daily_takes_one_value"


def test_a_line_needs_a_time_slot_and_a_group(
    client, seeded_config, sr_admin_headers, pps_setup
):
    """A frequency with no time of day cannot be rostered, and work with no
    animals has nothing to be performed on."""
    for field in ("time_slot_ids", "animal_group_ids"):
        response = _line(
            client,
            sr_admin_headers,
            pps_setup["study"]["id"],
            pps_setup["program"]["id"],
            pps_setup["slot_id"],
            pps_setup["group"]["id"],
            **{field: []},
        )
        assert response.status_code == 422, response.text


def test_a_line_cannot_schedule_another_studys_animals(
    client, seeded_config, sr_admin_headers, pps_setup
):
    """A foreign key alone would not catch this — the group exists, it just
    belongs to somebody else's study."""
    other = _study(client, sr_admin_headers, title="Other study")
    stray = _animal_group(
        client, sr_admin_headers, other["id"], pps_setup["species_id"]
    )

    response = _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
        animal_group_ids=[stray["id"]],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "pps.animal_group_not_on_study"


def test_one_programme_appears_once_per_study(
    client, seeded_config, sr_admin_headers, pps_setup
):
    args = (
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    )
    assert _line(client, sr_admin_headers, *args).status_code == 201
    assert _line(client, sr_admin_headers, *args).status_code == 409


# ── Resourcing ────────────────────────────────────────────────────────────────


def test_the_workload_is_minutes_times_animals_times_frequency(
    client, seeded_config, sr_admin_headers, pps_setup
):
    """40 animals x 2.5 minutes x 2 times a day x 7 days x 1 slot = 1400."""
    _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
        frequencies=[2],
    )

    workload = client.get(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/workload",
        headers=sr_admin_headers,
    )
    assert workload.status_code == 200, workload.text
    assert workload.json()["minutes_per_week"] == "1400.00"
    assert workload.json()["lines"][0]["animal_count"] == 40
    assert workload.json()["lines"][0]["occurrences_per_week"] == 14


def test_study_day_lines_are_counted_not_folded_in(
    client, seeded_config, sr_admin_headers, pps_setup
):
    """They do not repeat weekly, so inventing a rate for them would put a
    made-up number into a staffing decision."""
    _line(
        client,
        sr_admin_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
        frequency_mode="study_days",
        frequencies=[1, 14, 28],
    )

    workload = client.get(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/workload",
        headers=sr_admin_headers,
    ).json()
    assert workload["minutes_per_week"] == "0.00"
    assert workload["study_day_lines"] == 1


def test_a_study_with_no_programme_has_no_workload(
    client, seeded_config, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    workload = client.get(
        f"/study_radar/studies/{study['id']}/pps/workload", headers=sr_admin_headers
    ).json()
    assert workload["minutes_per_week"] == "0.00"
    assert workload["lines"] == []


# ── Confirmation (21 CFR Part 11) ─────────────────────────────────────────────


def test_confirming_records_who_and_when_and_signs(
    client, seeded_config, sr_admin_identity, pps_setup
):
    """The legacy equivalent was `write({'is_pps_sc_confirmed': True})` — a
    boolean recording that somebody agreed, without recording who or when."""
    headers = sr_admin_identity["headers"]
    _line(
        client,
        headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    )

    response = client.post(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/confirm/sc",
        headers=headers,
        json={"password": sr_admin_identity["creds"]["password"]},
    )
    assert response.status_code == 200, response.text
    schedule = response.json()["schedule"]
    assert schedule["is_pps_sc_confirmed"] is True

    signatures = client.get(
        f"/study_radar/studies/{pps_setup['study']['id']}/signatures", headers=headers
    ).json()
    assert any(s["meaning"] == "pps_sc_confirmation" for s in signatures)


def test_confirming_with_the_wrong_password_is_refused(
    client, seeded_config, sr_admin_identity, pps_setup
):
    """Re-authentication is what makes this a signature rather than a
    checkbox."""
    headers = sr_admin_identity["headers"]
    _line(
        client,
        headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    )

    response = client.post(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/confirm/sc",
        headers=headers,
        json={"password": "not-the-password"},
    )
    assert response.status_code in (401, 403), response.text

    after = client.get(
        f"/study_radar/studies/{pps_setup['study']['id']}", headers=headers
    ).json()
    assert after["schedule"]["is_pps_sc_confirmed"] is False


def test_an_empty_programme_cannot_be_confirmed(
    client, seeded_config, sr_admin_identity
):
    """Confirming nothing is attesting to nothing."""
    headers = sr_admin_identity["headers"]
    study = _study(client, headers)

    response = client.post(
        f"/study_radar/studies/{study['id']}/pps/confirm/sd",
        headers=headers,
        json={"password": sr_admin_identity["creds"]["password"]},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "pps.nothing_to_confirm"


def test_a_confirmed_programme_cannot_be_edited_underneath(
    client, seeded_config, sr_admin_identity, pps_setup
):
    """Editing under a signature would leave somebody attesting to work they
    never saw."""
    headers = sr_admin_identity["headers"]
    line = _line(
        client,
        headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    ).json()
    client.post(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/confirm/sc",
        headers=headers,
        json={"password": sr_admin_identity["creds"]["password"]},
    )

    response = client.patch(
        f"/study_radar/pps/{line['id']}", headers=headers, json={"frequencies": [4]}
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "pps.already_confirmed"


def test_withdrawing_a_confirmation_reopens_the_programme(
    client, seeded_config, sr_admin_identity, pps_setup
):
    """Explicit and reasoned, rather than something an edit does silently."""
    headers = sr_admin_identity["headers"]
    line = _line(
        client,
        headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    ).json()
    client.post(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/confirm/sc",
        headers=headers,
        json={"password": sr_admin_identity["creds"]["password"]},
    )

    withdrawn = client.post(
        f"/study_radar/studies/{pps_setup['study']['id']}/pps/confirm/sc/withdraw",
        headers=headers,
        json={"reason": "The dosing frequency changed after review."},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["schedule"]["is_pps_sc_confirmed"] is False

    assert (
        client.patch(
            f"/study_radar/pps/{line['id']}", headers=headers, json={"frequencies": [4]}
        ).status_code
        == 200
    )

    # The signature itself stays on file.
    signatures = client.get(
        f"/study_radar/studies/{pps_setup['study']['id']}/signatures", headers=headers
    ).json()
    assert any(s["meaning"] == "pps_sc_confirmation" for s in signatures)


def test_the_same_confirmation_cannot_be_recorded_twice(
    client, seeded_config, sr_admin_identity, pps_setup
):
    headers = sr_admin_identity["headers"]
    _line(
        client,
        headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    )
    url = f"/study_radar/studies/{pps_setup['study']['id']}/pps/confirm/sd"
    body = {"password": sr_admin_identity["creds"]["password"]}

    assert client.post(url, headers=headers, json=body).status_code == 200
    second = client.post(url, headers=headers, json=body)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "pps.already_confirmed_by_role"


# ── Attachments ───────────────────────────────────────────────────────────────


def _upload(
    client,
    headers,
    study_id,
    *,
    content=b"protocol v1",
    type_code="protocol",
    filename="protocol.pdf",
):
    return client.post(
        f"/study_radar/studies/{study_id}/attachments",
        headers=headers,
        data={"document_type_code": type_code},
        files={"file": (filename, io.BytesIO(content), "application/pdf")},
    )


def test_an_upload_stores_a_first_version(client, seeded_config, sr_admin_headers):
    study = _study(client, sr_admin_headers)
    response = _upload(client, sr_admin_headers, study["id"])
    assert response.status_code == 201, response.text
    assert response.json()["version_no"] == 1
    assert response.json()["is_current"] is True
    assert response.json()["supersedes_id"] is None
    assert response.json()["size_bytes"] > 0


def test_a_second_upload_supersedes_rather_than_overwrites(
    client, seeded_config, sr_admin_headers
):
    """The named versioning test. "What did the protocol say in March" has to
    have an answer, and an overwrite destroys it."""
    study = _study(client, sr_admin_headers)
    first = _upload(
        client, sr_admin_headers, study["id"], content=b"protocol v1"
    ).json()
    second = _upload(
        client, sr_admin_headers, study["id"], content=b"protocol v2"
    ).json()

    assert second["version_no"] == 2
    assert second["supersedes_id"] == first["id"]
    assert second["is_current"] is True

    # The superseded version keeps its row and its bytes.
    old = client.get(
        f"/study_radar/attachments/{first['id']}/download", headers=sr_admin_headers
    )
    assert old.status_code == 200
    assert old.content == b"protocol v1"

    current = client.get(
        f"/study_radar/attachments/{second['id']}/download", headers=sr_admin_headers
    )
    assert current.content == b"protocol v2"


def test_only_the_newest_version_is_listed_by_default(
    client, seeded_config, sr_admin_headers
):
    """Superseded versions are kept for the record, not for the file list —
    showing five protocols by default is how somebody opens the wrong one."""
    study = _study(client, sr_admin_headers)
    _upload(client, sr_admin_headers, study["id"], content=b"v1")
    second = _upload(client, sr_admin_headers, study["id"], content=b"v2").json()

    listed = client.get(
        f"/study_radar/studies/{study['id']}/attachments", headers=sr_admin_headers
    ).json()
    assert [a["id"] for a in listed] == [second["id"]]

    everything = client.get(
        f"/study_radar/studies/{study['id']}/attachments?include_superseded=true",
        headers=sr_admin_headers,
    ).json()
    assert len(everything) == 2


def test_the_history_reads_from_any_version(client, seeded_config, sr_admin_headers):
    study = _study(client, sr_admin_headers)
    first = _upload(client, sr_admin_headers, study["id"], content=b"v1").json()
    _upload(client, sr_admin_headers, study["id"], content=b"v2")

    history = client.get(
        f"/study_radar/attachments/{first['id']}/history", headers=sr_admin_headers
    ).json()
    assert [a["version_no"] for a in history] == [2, 1]


def test_only_one_version_of_a_type_is_current(
    client, db, seeded_company, seeded_config, sr_admin_headers
):
    """ "Which one is the current protocol" must have exactly one answer. The
    service keeps it that way; the partial unique index is what holds when an
    import goes around the service."""
    from sqlalchemy.exc import IntegrityError

    from api.v1.study_radar.models import StudyAttachment

    study = _study(client, sr_admin_headers)
    _upload(client, sr_admin_headers, study["id"])

    import uuid as uuid_module

    db.add(
        StudyAttachment(
            company_id=seeded_company.id,
            study_id=uuid_module.UUID(study["id"]),
            name="Sneaky second current protocol",
            document_type_code="protocol",
            version_no=99,
            is_current=True,
            backend="local",
            storage_key="nowhere/at/all",
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_two_document_types_each_have_their_own_current(
    client, seeded_config, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    protocol = _upload(
        client, sr_admin_headers, study["id"], type_code="protocol"
    ).json()
    report = _upload(client, sr_admin_headers, study["id"], type_code="report").json()

    listed = client.get(
        f"/study_radar/studies/{study['id']}/attachments", headers=sr_admin_headers
    ).json()
    assert {a["id"] for a in listed} == {protocol["id"], report["id"]}


def test_a_superseded_version_cannot_be_deleted(
    client, seeded_config, sr_admin_headers
):
    """Deleting a middle link would break the history that explains the
    replacement — the one thing versioning exists to prevent."""
    study = _study(client, sr_admin_headers)
    first = _upload(client, sr_admin_headers, study["id"], content=b"v1").json()
    _upload(client, sr_admin_headers, study["id"], content=b"v2")

    response = client.delete(
        f"/study_radar/attachments/{first['id']}?reason=tidying",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "attachment.superseded_by_another"


def test_deleting_the_current_version_promotes_its_predecessor(
    client, seeded_config, sr_admin_headers
):
    """A document type with a history but no current version is a state nobody
    can act on."""
    study = _study(client, sr_admin_headers)
    first = _upload(client, sr_admin_headers, study["id"], content=b"v1").json()
    second = _upload(client, sr_admin_headers, study["id"], content=b"v2").json()

    deleted = client.delete(
        f"/study_radar/attachments/{second['id']}?reason=Uploaded+in+error",
        headers=sr_admin_headers,
    )
    assert deleted.status_code == 204, deleted.text

    listed = client.get(
        f"/study_radar/studies/{study['id']}/attachments", headers=sr_admin_headers
    ).json()
    assert [a["id"] for a in listed] == [first["id"]]
    assert listed[0]["is_current"] is True


def test_a_reviewed_document_cannot_be_deleted(client, seeded_config, sr_admin_headers):
    study = _study(client, sr_admin_headers)
    attachment = _upload(
        client, sr_admin_headers, study["id"], type_code="costing"
    ).json()
    client.post(
        f"/study_radar/attachments/{attachment['id']}/review",
        headers=sr_admin_headers,
        json={"outcome_of_review": "Accepted", "costing_value": "12000.00"},
    )

    response = client.delete(
        f"/study_radar/attachments/{attachment['id']}?reason=oops",
        headers=sr_admin_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "attachment.reviewed"


def test_a_review_records_its_reviewer_and_date(
    client, seeded_config, sr_admin_headers
):
    """The database CHECK insists on it — a review with no reviewer is a claim
    nobody made."""
    study = _study(client, sr_admin_headers)
    attachment = _upload(
        client, sr_admin_headers, study["id"], type_code="costing"
    ).json()
    assert attachment["is_reviewed"] is False

    reviewed = client.post(
        f"/study_radar/attachments/{attachment['id']}/review",
        headers=sr_admin_headers,
        json={
            "outcome_of_review": "Priced and accepted",
            "costing_value": "12000.00",
            "date_reviewed": date(2026, 6, 15).isoformat(),
        },
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["is_reviewed"] is True
    assert reviewed.json()["reviewed_by_id"]
    assert reviewed.json()["date_reviewed"] == "2026-06-15"
    assert reviewed.json()["costing_value"] == "12000.00"


def test_the_bytes_cannot_be_patched(client, seeded_config, sr_admin_headers):
    """Replacing a document means uploading a new version."""
    study = _study(client, sr_admin_headers)
    attachment = _upload(client, sr_admin_headers, study["id"]).json()

    for payload in ({"storage_key": "elsewhere"}, {"version_no": 9}):
        response = client.patch(
            f"/study_radar/attachments/{attachment['id']}",
            headers=sr_admin_headers,
            json=payload,
        )
        assert response.status_code == 422, response.text

    renamed = client.patch(
        f"/study_radar/attachments/{attachment['id']}",
        headers=sr_admin_headers,
        json={"name": "Protocol (final)"},
    )
    assert renamed.status_code == 200, renamed.text


# ── Permissions ───────────────────────────────────────────────────────────────


def test_uploading_needs_manage_attachments(
    client, seeded_config, sr_technician_headers, sr_admin_headers
):
    study = _study(client, sr_admin_headers)
    response = _upload(client, sr_technician_headers, study["id"])
    assert response.status_code == 403


def test_reviewing_a_costing_needs_manage_costing(
    client, seeded_config, sr_document_headers, sr_admin_headers
):
    """The person who files documents is rarely the person who prices them."""
    study = _study(client, sr_admin_headers)
    attachment = _upload(client, sr_document_headers, study["id"], type_code="costing")
    assert attachment.status_code == 201, attachment.text

    response = client.post(
        f"/study_radar/attachments/{attachment.json()['id']}/review",
        headers=sr_document_headers,
        json={"costing_value": "1.00"},
    )
    assert response.status_code == 403


def test_shaping_a_programme_needs_manage_operations(
    client, seeded_config, sr_technician_headers, pps_setup
):
    response = _line(
        client,
        sr_technician_headers,
        pps_setup["study"]["id"],
        pps_setup["program"]["id"],
        pps_setup["slot_id"],
        pps_setup["group"]["id"],
    )
    assert response.status_code == 403
