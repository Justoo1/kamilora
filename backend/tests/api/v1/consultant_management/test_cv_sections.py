def _create_consultant(client, headers, name="CV Test Consultant"):
    return client.post(
        "/consultant_management/", json={"name": name}, headers=headers
    ).json()


class TestExperience:
    def test_add_update_delete_experience(self, client, consultant_admin_headers):
        consultant = _create_consultant(client, consultant_admin_headers)

        add = client.post(
            f"/consultant_management/{consultant['id']}/cv/experience",
            json={"company_name": "Acme", "job_position": "CFO", "date_from": "2020"},
            headers=consultant_admin_headers,
        )
        assert add.status_code == 201, add.text
        item = add.json()
        assert item["company_name"] == "Acme"

        update = client.put(
            f"/consultant_management/{consultant['id']}/cv/experience/{item['id']}",
            json={"date_to": "2022"},
            headers=consultant_admin_headers,
        )
        assert update.status_code == 200
        assert update.json()["date_to"] == "2022"
        assert update.json()["company_name"] == "Acme"  # untouched

        fetched = client.get(
            f"/consultant_management/{consultant['id']}",
            headers=consultant_admin_headers,
        )
        assert len(fetched.json()["experience"]) == 1

        delete = client.delete(
            f"/consultant_management/{consultant['id']}/cv/experience/{item['id']}",
            headers=consultant_admin_headers,
        )
        assert delete.status_code == 204

        fetched2 = client.get(
            f"/consultant_management/{consultant['id']}",
            headers=consultant_admin_headers,
        )
        assert fetched2.json()["experience"] == []


class TestEducation:
    def test_add_education(self, client, consultant_admin_headers):
        consultant = _create_consultant(client, consultant_admin_headers)
        add = client.post(
            f"/consultant_management/{consultant['id']}/cv/education",
            json={"certificate": "MBA", "institution": "Wharton", "year": "2010"},
            headers=consultant_admin_headers,
        )
        assert add.status_code == 201, add.text
        assert add.json()["certificate"] == "MBA"


class TestSimpleCvSections:
    def test_professional_orgs_publications_and_courses(
        self, client, consultant_admin_headers
    ):
        consultant = _create_consultant(client, consultant_admin_headers)
        for section in ("professional-orgs", "publications", "courses"):
            add = client.post(
                f"/consultant_management/{consultant['id']}/cv/{section}",
                json={"name": f"Item for {section}"},
                headers=consultant_admin_headers,
            )
            assert add.status_code == 201, add.text
            item = add.json()

            update = client.put(
                f"/consultant_management/{consultant['id']}/cv/{section}/{item['id']}",
                json={"name": f"Updated {section}"},
                headers=consultant_admin_headers,
            )
            assert update.status_code == 200
            assert update.json()["name"] == f"Updated {section}"

            delete = client.delete(
                f"/consultant_management/{consultant['id']}/cv/{section}/{item['id']}",
                headers=consultant_admin_headers,
            )
            assert delete.status_code == 204

    def test_unknown_section_returns_404(self, client, consultant_admin_headers):
        consultant = _create_consultant(client, consultant_admin_headers)
        response = client.post(
            f"/consultant_management/{consultant['id']}/cv/not-a-real-section",
            json={"name": "x"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 404

    def test_cv_item_404_for_wrong_consultant(self, client, consultant_admin_headers):
        consultant_a = _create_consultant(client, consultant_admin_headers, name="A")
        consultant_b = _create_consultant(client, consultant_admin_headers, name="B")
        add = client.post(
            f"/consultant_management/{consultant_a['id']}/cv/publications",
            json={"name": "A's publication"},
            headers=consultant_admin_headers,
        )
        item_id = add.json()["id"]

        # Attempting to update/delete via consultant_b's id must 404 — the item
        # doesn't belong to that consultant.
        update = client.put(
            f"/consultant_management/{consultant_b['id']}/cv/publications/{item_id}",
            json={"name": "hijacked"},
            headers=consultant_admin_headers,
        )
        assert update.status_code == 404
