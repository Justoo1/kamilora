"""Each record tab collects the fields Nii listed (2026-10-09): who performed
a temperature or TB test can be picked, a vaccination needs no type, Born
Stillborn is a toggle, and the physical exam takes the Odoo form's selects
and two vitals."""

from .conftest import BASE


def _post(client, headers, ts_id, path, body, expect=201):
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/{path}", headers=headers, json=body
    )
    assert response.status_code == expect, response.text
    return response.json()


def test_temperature_and_tb_record_who_performed_them(
    client, user_headers, admin_headers, test_system
):
    ts_id = test_system["id"]
    # Whoever records a TB test without naming anyone performed it.
    admin_id = _post(
        client, admin_headers, ts_id, "tb-tests", {"tested_on": "2026-08-01"}
    )["performed_by"]["id"]

    # Picked: the user records a reading the admin took.
    temp = _post(
        client,
        user_headers,
        ts_id,
        "temperatures",
        {"taken_on": "2026-09-01", "degrees_c": "38.4", "recorded_by_id": admin_id},
    )
    assert temp["recorded_by"]["id"] == admin_id

    tb = _post(
        client,
        user_headers,
        ts_id,
        "tb-tests",
        {"tested_on": "2026-09-01", "medication": "PPD", "performed_by_id": admin_id},
    )
    assert tb["performed_by"]["id"] == admin_id

    # Left out: whoever recorded it — here the user, not the admin.
    tb = _post(client, user_headers, ts_id, "tb-tests", {"tested_on": "2026-09-02"})
    assert tb["performed_by"] is not None
    assert tb["performed_by"]["id"] != admin_id


def test_a_vaccination_names_its_vaccine(client, user_headers, test_system):
    """It was a date and a duration (Nii, 2026-10-09); staff could not tell
    which vaccine an animal had been given (user feedback, 2026-11-18). One
    that names no vaccine is refused by the server, not only by the form."""
    refused = _post(
        client,
        user_headers,
        test_system["id"],
        "vaccinations",
        {"given_on": "2026-09-01", "interval_count": 12, "interval_unit": "months"},
        expect=422,
    )
    assert "Vaccine is required" in str(refused)

    row = _post(
        client,
        user_headers,
        test_system["id"],
        "vaccinations",
        {
            "vaccine_type": "rabies",
            "given_on": "2026-09-01",
            "interval_count": 12,
            "interval_unit": "months",
        },
    )
    assert row["vaccine"]["name"] == "Rabies"
    assert row["next_due_on"] == "2027-09-01"


def test_born_stillborn_is_a_toggle(client, user_headers, test_system):
    row = _post(
        client,
        user_headers,
        test_system["id"],
        "birth-records",
        {"born_on": "2026-04-02", "total_birth": 2, "born_stillborn": True},
    )
    assert row["born_stillborn"] is True
    _post(
        client,
        user_headers,
        test_system["id"],
        "birth-records",
        {"born_on": "2026-04-03", "born_stillborn": 2},
        expect=422,
    )


def test_a_physical_exam_takes_the_form_selects_and_vitals(
    client, user_headers, test_system
):
    exam = _post(
        client,
        user_headers,
        test_system["id"],
        "physical-exams",
        {
            "examined_on": "2026-09-01",
            "body_condition": "2.5",
            "mucous_membrane": "pale",
            "hydration": "normal",
            "heart_rate": "120.5",
            "respiratory_rate": "30",
            "integumentary": "normal",
            "reproductive_system": "abnormal",
        },
    )
    assert exam["body_condition"] == "2.5"
    assert exam["mucous_membrane"] == "pale"
    assert float(exam["heart_rate"]) == 120.5
    assert exam["reproductive_system"] == "abnormal"
    assert exam["face"] is None

    edited = client.patch(
        f"{BASE}/test-systems/{test_system['id']}/physical-exams/{exam['id']}",
        headers=user_headers,
        json={"face": "abnormal", "hydration": "tacky"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["face"] == "abnormal"
    assert edited.json()["hydration"] == "tacky"
    assert edited.json()["body_condition"] == "2.5"


def test_a_physical_exam_refuses_values_off_its_lists(
    client, user_headers, test_system
):
    for field, value in (
        ("body_condition", "6"),
        ("mucous_membrane", "blue"),
        ("hydration", "dry"),
        ("eyes", "fine"),
    ):
        _post(
            client,
            user_headers,
            test_system["id"],
            "physical-exams",
            {"examined_on": "2026-09-01", field: value},
            expect=422,
        )
