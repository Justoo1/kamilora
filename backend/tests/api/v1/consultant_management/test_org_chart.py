def _create_consultant(client, headers, name="Chart Consultant", **extra):
    payload = {"name": name, **extra}
    return client.post("/consultant_management/", json=payload, headers=headers).json()


class TestOrgChartNodes:
    def test_nodes_include_consultant_and_manager_chain(
        self, client, db, consultant_admin_headers, seeded_employee, seeded_company
    ):
        from api.v1.hr.models import Employee, EmploymentType

        # Give seeded_employee a manager of their own, to prove the chain walks up.
        grand_manager = Employee(
            company_id=seeded_company.id,
            first_name="Grand",
            last_name="Boss",
            employment_type=EmploymentType.full_time,
        )
        db.add(grand_manager)
        db.commit()
        db.refresh(grand_manager)
        seeded_employee.manager_id = grand_manager.id
        db.commit()

        _create_consultant(
            client, consultant_admin_headers, manager_id=str(seeded_employee.id)
        )

        response = client.get(
            "/consultant_management/org-chart/nodes", headers=consultant_admin_headers
        )
        assert response.status_code == 200
        node_ids = {n["id"] for n in response.json()}
        assert f"e-{grand_manager.id}" in node_ids
        assert f"e-{seeded_employee.id}" in node_ids
        assert any(n.startswith("c-") for n in node_ids)

    def test_consultants_without_manager_excluded(
        self, client, consultant_admin_headers
    ):
        _create_consultant(client, consultant_admin_headers, name="No Manager")
        response = client.get(
            "/consultant_management/org-chart/nodes", headers=consultant_admin_headers
        )
        names = {n["name"] for n in response.json()}
        assert "No Manager" not in names


class TestOrgChartSignature:
    def test_initially_unsigned(self, client, consultant_admin_headers):
        response = client.get(
            "/consultant_management/org-chart/signature",
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["signed"] is False

    def test_sign_without_pin_set_returns_412(self, client, consultant_admin_headers):
        response = client.post(
            "/consultant_management/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 412

    def test_sign_then_invalidate_on_manager_change(
        self,
        client,
        db,
        consultant_admin_with_pin,
        seeded_employee,
    ):
        headers = self._login(client, consultant_admin_with_pin)

        sign = client.post(
            "/consultant_management/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=headers,
        )
        assert sign.status_code == 200, sign.text
        assert sign.json()["signed"] is True

        consultant = _create_consultant(
            client, headers, manager_id=str(seeded_employee.id)
        )

        status_after_create = client.get(
            "/consultant_management/org-chart/signature", headers=headers
        )
        assert status_after_create.json()["signed"] is False, (
            "Creating a consultant with a manager should invalidate the prior signature"
        )

        # Re-sign, then change the manager via update — should invalidate again.
        client.post(
            "/consultant_management/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=headers,
        )
        from api.v1.hr.models import Employee, EmploymentType

        other_manager = Employee(
            company_id=seeded_employee.company_id,
            first_name="Other",
            last_name="Manager",
            employment_type=EmploymentType.full_time,
        )
        db.add(other_manager)
        db.commit()
        db.refresh(other_manager)

        client.put(
            f"/consultant_management/{consultant['id']}",
            json={"manager_id": str(other_manager.id)},
            headers=headers,
        )
        status_after_update = client.get(
            "/consultant_management/org-chart/signature", headers=headers
        )
        assert status_after_update.json()["signed"] is False

    @staticmethod
    def _login(client, creds):
        response = client.post(
            "/auth/token",
            data={"username": creds["email"], "password": creds["password"]},
        )
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}


class TestOrgChartSignaturePermissions:
    def test_manager_cannot_sign(self, client, consultant_manager_headers):
        # Consultant Manager can read/create/update consultants but signing
        # the org chart is deliberately Admin-only.
        response = client.post(
            "/consultant_management/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=consultant_manager_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_sign(self, client, consultant_viewer_headers):
        response = client.post(
            "/consultant_management/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=consultant_viewer_headers,
        )
        assert response.status_code == 403

    def test_admin_can_reach_sign_endpoint(self, client, consultant_admin_headers):
        # Gets past the permission check (may still fail later for other
        # reasons, e.g. no PIN set — that's a different guard, not this one).
        response = client.post(
            "/consultant_management/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=consultant_admin_headers,
        )
        assert response.status_code != 403


class TestOrgChartSavedLayoutSync:
    """End-to-end regression: a saved layout exists, someone creates a new
    consultant and assigns their manager afterward (not at creation time) —
    the consultant must show up in the saved layout on the very next load,
    merged in alongside whatever was already saved, not wiped/rebuilt."""

    def test_consultant_assigned_a_manager_after_creation_appears_in_saved_layout(
        self, client, db, consultant_admin_headers, seeded_employee, seeded_company
    ):
        from api.v1.consultant_management.models import (
            Consultant,
            ConsultantOrgChartData,
        )

        # The test DB session is shared (no per-test rollback) across the whole
        # suite, so other tests' un-cleaned-up consultants can form their own
        # disconnected manager chains and win the "largest tree" tie-break over
        # this test's tiny one, pruning it out. get_consultant_org_chart_nodes
        # only ever includes an employee if they're an ancestor of some
        # consultant, so clearing prior consultants for this company is enough
        # to make this test's own tree unambiguously the only one — no need to
        # touch employee rows at all.
        db.query(Consultant).filter(Consultant.company_id == seeded_company.id).delete()
        db.query(ConsultantOrgChartData).filter(
            ConsultantOrgChartData.company_id == seeded_company.id
        ).delete()
        db.commit()

        manager_node_id = f"e-{seeded_employee.id}"

        # Establish a saved layout containing just the manager, as if someone
        # had used "Edit Layout" -> "Save Layout" before the new consultant existed.
        save = client.put(
            "/consultant_management/org-chart?variant=standard",
            json={"records": [{"id": manager_node_id, "text": "Manager One"}]},
            headers=consultant_admin_headers,
        )
        assert save.status_code == 200, save.text

        # Create the consultant with NO manager yet...
        created = _create_consultant(
            client, consultant_admin_headers, name="Late Assignment"
        )

        # ...then assign their manager afterward, via a separate edit.
        update = client.put(
            f"/consultant_management/{created['id']}",
            json={"manager_id": str(seeded_employee.id)},
            headers=consultant_admin_headers,
        )
        assert update.status_code == 200, update.text

        fetch = client.get(
            "/consultant_management/org-chart?variant=standard",
            headers=consultant_admin_headers,
        )
        assert fetch.status_code == 200, fetch.text
        records = fetch.json()["records"] or []
        node_ids = {r["id"] for r in records if "from" not in r}
        edges = [r for r in records if "from" in r]
        consultant_node_id = f"c-{created['id']}"

        assert consultant_node_id in node_ids, (
            "New consultant must appear in the saved layout without needing "
            "'Rebuild from live data'"
        )
        assert any(
            e["from"] == manager_node_id and e["to"] == consultant_node_id
            for e in edges
        )

    def test_renamed_consultant_shows_new_name_in_saved_layout(
        self, client, db, consultant_admin_headers, seeded_employee, seeded_company
    ):
        """A consultant renamed after their node was saved must show the new
        name on the very next load — not the name frozen at the last save."""
        from api.v1.consultant_management.models import (
            Consultant,
            ConsultantOrgChartData,
        )

        db.query(Consultant).filter(Consultant.company_id == seeded_company.id).delete()
        db.query(ConsultantOrgChartData).filter(
            ConsultantOrgChartData.company_id == seeded_company.id
        ).delete()
        db.commit()

        created = _create_consultant(
            client,
            consultant_admin_headers,
            name="Before Rename",
            manager_id=str(seeded_employee.id),
        )
        consultant_node_id = f"c-{created['id']}"

        # Save a layout capturing the consultant's original name.
        save = client.put(
            "/consultant_management/org-chart?variant=standard",
            json={
                "records": [
                    {"id": f"e-{seeded_employee.id}", "text": "Manager One"},
                    {
                        "id": consultant_node_id,
                        "text": "Before Rename\n",
                        "x": 250,
                        "y": 130,
                    },
                ]
            },
            headers=consultant_admin_headers,
        )
        assert save.status_code == 200, save.text

        rename = client.put(
            f"/consultant_management/{created['id']}",
            json={"name": "After Rename"},
            headers=consultant_admin_headers,
        )
        assert rename.status_code == 200, rename.text

        fetch = client.get(
            "/consultant_management/org-chart?variant=standard",
            headers=consultant_admin_headers,
        )
        assert fetch.status_code == 200, fetch.text
        records = fetch.json()["records"] or []
        nodes_by_id = {r["id"]: r for r in records if "from" not in r}

        renamed_node = nodes_by_id[consultant_node_id]
        assert "After Rename" in renamed_node["text"]
        assert "Before Rename" not in renamed_node["text"]
        # The manually-dragged position from the original save is untouched.
        assert renamed_node["x"] == 250
        assert renamed_node["y"] == 130
