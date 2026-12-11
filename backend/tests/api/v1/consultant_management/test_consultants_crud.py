import uuid


def _create(client, headers, name="Jane Consultant", **extra):
    payload = {"name": name, **extra}
    return client.post("/consultant_management/", json=payload, headers=headers)


class TestConsultantCreate:
    def test_create_minimal(self, client, consultant_admin_headers):
        response = _create(client, consultant_admin_headers)
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["name"] == "Jane Consultant"
        assert body["status"] == "onboarding"
        assert body["manager"] is None
        assert body["partner"] is None
        assert body["experience"] == []
        assert body["tags"] == []

    def test_create_with_manager(
        self, client, consultant_admin_headers, seeded_employee
    ):
        response = _create(
            client, consultant_admin_headers, manager_id=str(seeded_employee.id)
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["manager"]["id"] == str(seeded_employee.id)
        assert body["manager"]["name"] == "Manager One"

    def test_create_with_invalid_manager_id_rejected(
        self, client, consultant_admin_headers
    ):
        response = _create(
            client, consultant_admin_headers, manager_id=str(uuid.uuid4())
        )
        assert response.status_code == 422

    def test_create_with_partner(
        self, client, consultant_admin_headers, seeded_partner
    ):
        response = _create(
            client, consultant_admin_headers, partner_id=str(seeded_partner.id)
        )
        assert response.status_code == 201, response.text
        assert response.json()["partner"]["id"] == str(seeded_partner.id)

    def test_create_with_invalid_partner_id_rejected(
        self, client, consultant_admin_headers
    ):
        response = _create(
            client, consultant_admin_headers, partner_id=str(uuid.uuid4())
        )
        assert response.status_code == 422

    def test_create_end_date_before_start_date_rejected(
        self, client, consultant_admin_headers
    ):
        response = _create(
            client,
            consultant_admin_headers,
            start_date="2026-06-01",
            end_date="2026-01-01",
        )
        assert response.status_code == 422

    def test_create_blank_name_rejected(self, client, consultant_admin_headers):
        response = _create(client, consultant_admin_headers, name="   ")
        assert response.status_code == 422


class TestConsultantRead:
    def test_get_404_when_unknown(self, client, consultant_admin_headers):
        response = client.get(
            f"/consultant_management/{uuid.uuid4()}", headers=consultant_admin_headers
        )
        assert response.status_code == 404

    def test_list_paginated(self, client, consultant_admin_headers):
        _create(client, consultant_admin_headers, name="Alpha")
        _create(client, consultant_admin_headers, name="Bravo")
        response = client.get(
            "/consultant_management/", headers=consultant_admin_headers
        )
        assert response.status_code == 200
        body = response.json()
        names = {item["name"] for item in body["items"]}
        assert {"Alpha", "Bravo"}.issubset(names)

    def test_list_filter_by_status(self, client, consultant_admin_headers):
        active = _create(
            client, consultant_admin_headers, name="ActiveOne", status="active"
        )
        _create(client, consultant_admin_headers, name="OnboardingOne")
        response = client.get(
            "/consultant_management/?status=active", headers=consultant_admin_headers
        )
        ids = {item["id"] for item in response.json()["items"]}
        assert active.json()["id"] in ids

    def test_list_search_by_name(self, client, consultant_admin_headers):
        created = _create(client, consultant_admin_headers, name="Zaphod Beeblebrox")
        response = client.get(
            "/consultant_management/?q=Zaphod", headers=consultant_admin_headers
        )
        ids = {item["id"] for item in response.json()["items"]}
        assert created.json()["id"] in ids


class TestConsultantUpdate:
    def test_partial_update_only_changes_supplied_fields(
        self, client, consultant_admin_headers
    ):
        created = _create(
            client, consultant_admin_headers, job_title="Interim CFO"
        ).json()
        response = client.put(
            f"/consultant_management/{created['id']}",
            json={"status": "active"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "active"
        assert body["job_title"] == "Interim CFO"

    def test_update_manager_id(self, client, consultant_admin_headers, seeded_employee):
        created = _create(client, consultant_admin_headers).json()
        response = client.put(
            f"/consultant_management/{created['id']}",
            json={"manager_id": str(seeded_employee.id)},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["manager"]["id"] == str(seeded_employee.id)

    def test_update_with_invalid_manager_id_rejected(
        self, client, consultant_admin_headers
    ):
        created = _create(client, consultant_admin_headers).json()
        response = client.put(
            f"/consultant_management/{created['id']}",
            json={"manager_id": str(uuid.uuid4())},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422


class TestConsultantDelete:
    def test_delete_removes_row(self, client, db, consultant_admin_headers):
        from api.v1.consultant_management.models import Consultant

        created = _create(client, consultant_admin_headers).json()
        response = client.delete(
            f"/consultant_management/{created['id']}", headers=consultant_admin_headers
        )
        assert response.status_code == 204
        assert (
            db.query(Consultant).filter(Consultant.id == created["id"]).first() is None
        )

    def test_delete_404_when_unknown(self, client, consultant_admin_headers):
        response = client.delete(
            f"/consultant_management/{uuid.uuid4()}", headers=consultant_admin_headers
        )
        assert response.status_code == 404


class TestConsultantBulkDelete:
    def test_bulk_delete_removes_all(self, client, db, consultant_admin_headers):
        from api.v1.consultant_management.models import Consultant

        first = _create(client, consultant_admin_headers, name="Bulk One").json()
        second = _create(client, consultant_admin_headers, name="Bulk Two").json()

        response = client.post(
            "/consultant_management/bulk-delete",
            json={"consultant_ids": [first["id"], second["id"]]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert set(body["deleted_ids"]) == {first["id"], second["id"]}
        assert body["failed"] == []
        assert (
            db.query(Consultant)
            .filter(Consultant.id.in_([first["id"], second["id"]]))
            .count()
            == 0
        )

    def test_bulk_delete_reports_partial_failure(
        self, client, consultant_admin_headers
    ):
        created = _create(client, consultant_admin_headers, name="Bulk Three").json()
        missing_id = str(uuid.uuid4())

        response = client.post(
            "/consultant_management/bulk-delete",
            json={"consultant_ids": [created["id"], missing_id]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["deleted_ids"] == [created["id"]]
        assert len(body["failed"]) == 1
        assert body["failed"][0]["id"] == missing_id

    def test_bulk_delete_requires_delete_permission(
        self, client, consultant_manager_headers
    ):
        created = _create(client, consultant_manager_headers, name="Bulk Four").json()
        response = client.post(
            "/consultant_management/bulk-delete",
            json={"consultant_ids": [created["id"]]},
            headers=consultant_manager_headers,
        )
        assert response.status_code == 403

    def test_bulk_delete_rejects_empty_list(self, client, consultant_admin_headers):
        response = client.post(
            "/consultant_management/bulk-delete",
            json={"consultant_ids": []},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422


class TestConsultantPartnerLink:
    def test_link_and_unlink_partner(
        self, client, consultant_admin_headers, seeded_partner
    ):
        created = _create(client, consultant_admin_headers).json()
        link = client.post(
            f"/consultant_management/{created['id']}/link-partner",
            json={"partner_id": str(seeded_partner.id)},
            headers=consultant_admin_headers,
        )
        assert link.status_code == 200
        assert link.json()["partner"]["id"] == str(seeded_partner.id)

        unlink = client.delete(
            f"/consultant_management/{created['id']}/link-partner",
            headers=consultant_admin_headers,
        )
        assert unlink.status_code == 200
        assert unlink.json()["partner"] is None


class TestConsultantPermissions:
    def test_viewer_can_read_but_not_create(
        self, client, consultant_admin_headers, consultant_viewer_headers
    ):
        _create(client, consultant_admin_headers, name="Visible One")
        read = client.get("/consultant_management/", headers=consultant_viewer_headers)
        assert read.status_code == 200

        create = _create(client, consultant_viewer_headers, name="Blocked")
        assert create.status_code == 403

    def test_manager_can_create_but_not_delete(
        self, client, consultant_manager_headers
    ):
        created = _create(
            client, consultant_manager_headers, name="Manager Made"
        ).json()
        delete = client.delete(
            f"/consultant_management/{created['id']}",
            headers=consultant_manager_headers,
        )
        assert delete.status_code == 403
