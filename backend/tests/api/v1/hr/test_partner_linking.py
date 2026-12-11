import uuid


def _create_employee_via_api(client, headers, **fields):
    payload = {
        "first_name": fields.pop("first_name", "Partner"),
        "last_name": fields.pop("last_name", "LinkTest"),
        "employment_type": fields.pop("employment_type", "full_time"),
        **fields,
    }
    response = client.post("/hr/employees", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _make_partner(db, company_id):
    from api.v1.partners.models import Partner, PartnerType

    p = Partner(
        id=uuid.uuid4(),
        company_id=company_id,
        name=f"Test Partner {uuid.uuid4().hex[:6]}",
        partner_type=PartnerType.company,
    )
    db.add(p)
    db.commit()
    return p


class TestLinkPartner:
    def test_link_partner_success(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)

        response = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["partner_id"] == str(partner.id)

        db.delete(partner)
        db.commit()

    def test_link_partner_cross_company_returns_422(
        self, client, db, hr_admin_headers, seeded_company
    ):
        from api.v1.company.models import Company

        other_company = Company(id=uuid.uuid4(), company_name="Other Corp")
        db.add(other_company)
        db.commit()

        emp = _create_employee_via_api(client, hr_admin_headers)
        foreign_partner = _make_partner(db, other_company.id)

        response = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(foreign_partner.id)},
            headers=hr_admin_headers,
        )
        assert response.status_code == 422, response.text

        db.delete(foreign_partner)
        db.delete(other_company)
        db.commit()

    def test_link_partner_multiple_employees_can_share_partner(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp_a = _create_employee_via_api(client, hr_admin_headers)
        emp_b = _create_employee_via_api(
            client, hr_admin_headers, first_name="Second", last_name="Emp"
        )
        partner = _make_partner(db, seeded_company.id)

        r1 = client.post(
            f"/hr/employees/{emp_a['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        assert r1.status_code == 200, r1.text

        r2 = client.post(
            f"/hr/employees/{emp_b['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        assert r2.status_code == 200, r2.text

        db.delete(partner)
        db.commit()

    def test_link_partner_employee_already_has_partner_returns_409(
        self, client, db, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner_a = _make_partner(db, seeded_company.id)
        partner_b = _make_partner(db, seeded_company.id)

        r1 = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner_a.id)},
            headers=hr_admin_headers,
        )
        assert r1.status_code == 200, r1.text

        r2 = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner_b.id)},
            headers=hr_admin_headers,
        )
        assert r2.status_code == 409, r2.text
        assert "already linked" in r2.json()["message"]

        db.delete(partner_a)
        db.delete(partner_b)
        db.commit()

    def test_link_partner_nonexistent_employee_returns_404(
        self, client, db, hr_admin_headers, seeded_company
    ):
        partner = _make_partner(db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{uuid.uuid4()}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        assert response.status_code == 404, response.text

        db.delete(partner)
        db.commit()


class TestUnlinkPartner:
    def test_unlink_partner_success(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)

        client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )

        response = client.delete(
            f"/hr/employees/{emp['id']}/link-partner",
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["partner_id"] is None

        db.delete(partner)
        db.commit()

    def test_unlink_partner_no_link_returns_409(self, client, hr_admin_headers):
        emp = _create_employee_via_api(client, hr_admin_headers)
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-partner",
            headers=hr_admin_headers,
        )
        assert response.status_code == 409, response.text
        assert "not linked" in response.json()["message"]

    def test_unlink_partner_nonexistent_employee_returns_404(
        self, client, hr_admin_headers
    ):
        response = client.delete(
            f"/hr/employees/{uuid.uuid4()}/link-partner",
            headers=hr_admin_headers,
        )
        assert response.status_code == 404, response.text


class TestLinkPartnerPermissions:
    def test_viewer_cannot_link(
        self, client, db, hr_viewer_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403, response.text

        db.delete(partner)
        db.commit()

    def test_manager_cannot_link(
        self, client, db, hr_manager_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_manager_headers,
        )
        assert response.status_code == 403, response.text

        db.delete(partner)
        db.commit()

    def test_admin_can_link(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)
        response = client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text

        db.delete(partner)
        db.commit()

    def test_viewer_cannot_unlink(
        self, client, db, hr_viewer_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-partner",
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403, response.text

        db.delete(partner)
        db.commit()

    def test_manager_cannot_unlink(
        self, client, db, hr_manager_headers, hr_admin_headers, seeded_company
    ):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-partner",
            headers=hr_manager_headers,
        )
        assert response.status_code == 403, response.text

        db.delete(partner)
        db.commit()

    def test_admin_can_unlink(self, client, db, hr_admin_headers, seeded_company):
        emp = _create_employee_via_api(client, hr_admin_headers)
        partner = _make_partner(db, seeded_company.id)
        client.post(
            f"/hr/employees/{emp['id']}/link-partner",
            json={"partner_id": str(partner.id)},
            headers=hr_admin_headers,
        )
        response = client.delete(
            f"/hr/employees/{emp['id']}/link-partner",
            headers=hr_admin_headers,
        )
        assert response.status_code == 200, response.text

        db.delete(partner)
        db.commit()
