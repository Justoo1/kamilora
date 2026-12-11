def _create_consultant(client, headers, name="Tag Test Consultant"):
    return client.post(
        "/consultant_management/", json={"name": name}, headers=headers
    ).json()


class TestTagCrud:
    def test_create_list_update_delete_tag(self, client, consultant_admin_headers):
        create = client.post(
            "/consultant_management/tags",
            json={"name": "Turnaround", "color": "#22c55e"},
            headers=consultant_admin_headers,
        )
        assert create.status_code == 201, create.text
        tag = create.json()
        assert tag["consultant_count"] == 0

        listed = client.get(
            "/consultant_management/tags", headers=consultant_admin_headers
        )
        assert any(t["id"] == tag["id"] for t in listed.json())

        update = client.put(
            f"/consultant_management/tags/{tag['id']}",
            json={"name": "Turnaround Expert"},
            headers=consultant_admin_headers,
        )
        assert update.status_code == 200
        assert update.json()["name"] == "Turnaround Expert"

        delete = client.delete(
            f"/consultant_management/tags/{tag['id']}", headers=consultant_admin_headers
        )
        assert delete.status_code == 204

    def test_duplicate_tag_name_rejected(self, client, consultant_admin_headers):
        client.post(
            "/consultant_management/tags",
            json={"name": "Compliance"},
            headers=consultant_admin_headers,
        )
        dup = client.post(
            "/consultant_management/tags",
            json={"name": "Compliance"},
            headers=consultant_admin_headers,
        )
        assert dup.status_code == 409


class TestSetConsultantTags:
    def test_set_tags_replaces_full_set(self, client, consultant_admin_headers):
        consultant = _create_consultant(client, consultant_admin_headers)
        tag_a = client.post(
            "/consultant_management/tags",
            json={"name": "TagA"},
            headers=consultant_admin_headers,
        ).json()
        tag_b = client.post(
            "/consultant_management/tags",
            json={"name": "TagB"},
            headers=consultant_admin_headers,
        ).json()

        set1 = client.post(
            f"/consultant_management/{consultant['id']}/tags",
            json={"tag_ids": [tag_a["id"], tag_b["id"]]},
            headers=consultant_admin_headers,
        )
        assert set1.status_code == 200
        assert {t["name"] for t in set1.json()["tags"]} == {"TagA", "TagB"}

        set2 = client.post(
            f"/consultant_management/{consultant['id']}/tags",
            json={"tag_ids": [tag_a["id"]]},
            headers=consultant_admin_headers,
        )
        assert {t["name"] for t in set2.json()["tags"]} == {"TagA"}

    def test_set_tags_rejects_foreign_tag_id(self, client, consultant_admin_headers):
        import uuid

        consultant = _create_consultant(client, consultant_admin_headers)
        response = client.post(
            f"/consultant_management/{consultant['id']}/tags",
            json={"tag_ids": [str(uuid.uuid4())]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422
