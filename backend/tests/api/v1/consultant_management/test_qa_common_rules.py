"""Regression tests for the QA "common bugs" round (CONS / CREG)."""

import uuid

CONTRACT_DATE_MESSAGE = "Contract end date must be on or after Contract start date."


def _create(client, headers, name="QA Consultant", **extra):
    return client.post(
        "/consultant_management/", json={"name": name, **extra}, headers=headers
    )


def _field_errors(response) -> dict:
    return (response.json().get("details") or {}).get("fields") or {}


class TestContractDateOrder:
    """CONS-BUG-001 (CB-01): end 25/08/2026 before start 26/08/2026 saved."""

    def test_create_end_before_start_is_field_error(
        self, client, consultant_admin_headers
    ):
        response = _create(
            client,
            consultant_admin_headers,
            start_date="2026-08-26",
            end_date="2026-08-25",
        )
        assert response.status_code == 422, response.text
        assert _field_errors(response)["end_date"] == CONTRACT_DATE_MESSAGE

    def test_create_same_day_allowed(self, client, consultant_admin_headers):
        response = _create(
            client,
            consultant_admin_headers,
            start_date="2026-08-26",
            end_date="2026-08-26",
        )
        assert response.status_code == 201, response.text

    def test_edit_end_only_checked_against_stored_start(
        self, client, consultant_admin_headers
    ):
        created = _create(
            client,
            consultant_admin_headers,
            start_date="2026-08-26",
            end_date="2026-12-31",
        ).json()
        response = client.put(
            f"/consultant_management/{created['id']}",
            json={"end_date": "2026-08-25"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422, response.text
        assert _field_errors(response)["end_date"] == CONTRACT_DATE_MESSAGE

    def test_edit_start_only_checked_against_stored_end(
        self, client, consultant_admin_headers
    ):
        created = _create(
            client,
            consultant_admin_headers,
            start_date="2026-08-01",
            end_date="2026-08-25",
        ).json()
        response = client.put(
            f"/consultant_management/{created['id']}",
            json={"start_date": "2026-08-26"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422, response.text
        assert _field_errors(response)["end_date"] == CONTRACT_DATE_MESSAGE


class TestRates:
    """CREG-006 (CB-06/07/09): negative hourly rate was accepted."""

    def test_negative_hourly_rate_rejected_on_create(
        self, client, consultant_admin_headers
    ):
        response = _create(client, consultant_admin_headers, hourly_rate=-5)
        assert response.status_code == 422
        assert (
            _field_errors(response)["hourly_rate"] == "Hourly rate can't be negative."
        )

    def test_negative_daily_rate_rejected_on_edit(
        self, client, consultant_admin_headers
    ):
        created = _create(client, consultant_admin_headers).json()
        response = client.put(
            f"/consultant_management/{created['id']}",
            json={"daily_rate": -0.01},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422
        assert "daily_rate" in _field_errors(response)

    def test_huge_rate_rejected(self, client, consultant_admin_headers):
        response = _create(client, consultant_admin_headers, hourly_rate=1e20)
        assert response.status_code == 422
        assert "hourly_rate" in _field_errors(response)

    def test_three_decimals_refused_not_rounded(self, client, consultant_admin_headers):
        response = _create(client, consultant_admin_headers, hourly_rate=12.345)
        assert response.status_code == 422
        assert "hourly_rate" in _field_errors(response)

    def test_valid_rate_saved_as_sent(self, client, consultant_admin_headers):
        response = _create(client, consultant_admin_headers, hourly_rate=125.5)
        assert response.status_code == 201, response.text
        assert response.json()["hourly_rate"] == 125.5

    def test_negative_cv_sequence_rejected(self, client, consultant_admin_headers):
        created = _create(client, consultant_admin_headers).json()
        response = client.post(
            f"/consultant_management/{created['id']}/cv/courses",
            json={"name": "GLP refresher", "sequence": -1},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422


class TestText:
    def test_name_trimmed_and_whitespace_collapsed(
        self, client, consultant_admin_headers
    ):
        response = _create(client, consultant_admin_headers, name="  Ada   Lovelace ")
        assert response.status_code == 201
        assert response.json()["name"] == "Ada Lovelace"

    def test_whitespace_only_optional_text_saved_as_empty(
        self, client, consultant_admin_headers
    ):
        response = _create(client, consultant_admin_headers, job_title="   ")
        assert response.status_code == 201
        assert response.json()["job_title"] is None

    def test_name_too_long_is_field_error(self, client, consultant_admin_headers):
        response = _create(client, consultant_admin_headers, name="x" * 256)
        assert response.status_code == 422
        assert (
            _field_errors(response)["name"] == "Name must be 255 characters or fewer."
        )

    def test_blank_simple_cv_item_refused(self, client, consultant_admin_headers):
        created = _create(client, consultant_admin_headers).json()
        response = client.post(
            f"/consultant_management/{created['id']}/cv/publications",
            json={"name": "   "},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422
        assert _field_errors(response)["name"] == "Name is required."

    def test_experience_to_before_from_refused(self, client, consultant_admin_headers):
        created = _create(client, consultant_admin_headers).json()
        response = client.post(
            f"/consultant_management/{created['id']}/cv/experience",
            json={
                "company_name": "Acme",
                "date_from": "2022-05-01",
                "date_to": "2021-01-01",
            },
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422
        assert "date_to" in _field_errors(response)

    def test_experience_free_text_dates_still_allowed(
        self, client, consultant_admin_headers
    ):
        created = _create(client, consultant_admin_headers).json()
        response = client.post(
            f"/consultant_management/{created['id']}/cv/experience",
            json={
                "company_name": "Acme",
                "date_from": "Jan 2020",
                "date_to": "Present",
            },
            headers=consultant_admin_headers,
        )
        assert response.status_code == 201, response.text


class TestTagNames:
    def test_near_duplicate_tag_name_rejected(self, client, consultant_admin_headers):
        base = f"Regulatory {uuid.uuid4().hex[:6]}"
        first = client.post(
            "/consultant_management/tags",
            json={"name": base},
            headers=consultant_admin_headers,
        )
        assert first.status_code == 201
        dup = client.post(
            "/consultant_management/tags",
            json={"name": "  " + base.upper().replace(" ", "   ") + " "},
            headers=consultant_admin_headers,
        )
        assert dup.status_code == 409
        assert "already exists" in _field_errors(dup)["name"]

    def test_rename_onto_existing_name_rejected(self, client, consultant_admin_headers):
        suffix = uuid.uuid4().hex[:6]
        client.post(
            "/consultant_management/tags",
            json={"name": f"Alpha {suffix}"},
            headers=consultant_admin_headers,
        )
        other = client.post(
            "/consultant_management/tags",
            json={"name": f"Beta {suffix}"},
            headers=consultant_admin_headers,
        ).json()
        response = client.put(
            f"/consultant_management/tags/{other['id']}",
            json={"name": f"alpha {suffix}"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 409

    def test_tag_search_escapes_wildcards(self, client, consultant_admin_headers):
        suffix = uuid.uuid4().hex[:6]
        client.post(
            "/consultant_management/tags",
            json={"name": f"Plain {suffix}"},
            headers=consultant_admin_headers,
        )
        response = client.get(
            "/consultant_management/tags",
            params={"q": "%"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200
        assert all("%" in t["name"] for t in response.json())


class TestListSearchAndSort:
    def test_search_percent_matches_literally(self, client, consultant_admin_headers):
        marker = uuid.uuid4().hex[:8]
        literal = _create(
            client, consultant_admin_headers, name=f"100% {marker}"
        ).json()
        _create(client, consultant_admin_headers, name=f"Plain {marker}")
        response = client.get(
            "/consultant_management/",
            params={"q": "100%", "size": 100},
            headers=consultant_admin_headers,
        )
        ids = {item["id"] for item in response.json()["items"]}
        assert literal["id"] in ids
        assert all("%" in item["name"] for item in response.json()["items"])

    def test_search_matches_job_title(self, client, consultant_admin_headers):
        marker = uuid.uuid4().hex[:8]
        created = _create(
            client, consultant_admin_headers, job_title=f"Toxicologist {marker}"
        ).json()
        response = client.get(
            "/consultant_management/",
            params={"q": marker},
            headers=consultant_admin_headers,
        )
        assert [item["id"] for item in response.json()["items"]] == [created["id"]]

    def test_sort_by_name_case_insensitive_both_directions(
        self, client, consultant_admin_headers
    ):
        marker = uuid.uuid4().hex[:8]
        for name in (f"bravo {marker}", f"Alpha {marker}", f"charlie {marker}"):
            _create(client, consultant_admin_headers, name=name)

        def names(sort):
            response = client.get(
                "/consultant_management/",
                params={"q": marker, "sort": sort},
                headers=consultant_admin_headers,
            )
            assert response.status_code == 200
            return [item["name"].split()[0] for item in response.json()["items"]]

        assert names("name") == ["Alpha", "bravo", "charlie"]
        assert names("-name") == ["charlie", "bravo", "Alpha"]

    def test_sort_by_manager_and_unknown_key(
        self, client, consultant_admin_headers, seeded_employee
    ):
        marker = uuid.uuid4().hex[:8]
        lead = _create(
            client, consultant_admin_headers, name=f"Zed lead {marker}"
        ).json()
        _create(
            client,
            consultant_admin_headers,
            name=f"A reports-to-consultant {marker}",
            consultant_manager_id=lead["id"],
        )
        _create(
            client,
            consultant_admin_headers,
            name=f"B reports-to-employee {marker}",
            manager_id=str(seeded_employee.id),
        )
        response = client.get(
            "/consultant_management/",
            params={"q": marker, "sort": "manager"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200
        managers = [
            (item.get("manager") or item.get("consultant_manager") or {}).get("name")
            for item in response.json()["items"]
        ]
        # "Manager One" < "Zed lead …", rows without a manager last.
        assert managers[0] == "Manager One"
        assert managers[-1] is None

        fallback = client.get(
            "/consultant_management/",
            params={"q": marker, "sort": "not_a_column"},
            headers=consultant_admin_headers,
        )
        assert fallback.status_code == 200
        assert len(fallback.json()["items"]) == 3


class TestAuditTrail:
    def test_status_change_logged_with_label(
        self, client, db, consultant_admin_headers
    ):
        from api.v1.chatter.models import Message

        created = _create(client, consultant_admin_headers).json()
        client.put(
            f"/consultant_management/{created['id']}",
            json={"status": "on_leave"},
            headers=consultant_admin_headers,
        )
        messages = (
            db.query(Message)
            .filter(Message.res_model == "consultants", Message.res_id == created["id"])
            .all()
        )
        values = [
            (tv.field_label, tv.old_value, tv.new_value)
            for m in messages
            for tv in m.tracking_values
        ]
        assert ("Status", "Onboarding", "On Leave") in values
        # One entry per save: the create entry + the status change entry.
        assert len(messages) == 2

    def test_cv_line_add_logged(self, client, db, consultant_admin_headers):
        from api.v1.chatter.models import Message

        created = _create(client, consultant_admin_headers).json()
        client.post(
            f"/consultant_management/{created['id']}/cv/courses",
            json={"name": "GLP refresher"},
            headers=consultant_admin_headers,
        )
        messages = (
            db.query(Message)
            .filter(Message.res_model == "consultants", Message.res_id == created["id"])
            .all()
        )
        values = [
            (tv.field_label, tv.new_value) for m in messages for tv in m.tracking_values
        ]
        assert ("External Course / Meeting", "GLP refresher") in values


class TestCvLengths:
    def test_professional_org_name_over_column_length_is_422(
        self, client, consultant_admin_headers
    ):
        created = _create(client, consultant_admin_headers).json()
        response = client.post(
            f"/consultant_management/{created['id']}/cv/professional-orgs",
            json={"name": "x" * 256},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422
        assert (
            _field_errors(response)["name"] == "Name must be 255 characters or fewer."
        )
