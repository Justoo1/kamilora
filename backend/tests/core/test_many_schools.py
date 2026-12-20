"""Phase 15a: many schools share one database. An administrator of one school
is nobody at another; a new company is set up completely at once; files that
are not public links are not served from /uploads."""

from __future__ import annotations

import os
import uuid

import pytest

from api.v1.company.models import Company
from api.v1.security_groups.models import SecurityGroup
from api.v1.users.models import User
from tests.helpers.users import bearer, create_verified_user


@pytest.fixture
def school_b(db):
    company = Company(company_name=f"School B {uuid.uuid4().hex[:6]}")
    db.add(company)
    db.commit()
    yield company
    db.query(SecurityGroup).filter(SecurityGroup.company_id == company.id).delete()
    db.query(User).filter(User.company_id == company.id).update(
        {User.company_id: None}
    )
    db.commit()


@pytest.fixture
def admin_b(db, school_b):
    user = create_verified_user(db, company_id=school_b.id, is_admin=True)
    return user, bearer(user.email, user.id)


@pytest.fixture
def user_a(db, seeded_company):
    return create_verified_user(db, company_id=seeded_company.id)


class TestCompanyRecord:
    def test_each_admin_reads_and_edits_their_own_company(
        self, client, db, admin_b, school_b, admin_auth_headers, seeded_company
    ):
        _, headers_b = admin_b
        assert client.get("/company/", headers=headers_b).json()["id"] == str(
            school_b.id
        )
        assert client.get("/company/", headers=admin_auth_headers).json()[
            "id"
        ] == str(seeded_company.id)

        before = seeded_company.company_name
        resp = client.patch(
            "/company/update", data={"tagline": "B's motto"}, headers=headers_b
        )
        assert resp.status_code == 200, resp.text
        db.refresh(seeded_company)
        db.refresh(school_b)
        assert school_b.tagline == "B's motto"
        assert seeded_company.company_name == before
        assert seeded_company.tagline != "B's motto"


class TestUsersOfAnotherSchool:
    @pytest.mark.parametrize(
        "method, path, body",
        [
            ("get", "/users/{id}", None),
            ("patch", "/users/{id}", {"full_name": "Taken over"}),
            ("post", "/users/unlock/{id}", None),
            ("patch", "/users/set-groups/{id}", {"group_ids": []}),
            ("patch", "/users/add-to-groups/{id}", {"group_ids": []}),
            ("delete", "/users/delete/{id}", None),
            ("get", "/auth/events/{id}", None),
        ],
    )
    def test_another_schools_account_reads_as_unknown(
        self, client, admin_b, user_a, method, path, body
    ):
        _, headers_b = admin_b
        url = path.format(id=user_a.id)
        kwargs = {"headers": headers_b}
        if body is not None:
            kwargs["json"] = body
        resp = getattr(client, method)(url, **kwargs)
        assert resp.status_code == 404, resp.text

    def test_an_admin_cannot_move_people_between_schools(
        self, client, admin_b, user_a, school_b
    ):
        _, headers_b = admin_b
        resp = client.patch(
            f"/users/assign-company/{user_a.id}",
            json={"company_id": str(school_b.id)},
            headers=headers_b,
        )
        assert resp.status_code == 403

    def test_an_email_used_at_another_school_is_refused_without_naming_it(
        self, client, admin_b, user_a, seeded_company
    ):
        _, headers_b = admin_b
        resp = client.post(
            "/users/",
            json={"email": user_a.email, "full_name": "Same person"},
            headers=headers_b,
        )
        assert resp.status_code == 400
        detail = resp.json().get("detail") or resp.json().get("message", "")
        assert "another organisation" in str(resp.json())
        assert seeded_company.company_name not in str(detail)


class TestSecurityGroups:
    def test_built_in_groups_are_shared_and_read_only(self, client, db, admin_b):
        _, headers_b = admin_b
        built_in = (
            db.query(SecurityGroup).filter(SecurityGroup.company_id.is_(None)).first()
        )
        listed = client.get("/security_groups/groups?size=100", headers=headers_b)
        assert listed.status_code == 200
        assert any(g["built_in"] for g in listed.json()["items"])

        resp = client.patch(
            f"/security_groups/groups/{built_in.id}",
            json={"permissions": ["read"]},
            headers=headers_b,
        )
        assert resp.status_code == 403
        resp = client.delete(f"/security_groups/groups/{built_in.id}", headers=headers_b)
        assert resp.status_code == 403

    def test_a_schools_own_group_is_invisible_to_another(
        self, client, db, admin_b, admin_auth_headers, user_a
    ):
        _, headers_b = admin_b
        name = f"Prefects {uuid.uuid4().hex[:6]}"
        made = client.post(
            "/security_groups/groups",
            json={"name": name, "app_name": "school", "permissions": ["read"]},
            headers=headers_b,
        )
        assert made.status_code == 201, made.text
        group_id = made.json()["id"]
        assert made.json()["built_in"] is False

        names_a = {
            g["name"]
            for g in client.get(
                "/security_groups/groups?size=100", headers=admin_auth_headers
            ).json()["items"]
        }
        assert name not in names_a
        # Another school may use the same name for its own group.
        same = client.post(
            "/security_groups/groups",
            json={"name": name, "app_name": "school", "permissions": ["read"]},
            headers=admin_auth_headers,
        )
        assert same.status_code == 201, same.text
        # ...but can't change B's, or hand it to its own people.
        resp = client.patch(
            f"/security_groups/groups/{group_id}",
            json={"permissions": ["read", "update"]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 404
        resp = client.patch(
            f"/users/add-to-groups/{user_a.id}",
            json={"group_ids": [group_id]},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 404
        client.delete(
            f"/security_groups/groups/{same.json()['id']}", headers=admin_auth_headers
        )

    def test_a_name_taken_by_a_built_in_group_is_refused(self, client, db, admin_b):
        _, headers_b = admin_b
        built_in = (
            db.query(SecurityGroup).filter(SecurityGroup.company_id.is_(None)).first()
        )
        resp = client.post(
            "/security_groups/groups",
            json={
                "name": built_in.name.upper(),
                "app_name": built_in.app_name,
                "permissions": ["read"],
            },
            headers=headers_b,
        )
        assert resp.status_code == 400


class TestNewCompanyIsSetUp:
    def test_create_company_seeds_every_module(self, db):
        from api.v1.accounting.models import Account, Journal
        from api.v1.company.services import create_company
        from api.v1.inventory.models import StockWarehouse
        from api.v1.payroll.models import PaySettings
        from api.v1.sequences.models import Sequence

        company = create_company(db, f"New School {uuid.uuid4().hex[:6]}")
        try:
            cid = company.id
            assert db.query(Sequence).filter(Sequence.company_id == cid).count() > 10
            assert db.query(Account).filter(Account.company_id == cid).count() > 10
            assert db.query(Journal).filter(Journal.company_id == cid).count() > 0
            assert (
                db.query(StockWarehouse)
                .filter(StockWarehouse.company_id == cid)
                .count()
                == 1
            )
            assert db.query(PaySettings).filter(PaySettings.company_id == cid).count()
            # Running it again adds nothing.
            before = db.query(Account).filter(Account.company_id == cid).count()
            from api.v1.company.services import seed_company

            seed_company(db, cid)
            assert db.query(Account).filter(Account.company_id == cid).count() == before
        finally:
            db.rollback()


class TestUploads:
    def _write(self, folder: str) -> str:
        from core.config import UPLOAD_DIR

        name = f"{uuid.uuid4().hex}.txt"
        path = os.path.join(UPLOAD_DIR, folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write("hello")
        return f"/uploads/{folder}/{name}"

    def test_public_folders_are_served(self, client):
        url = self._write("company/logos")
        assert client.get(url).status_code == 200

    @pytest.mark.parametrize("folder", ["attachments", "school/photos", "exports"])
    def test_other_folders_are_not(self, client, folder):
        url = self._write(folder)
        assert client.get(url).status_code == 404

    def test_no_way_out_of_a_public_folder(self, client):
        url = self._write("attachments")
        sneaky = url.replace("/uploads/", "/uploads/company/../")
        assert client.get(sneaky).status_code == 404
