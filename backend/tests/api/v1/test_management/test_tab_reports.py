"""The seven per-tab reports (the users' UPDATES list, 2026-09-14): a record tab as a
sheet, across the colony, for a species and a date range.

Each is asserted on its rows. The shared builder is exercised through every
tab once, so a column rename in a model fails here and not on the sheet.
"""

from .conftest import BASE, make_species

REPORTS = f"{BASE}/reports"


def _create(client, headers, species, **extra):
    payload = {"species_id": str(species.id)}
    payload.update(extra)
    response = client.post(f"{BASE}/test-systems", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def _post(client, headers, ts_id, path, body):
    response = client.post(
        f"{BASE}/test-systems/{ts_id}/{path}", headers=headers, json=body
    )
    assert response.status_code == 201, response.text
    return response.json()


def _report(client, headers, key, **params):
    response = client.get(f"{REPORTS}/{key}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _rows(client, headers, key, sheet=None, **params):
    data = _report(client, headers, key, **params)
    sheets = data["sheets"]
    chosen = (
        sheets[0] if sheet is None else next(s for s in sheets if s["name"] == sheet)
    )
    return chosen["headers"], chosen["rows"]


def test_blood_collection(client, user_headers, species):
    animal = _create(client, user_headers, species, name="D-1")
    _post(
        client,
        user_headers,
        animal["id"],
        "blood-work",
        {
            "drawn_on": "2026-03-03",
            "quantity_ml": 2.5,
            "vein_used": "Cephalic",
            "purpose": "CBC",
            "comment": "Fasted",
        },
    )
    headers, rows = _rows(client, user_headers, "blood-collection")
    assert headers == [
        "Date",
        "ID Number",
        "Species",
        "Quantity (ml)",
        "Vein Used",
        "Purpose",
        "Comment",
        "Drawn By",
    ]
    assert rows[0][:7] == [
        "2026-03-03",
        "D-1",
        "Beagle Dog",
        2.5,
        "Cephalic",
        "CBC",
        "Fasted",
    ]
    # Drawn by whoever recorded it.
    assert rows[0][7]


def test_worming_shows_the_duration_as_count_and_unit(client, user_headers, species):
    animal = _create(client, user_headers, species, name="D-1")
    _post(
        client,
        user_headers,
        animal["id"],
        "wormings",
        {
            "wormed_on": "2026-03-03",
            "duration_count": 3,
            "duration_unit": "months",
            "medication": "Fenbendazole",
        },
    )
    _post(client, user_headers, animal["id"], "wormings", {"wormed_on": "2026-04-03"})
    headers, rows = _rows(client, user_headers, "worming")
    assert headers[3:] == ["Medication", "Duration", "Comment", "Performed By"]
    assert rows[0][3:5] == ["Fenbendazole", "3 months"]
    assert rows[1][3:5] == [None, None]


def test_tb_testing_puts_each_hours_readings_in_its_column(
    client, user_headers, species
):
    animal = _create(client, user_headers, species, name="D-1")
    _post(
        client,
        user_headers,
        animal["id"],
        "tb-tests",
        {
            "tested_on": "2026-03-03",
            "medication": "Tuberculin PPD",
            "lot_number": "L-77",
            "expiration_date": "2027-01-31",
            "dose": "0.1 ml",
            "location": "Left eyelid",
            "readings": [
                {"hours": 24, "observation": "No reaction", "grading": "0"},
                {"hours": 24, "observation": "Slight redness", "grading": "1"},
                {"hours": 72, "observation": "Clear"},
            ],
        },
    )
    headers, rows = _rows(client, user_headers, "tb-testing")
    assert headers[3:11] == [
        "TB Medication",
        "Lot Number",
        "Expiration",
        "Dose",
        "Location",
        "24 Hours",
        "48 Hours",
        "72 Hours",
    ]
    assert rows[0][3:11] == [
        "Tuberculin PPD",
        "L-77",
        "2027-01-31",
        "0.1 ml",
        "Left eyelid",
        "No reaction · 0; Slight redness · 1",
        None,
        "Clear",
    ]


def test_fecal(client, user_headers, species):
    animal = _create(client, user_headers, species, name="D-1")
    _post(
        client,
        user_headers,
        animal["id"],
        "fecal-tests",
        {"tested_on": "2026-03-03", "result": "negative", "comments": "Routine"},
    )
    headers, rows = _rows(client, user_headers, "fecal")
    assert headers[3:] == ["Result", "Comments"]
    assert rows[0][3:] == ["Negative", "Routine"]


def test_procedures_name_the_type_from_the_catalogue_or_as_typed(
    client, user_headers, species
):
    animal = _create(client, user_headers, species, name="D-1")
    kind = client.post(
        f"{BASE}/procedure-types",
        headers=user_headers,
        json={"name": "Microchip check"},
    ).json()
    _post(
        client,
        user_headers,
        animal["id"],
        "procedures",
        {
            "performed_on": "2026-03-03",
            "procedure_type_id": kind["id"],
            "reason": "Chip not reading",
        },
    )
    _post(
        client,
        user_headers,
        animal["id"],
        "procedures",
        {"performed_on": "2026-03-04", "procedure_type": "Nail trim"},
    )
    headers, rows = _rows(client, user_headers, "procedures")
    assert headers[3:] == ["Procedure Type", "Reason", "Performed By"]
    assert [r[3] for r in rows] == ["Microchip check", "Nail trim"]
    assert rows[0][4] == "Chip not reading"


def test_veterinary_treatment(client, user_headers, species):
    animal = _create(client, user_headers, species, name="D-1")
    _post(
        client,
        user_headers,
        animal["id"],
        "veterinary-treatments",
        {
            "treated_on": "2026-06-10",
            "prescribed": "Meloxicam 0.1 mg/kg",
            "frequency": "Once daily, 3 days",
            "reason": "Lameness, right hind",
            "comment": "Resolved",
        },
    )
    headers, rows = _rows(client, user_headers, "veterinary-treatment")
    assert headers[3:] == ["Prescribed", "Frequency", "Reason", "Comment", "Treated By"]
    assert rows[0][3:7] == [
        "Meloxicam 0.1 mg/kg",
        "Once daily, 3 days",
        "Lameness, right hind",
        "Resolved",
    ]


def test_physical_lists_every_field_of_the_exam_form(client, user_headers, species):
    animal = _create(client, user_headers, species, name="D-1")
    _post(
        client,
        user_headers,
        animal["id"],
        "physical-exams",
        {
            "examined_on": "2026-09-01",
            "comment": "Bright and alert",
            "body_condition": "3.5",
            "mucous_membrane": "pink",
            "hydration": "tacky",
            "heart_rate": "112",
            "respiratory_rate": "24",
            "eyes": "abnormal",
            "ears": "normal",
        },
    )
    headers, rows = _rows(client, user_headers, "physical", sheet="Exams")
    assert headers == [
        "Date",
        "ID Number",
        "Species",
        "Examined and Recorded By",
        "Assisted By",
        "Reviewed By",
        "Reviewed Date",
        "Body Condition",
        "Mucous Membrane",
        "Hydration",
        "Heart Rate",
        "Respiratory Rate",
        "Integumentary",
        "Face",
        "Ears",
        "Eyes",
        "Respiratory System",
        "Cardiovascular System",
        "Lymph Nodes",
        "Abdominal Palpation",
        "Musculoskeletal",
        "Reproductive System",
        "Comment",
    ]
    row = dict(zip(headers, rows[0], strict=True))
    assert [row["Date"], row["ID Number"], row["Species"]] == [
        "2026-09-01",
        "D-1",
        "Beagle Dog",
    ]
    assert row["Examined and Recorded By"]  # whoever recorded it, by default
    assert row["Body Condition"] == "3.5"
    assert row["Mucous Membrane"] == "Pink"
    assert row["Hydration"] == "Tacky"
    assert float(row["Heart Rate"]) == 112
    assert float(row["Respiratory Rate"]) == 24
    assert row["Eyes"] == "Abnormal"
    assert row["Ears"] == "Normal"
    assert row["Face"] is None
    assert row["Comment"] == "Bright and alert"


def test_a_tab_report_is_narrowed_by_species_and_dates(
    client, user_headers, species, db, tms_company
):
    rabbit = make_species(db, tms_company.id, name="Rabbit")
    dog = _create(client, user_headers, species, name="D-1")
    bunny = _create(client, user_headers, rabbit, name="R-1")
    for ts, day in ((dog, "2026-03-03"), (bunny, "2026-03-03"), (bunny, "2026-05-03")):
        _post(client, user_headers, ts["id"], "fecal-tests", {"tested_on": day})

    _, rows = _rows(client, user_headers, "fecal", species_id=str(rabbit.id))
    assert [r[1] for r in rows] == ["R-1", "R-1"]

    _, rows = _rows(
        client,
        user_headers,
        "fecal",
        species_id=str(rabbit.id),
        date_from="2026-04-01",
        date_to="2026-05-31",
    )
    assert [(r[0], r[1]) for r in rows] == [("2026-05-03", "R-1")]

    data = _report(client, user_headers, "fecal", date_from="2026-04-01")
    assert data["sheets"][0]["preamble"] == ["Species: all", "Dates: from 2026-04-01"]
