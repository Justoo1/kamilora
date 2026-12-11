import uuid

import pytest

# (endpoint path segment, ORM model name) for the identical name-only
# training catalogs. Parametrizing keeps one source of truth for all of them.
CATALOGS = [
    ("training-skills", "TrainingSkill"),
    ("curriculum-skills", "CurriculumSkill"),
    ("species", "Species"),
    ("trainings", "Training"),
]
CATALOG_IDS = [c[0] for c in CATALOGS]


def _model(name):
    import api.v1.hr.models as m

    return getattr(m, name)


def _create(client, headers, path, name=None):
    if name is None:
        name = f"Cat_{uuid.uuid4().hex[:8]}"
    resp = client.post(f"/hr/{path}", json={"name": name}, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.parametrize("path,model_name", CATALOGS, ids=CATALOG_IDS)
class TestTrainingCatalogCrud:
    def test_create_returns_201(self, client, hr_admin_headers, path, model_name):
        body = _create(client, hr_admin_headers, path)
        assert body["id"]
        assert body["name"].startswith("Cat_")
        assert "created_at" in body and "updated_at" in body

    def test_duplicate_name_returns_409(
        self, client, hr_admin_headers, path, model_name
    ):
        name = f"Dup_{uuid.uuid4().hex[:8]}"
        _create(client, hr_admin_headers, path, name=name)
        resp = client.post(f"/hr/{path}", json={"name": name}, headers=hr_admin_headers)
        assert resp.status_code == 409

    def test_duplicate_name_case_insensitive(
        self, client, hr_admin_headers, path, model_name
    ):
        name = f"Mouse_{uuid.uuid4().hex[:6]}"
        _create(client, hr_admin_headers, path, name=name)
        resp = client.post(
            f"/hr/{path}", json={"name": name.upper()}, headers=hr_admin_headers
        )
        assert resp.status_code == 409

    def test_empty_name_returns_422(self, client, hr_admin_headers, path, model_name):
        resp = client.post(f"/hr/{path}", json={"name": ""}, headers=hr_admin_headers)
        assert resp.status_code == 422

    def test_list_paginated_and_searchable(
        self, client, hr_admin_headers, path, model_name
    ):
        unique = f"Zeb_{uuid.uuid4().hex[:8]}"
        _create(client, hr_admin_headers, path, name=unique)
        resp = client.get(f"/hr/{path}", headers=hr_admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert "items" in body and "total" in body

        resp = client.get(f"/hr/{path}?q={unique}", headers=hr_admin_headers)
        items = resp.json()["items"]
        assert any(i["name"] == unique for i in items)
        assert all(i["name"] == unique for i in items)

    def test_get_detail_and_404(self, client, hr_admin_headers, path, model_name):
        created = _create(client, hr_admin_headers, path)
        resp = client.get(f"/hr/{path}/{created['id']}", headers=hr_admin_headers)
        assert resp.status_code == 200
        assert resp.json()["id"] == created["id"]

        resp = client.get(f"/hr/{path}/{uuid.uuid4()}", headers=hr_admin_headers)
        assert resp.status_code == 404

    def test_update_name(self, client, hr_admin_headers, path, model_name):
        created = _create(client, hr_admin_headers, path)
        new_name = f"Ren_{uuid.uuid4().hex[:8]}"
        resp = client.put(
            f"/hr/{path}/{created['id']}",
            json={"name": new_name},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == new_name

    def test_update_to_existing_name_returns_409(
        self, client, hr_admin_headers, path, model_name
    ):
        taken = f"Taken_{uuid.uuid4().hex[:8]}"
        _create(client, hr_admin_headers, path, name=taken)
        other = _create(client, hr_admin_headers, path)
        resp = client.put(
            f"/hr/{path}/{other['id']}",
            json={"name": taken},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 409

    def test_update_to_own_name_succeeds(
        self, client, hr_admin_headers, path, model_name
    ):
        created = _create(client, hr_admin_headers, path)
        resp = client.put(
            f"/hr/{path}/{created['id']}",
            json={"name": created["name"]},
            headers=hr_admin_headers,
        )
        assert resp.status_code == 200

    def test_delete(self, client, db, hr_admin_headers, path, model_name):
        created = _create(client, hr_admin_headers, path)
        resp = client.delete(f"/hr/{path}/{created['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204
        model = _model(model_name)
        assert db.query(model).filter(model.id == created["id"]).first() is None

    def test_delete_404_when_unknown(self, client, hr_admin_headers, path, model_name):
        resp = client.delete(f"/hr/{path}/{uuid.uuid4()}", headers=hr_admin_headers)
        assert resp.status_code == 404


@pytest.mark.parametrize("path,model_name", CATALOGS, ids=CATALOG_IDS)
class TestTrainingCatalogPermissions:
    def test_viewer_can_list(self, client, hr_viewer_headers, path, model_name):
        resp = client.get(f"/hr/{path}", headers=hr_viewer_headers)
        assert resp.status_code == 200

    def test_viewer_cannot_create(self, client, hr_viewer_headers, path, model_name):
        resp = client.post(
            f"/hr/{path}", json={"name": "Nope"}, headers=hr_viewer_headers
        )
        assert resp.status_code == 403

    def test_manager_can_create_not_delete(
        self, client, hr_admin_headers, hr_manager_headers, path, model_name
    ):
        resp = client.post(
            f"/hr/{path}",
            json={"name": f"Mgr_{uuid.uuid4().hex[:6]}"},
            headers=hr_manager_headers,
        )
        assert resp.status_code == 201
        created = _create(client, hr_admin_headers, path)
        resp = client.delete(f"/hr/{path}/{created['id']}", headers=hr_manager_headers)
        assert resp.status_code == 403

    def test_admin_can_delete(self, client, hr_admin_headers, path, model_name):
        created = _create(client, hr_admin_headers, path)
        resp = client.delete(f"/hr/{path}/{created['id']}", headers=hr_admin_headers)
        assert resp.status_code == 204

    def test_companyless_user_blocked(
        self, client, companyless_user_headers, path, model_name
    ):
        resp = client.get(f"/hr/{path}", headers=companyless_user_headers)
        assert resp.status_code == 403


@pytest.mark.parametrize("path,model_name", CATALOGS, ids=CATALOG_IDS)
class TestTrainingCatalogTenantScoping:
    def test_cross_tenant_get_returns_404(
        self, client, db, hr_admin_headers, path, model_name
    ):
        from api.v1.company.models import Company

        model = _model(model_name)
        other = Company(id=uuid.uuid4(), company_name=f"Other_{uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        foreign = model(id=uuid.uuid4(), company_id=other.id, name="Foreign")
        db.add(foreign)
        db.commit()

        resp = client.get(f"/hr/{path}/{foreign.id}", headers=hr_admin_headers)
        assert resp.status_code == 404

        db.delete(foreign)
        db.delete(other)
        db.commit()
