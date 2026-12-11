import uuid


def _create_company_partner(client, headers, name="Acme Corp", **extra):
    payload = {"partner_type": "company", "name": name, **extra}
    response = client.post("/partners/", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _create_individual_partner(client, headers, name="Hank", parent_id=None, **extra):
    payload = {"partner_type": "individual", "name": name, **extra}
    if parent_id is not None:
        payload["parent_id"] = parent_id
    response = client.post("/partners/", json=payload, headers=headers)
    return response


class TestPartnerCreate:
    def test_create_company_partner(self, client, partners_admin_headers):
        body = _create_company_partner(
            client, partners_admin_headers, email="ar@acme.example"
        )
        assert body["partner_type"] == "company"
        assert body["name"] == "Acme Corp"
        assert body["is_active"] is True
        assert body["is_customer"] is False
        assert body["is_vendor"] is False
        assert body["currency"] == "USD"
        assert body["children"] == []
        assert body["tags"] == []
        assert body["parent"] is None

    def test_create_defaults_to_individual(self, client, partners_admin_headers):
        response = client.post(
            "/partners/", json={"name": "Loose Person"}, headers=partners_admin_headers
        )
        assert response.status_code == 201
        assert response.json()["partner_type"] == "individual"

    def test_create_individual_under_company(self, client, partners_admin_headers):
        company = _create_company_partner(client, partners_admin_headers)
        response = _create_individual_partner(
            client, partners_admin_headers, name="Hank", parent_id=company["id"]
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["partner_type"] == "individual"
        assert body["parent"]["id"] == company["id"]

    def test_create_company_with_parent_id_rejected(
        self, client, partners_admin_headers
    ):
        parent = _create_company_partner(client, partners_admin_headers)
        response = client.post(
            "/partners/",
            json={
                "partner_type": "company",
                "name": "Subsidiary Co",
                "parent_id": parent["id"],
            },
            headers=partners_admin_headers,
        )
        assert response.status_code == 422
        assert "individual" in response.json()["message"]

    def test_create_individual_with_invalid_parent_id_rejected(
        self, client, partners_admin_headers
    ):
        response = client.post(
            "/partners/",
            json={
                "partner_type": "individual",
                "name": "Orphan",
                "parent_id": str(uuid.uuid4()),
            },
            headers=partners_admin_headers,
        )
        assert response.status_code == 422

    def test_create_individual_under_non_company_partner_rejected(
        self, client, partners_admin_headers
    ):
        # parent here is type=individual, so cannot be a parent
        response = _create_individual_partner(
            client, partners_admin_headers, name="ParentIndividual"
        )
        assert response.status_code == 201
        wrong_parent = response.json()
        response = client.post(
            "/partners/",
            json={
                "partner_type": "individual",
                "name": "Child",
                "parent_id": wrong_parent["id"],
            },
            headers=partners_admin_headers,
        )
        assert response.status_code == 422

    def test_create_with_duplicate_ref_returns_409(
        self, client, partners_admin_headers
    ):
        _create_company_partner(
            client, partners_admin_headers, name="First", ref="DUP-001"
        )
        response = client.post(
            "/partners/",
            json={
                "partner_type": "company",
                "name": "Second",
                "ref": "DUP-001",
            },
            headers=partners_admin_headers,
        )
        assert response.status_code == 409
        assert "DUP-001" in response.json()["message"]


class TestPartnerRead:
    def test_get_partner_includes_children_and_tags(
        self, client, partners_admin_headers
    ):
        parent = _create_company_partner(client, partners_admin_headers)
        _create_individual_partner(
            client, partners_admin_headers, name="Child A", parent_id=parent["id"]
        )
        response = client.get(
            f"/partners/{parent['id']}", headers=partners_admin_headers
        )
        assert response.status_code == 200
        body = response.json()
        assert len(body["children"]) == 1
        assert body["children"][0]["name"] == "Child A"
        assert body["tags"] == []

    def test_get_partner_404_when_unknown(self, client, partners_admin_headers):
        response = client.get(
            f"/partners/{uuid.uuid4()}", headers=partners_admin_headers
        )
        assert response.status_code == 404

    def test_list_partners_paginated_and_default_active_only(
        self, client, partners_admin_headers
    ):
        a = _create_company_partner(client, partners_admin_headers, name="Alpha Co")
        b = _create_company_partner(client, partners_admin_headers, name="Bravo Co")

        # soft-delete one
        client.delete(f"/partners/{b['id']}", headers=partners_admin_headers)

        response = client.get("/partners/", headers=partners_admin_headers)
        assert response.status_code == 200
        body = response.json()
        assert "items" in body
        ids = {item["id"] for item in body["items"]}
        assert a["id"] in ids
        assert b["id"] not in ids  # default filter hides inactive

    def test_list_partners_include_inactive(self, client, partners_admin_headers):
        partner = _create_company_partner(
            client, partners_admin_headers, name="Inactive Co"
        )
        client.delete(f"/partners/{partner['id']}", headers=partners_admin_headers)

        response = client.get(
            "/partners/?is_active=false", headers=partners_admin_headers
        )
        ids = {item["id"] for item in response.json()["items"]}
        assert partner["id"] in ids

    def test_list_partner_list_item_excludes_children(
        self, client, partners_admin_headers
    ):
        response = client.get("/partners/", headers=partners_admin_headers)
        for item in response.json()["items"]:
            assert "children" not in item


class TestPartnerUpdate:
    def test_partial_update_only_changes_supplied_fields(
        self, client, partners_admin_headers
    ):
        partner = _create_company_partner(
            client, partners_admin_headers, email="orig@example.com"
        )
        response = client.put(
            f"/partners/{partner['id']}",
            json={"website": "https://new.example"},
            headers=partners_admin_headers,
        )
        assert response.status_code == 200
        body = response.json()
        assert body["website"] == "https://new.example"
        assert body["email"] == "orig@example.com"  # untouched

    def test_update_ref_to_existing_value_returns_409(
        self, client, partners_admin_headers
    ):
        a = _create_company_partner(client, partners_admin_headers, name="A", ref="A-1")
        b = _create_company_partner(client, partners_admin_headers, name="B", ref="B-1")
        response = client.put(
            f"/partners/{b['id']}",
            json={"ref": "A-1"},
            headers=partners_admin_headers,
        )
        assert response.status_code == 409
        # control: updating a partner's ref to its own current value must succeed
        response = client.put(
            f"/partners/{a['id']}",
            json={"ref": "A-1"},
            headers=partners_admin_headers,
        )
        assert response.status_code == 200

    def test_change_company_with_children_to_individual_returns_409(
        self, client, partners_admin_headers
    ):
        parent = _create_company_partner(client, partners_admin_headers)
        _create_individual_partner(
            client, partners_admin_headers, name="Stuck Child", parent_id=parent["id"]
        )
        response = client.put(
            f"/partners/{parent['id']}",
            json={"partner_type": "individual"},
            headers=partners_admin_headers,
        )
        assert response.status_code == 409
        assert "Reassign 1 child contact" in response.json()["message"]

    def test_set_parent_id_on_company_type_rejected(
        self, client, partners_admin_headers
    ):
        a = _create_company_partner(client, partners_admin_headers, name="A")
        b = _create_company_partner(client, partners_admin_headers, name="B")
        response = client.put(
            f"/partners/{b['id']}",
            json={"parent_id": a["id"]},
            headers=partners_admin_headers,
        )
        assert response.status_code == 422


class TestPartnerSoftDelete:
    def test_delete_sets_is_active_false(self, client, partners_admin_headers):
        partner = _create_company_partner(client, partners_admin_headers)
        response = client.delete(
            f"/partners/{partner['id']}", headers=partners_admin_headers
        )
        assert response.status_code == 200
        assert response.json()["is_active"] is False

    def test_delete_does_not_remove_row(self, client, db, partners_admin_headers):
        from api.v1.partners.models import Partner

        partner = _create_company_partner(client, partners_admin_headers)
        client.delete(f"/partners/{partner['id']}", headers=partners_admin_headers)
        row = db.query(Partner).filter(Partner.id == partner["id"]).first()
        assert row is not None
        assert row.is_active is False

    def test_delete_404_when_unknown(self, client, partners_admin_headers):
        response = client.delete(
            f"/partners/{uuid.uuid4()}", headers=partners_admin_headers
        )
        assert response.status_code == 404


class TestTenantScoping:
    def test_companyless_user_blocked_by_get_current_company(
        self, client, companyless_user_headers
    ):
        response = client.get("/partners/", headers=companyless_user_headers)
        assert response.status_code == 403

    def test_cross_tenant_get_returns_404(
        self, client, db, partners_admin_headers, seeded_company
    ):
        from uuid import uuid4

        from api.v1.company.models import Company
        from api.v1.partners.models import Partner

        other_company = Company(id=uuid4(), company_name="Other Tenant")
        db.add(other_company)
        db.commit()

        # row in *other* tenant — admin user belongs to seeded_company
        foreign = Partner(
            id=uuid4(),
            company_id=other_company.id,
            name="Foreign Partner",
            partner_type="individual",
        )
        db.add(foreign)
        db.commit()

        response = client.get(f"/partners/{foreign.id}", headers=partners_admin_headers)
        assert response.status_code == 404
