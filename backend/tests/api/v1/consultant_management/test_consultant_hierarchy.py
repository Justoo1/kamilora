"""A consultant may report to either an HR employee (manager_id) or another
consultant (consultant_manager_id) — never both. Covers the mutual
exclusivity rule, cycle prevention, and the org chart correctly walking a
consultant -> consultant -> ... -> employee chain."""

import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from api.v1.consultant_management.models import Consultant


def _create(client, headers, name="Consultant", **extra):
    payload = {"name": name, **extra}
    return client.post("/consultant_management/", json=payload, headers=headers)


class TestConsultantManagerCreate:
    def test_create_reporting_to_another_consultant(
        self, client, consultant_admin_headers
    ):
        lead = _create(client, consultant_admin_headers, name="Lead Consultant").json()
        response = _create(
            client,
            consultant_admin_headers,
            name="Junior Consultant",
            consultant_manager_id=lead["id"],
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["consultant_manager"]["id"] == lead["id"]
        assert body["consultant_manager"]["name"] == "Lead Consultant"
        assert body["manager"] is None

    def test_cannot_be_own_manager_at_create(self, client, consultant_admin_headers):
        # A brand-new consultant has no id yet client-side, but a malicious/
        # buggy client could still try to reference a random foreign id —
        # this exercises the "must exist in tenant" branch, not self-reference
        # (that's covered at update time, where the id is known).
        response = _create(
            client,
            consultant_admin_headers,
            consultant_manager_id=str(uuid.uuid4()),
        )
        assert response.status_code == 422

    def test_cannot_set_both_manager_types_at_create(
        self, client, consultant_admin_headers, seeded_employee
    ):
        lead = _create(client, consultant_admin_headers, name="Lead Consultant").json()
        response = _create(
            client,
            consultant_admin_headers,
            name="Conflicted Consultant",
            manager_id=str(seeded_employee.id),
            consultant_manager_id=lead["id"],
        )
        assert response.status_code == 422


class TestConsultantManagerUpdate:
    def test_assigning_consultant_manager_clears_employee_manager(
        self, client, consultant_admin_headers, seeded_employee
    ):
        lead = _create(client, consultant_admin_headers, name="Lead Consultant").json()
        consultant = _create(
            client,
            consultant_admin_headers,
            name="Switching Consultant",
            manager_id=str(seeded_employee.id),
        ).json()
        assert consultant["manager"]["id"] == str(seeded_employee.id)

        response = client.put(
            f"/consultant_management/{consultant['id']}",
            json={"consultant_manager_id": lead["id"]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["consultant_manager"]["id"] == lead["id"]
        assert body["manager"] is None

    def test_assigning_employee_manager_clears_consultant_manager(
        self, client, consultant_admin_headers, seeded_employee
    ):
        lead = _create(client, consultant_admin_headers, name="Lead Consultant").json()
        consultant = _create(
            client,
            consultant_admin_headers,
            name="Switching Consultant",
            consultant_manager_id=lead["id"],
        ).json()
        assert consultant["consultant_manager"]["id"] == lead["id"]

        response = client.put(
            f"/consultant_management/{consultant['id']}",
            json={"manager_id": str(seeded_employee.id)},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["manager"]["id"] == str(seeded_employee.id)
        assert body["consultant_manager"] is None

    def test_cannot_set_both_manager_types_at_update(
        self, client, consultant_admin_headers, seeded_employee
    ):
        lead = _create(client, consultant_admin_headers, name="Lead Consultant").json()
        consultant = _create(client, consultant_admin_headers, name="Plain").json()

        response = client.put(
            f"/consultant_management/{consultant['id']}",
            json={
                "manager_id": str(seeded_employee.id),
                "consultant_manager_id": lead["id"],
            },
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422

    def test_cannot_be_own_manager(self, client, consultant_admin_headers):
        consultant = _create(client, consultant_admin_headers, name="Solo").json()
        response = client.put(
            f"/consultant_management/{consultant['id']}",
            json={"consultant_manager_id": consultant["id"]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422

    def test_direct_cycle_is_rejected(self, client, consultant_admin_headers):
        a = _create(client, consultant_admin_headers, name="A").json()
        b = _create(
            client, consultant_admin_headers, name="B", consultant_manager_id=a["id"]
        ).json()

        # A already reports to B's chain? No — B reports to A. Now try to make
        # A report to B, which would close the loop A -> B -> A.
        response = client.put(
            f"/consultant_management/{a['id']}",
            json={"consultant_manager_id": b["id"]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422

    def test_indirect_cycle_is_rejected(self, client, consultant_admin_headers):
        a = _create(client, consultant_admin_headers, name="A").json()
        b = _create(
            client, consultant_admin_headers, name="B", consultant_manager_id=a["id"]
        ).json()
        c = _create(
            client, consultant_admin_headers, name="C", consultant_manager_id=b["id"]
        ).json()

        # Chain is A <- B <- C (C reports to B reports to A). Making A report
        # to C would close a longer loop: A -> C -> B -> A.
        response = client.put(
            f"/consultant_management/{a['id']}",
            json={"consultant_manager_id": c["id"]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 422

    def test_unrelated_consultant_manager_reassignment_is_allowed(
        self, client, consultant_admin_headers
    ):
        a = _create(client, consultant_admin_headers, name="A").json()
        b = _create(client, consultant_admin_headers, name="B").json()
        c = _create(
            client, consultant_admin_headers, name="C", consultant_manager_id=a["id"]
        ).json()

        # Reassigning C from A to B is a normal, non-cyclic change.
        response = client.put(
            f"/consultant_management/{c['id']}",
            json={"consultant_manager_id": b["id"]},
            headers=consultant_admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["consultant_manager"]["id"] == b["id"]


class TestConsultantHierarchyOrgChart:
    def test_org_chart_walks_consultant_to_consultant_to_employee_chain(
        self, client, consultant_admin_headers, seeded_employee
    ):
        lead = _create(
            client,
            consultant_admin_headers,
            name="Lead Consultant",
            manager_id=str(seeded_employee.id),
        ).json()
        junior = _create(
            client,
            consultant_admin_headers,
            name="Junior Consultant",
            consultant_manager_id=lead["id"],
        ).json()

        response = client.get(
            "/consultant_management/org-chart/nodes", headers=consultant_admin_headers
        )
        assert response.status_code == 200
        nodes_by_id = {n["id"]: n for n in response.json()}

        lead_node_id = f"c-{lead['id']}"
        junior_node_id = f"c-{junior['id']}"
        employee_node_id = f"e-{seeded_employee.id}"

        assert junior_node_id in nodes_by_id
        assert lead_node_id in nodes_by_id
        assert employee_node_id in nodes_by_id
        assert nodes_by_id[junior_node_id]["manager_id"] == lead_node_id
        assert nodes_by_id[lead_node_id]["manager_id"] == employee_node_id

    def test_consultant_manager_with_no_manager_of_their_own_still_appears(
        self, client, consultant_admin_headers
    ):
        # The lead has no manager at all (neither an employee nor another
        # consultant) — they must still appear as junior's parent node.
        lead = _create(client, consultant_admin_headers, name="Standalone Lead").json()
        junior = _create(
            client,
            consultant_admin_headers,
            name="Reports To Standalone Lead",
            consultant_manager_id=lead["id"],
        ).json()

        response = client.get(
            "/consultant_management/org-chart/nodes", headers=consultant_admin_headers
        )
        nodes_by_id = {n["id"]: n for n in response.json()}
        lead_node_id = f"c-{lead['id']}"
        junior_node_id = f"c-{junior['id']}"

        assert lead_node_id in nodes_by_id
        assert nodes_by_id[lead_node_id]["manager_id"] is None
        assert nodes_by_id[junior_node_id]["manager_id"] == lead_node_id


class TestConsultantManagerDbConstraint:
    def test_db_check_constraint_rejects_both_manager_types(
        self, db, seeded_company, seeded_employee
    ):
        # Last-resort safety net if something ever bypasses the service layer.
        lead = Consultant(company_id=seeded_company.id, name="DB-level Lead")
        db.add(lead)
        db.flush()

        conflicted = Consultant(
            company_id=seeded_company.id,
            name="DB-level Conflicted",
            manager_id=seeded_employee.id,
            consultant_manager_id=lead.id,
        )
        db.add(conflicted)
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
