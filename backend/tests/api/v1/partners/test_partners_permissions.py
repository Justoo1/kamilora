import pytest


@pytest.fixture
def seeded_partner(client, partners_admin_headers):
    response = client.post(
        "/partners/",
        json={"partner_type": "company", "name": "Probe Corp"},
        headers=partners_admin_headers,
    )
    assert response.status_code == 201
    return response.json()


class TestPartnerSecurityGroupsSync:
    def test_partners_groups_synced(self, db):
        from api.v1.security_groups.models import SecurityGroup

        names = {
            row[0]
            for row in db.query(SecurityGroup.name)
            .filter(SecurityGroup.app_name == "partners")
            .all()
        }
        assert names == {"Contact Admin", "Contact Manager", "Contact User"}

    def test_contact_admin_group_has_all_four_permissions(self, db):
        from api.v1.security_groups.models import SecurityGroup

        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "partners",
                SecurityGroup.name == "Contact Admin",
            )
            .first()
        )
        perms = set(group.permissions.split(","))
        assert perms == {"create", "read", "update", "delete"}

    def test_contact_user_group_is_read_only(self, db):
        from api.v1.security_groups.models import SecurityGroup

        group = (
            db.query(SecurityGroup)
            .filter(
                SecurityGroup.app_name == "partners",
                SecurityGroup.name == "Contact User",
            )
            .first()
        )
        assert group.permissions == "read"


class TestViewerPermissions:
    def test_viewer_can_list(self, client, partners_viewer_headers):
        response = client.get("/partners/", headers=partners_viewer_headers)
        assert response.status_code == 200

    def test_viewer_can_read_detail(
        self, client, partners_viewer_headers, seeded_partner
    ):
        response = client.get(
            f"/partners/{seeded_partner['id']}", headers=partners_viewer_headers
        )
        assert response.status_code == 200

    def test_viewer_cannot_create(self, client, partners_viewer_headers):
        response = client.post(
            "/partners/",
            json={"name": "Forbidden"},
            headers=partners_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_update(
        self, client, partners_viewer_headers, seeded_partner
    ):
        response = client.put(
            f"/partners/{seeded_partner['id']}",
            json={"name": "Renamed"},
            headers=partners_viewer_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_delete(
        self, client, partners_viewer_headers, seeded_partner
    ):
        response = client.delete(
            f"/partners/{seeded_partner['id']}", headers=partners_viewer_headers
        )
        assert response.status_code == 403


class TestEditorPermissions:
    def test_editor_can_create(self, client, partners_editor_headers):
        response = client.post(
            "/partners/",
            json={"name": "Editor's Partner"},
            headers=partners_editor_headers,
        )
        assert response.status_code == 201

    def test_editor_can_update(self, client, partners_editor_headers, seeded_partner):
        response = client.put(
            f"/partners/{seeded_partner['id']}",
            json={"name": "Edited By Editor"},
            headers=partners_editor_headers,
        )
        assert response.status_code == 200

    def test_editor_cannot_delete(
        self, client, partners_editor_headers, seeded_partner
    ):
        response = client.delete(
            f"/partners/{seeded_partner['id']}", headers=partners_editor_headers
        )
        assert response.status_code == 403


class TestAdminPermissions:
    def test_admin_can_create_update_delete(self, client, partners_admin_headers):
        create = client.post(
            "/partners/",
            json={"name": "Admin's Partner"},
            headers=partners_admin_headers,
        )
        assert create.status_code == 201
        partner_id = create.json()["id"]

        update = client.put(
            f"/partners/{partner_id}",
            json={"name": "Admin Renamed"},
            headers=partners_admin_headers,
        )
        assert update.status_code == 200

        delete = client.delete(
            f"/partners/{partner_id}", headers=partners_admin_headers
        )
        assert delete.status_code == 200


class TestGlobalAdminBypass:
    def test_is_admin_user_bypasses_partner_guards(
        self, client, db, admin_auth_headers, seeded_company
    ):
        # admin_user fixture sets is_admin=True; that user belongs to no partners group.
        # Make sure they have a company_id so get_current_company resolves.
        from api.v1.users.models import User

        admin = (
            db.query(User)
            .filter(User.is_admin.is_(True))
            .order_by(User.created_at.desc())
            .first()
        )
        if admin and not admin.company_id:
            admin.company_id = seeded_company.id
            db.commit()

        response = client.post(
            "/partners/",
            json={"name": "Bypass Created"},
            headers=admin_auth_headers,
        )
        assert response.status_code == 201
