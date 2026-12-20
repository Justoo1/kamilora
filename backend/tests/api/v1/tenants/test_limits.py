"""Phase 15b: a plan's limits (students, staff, storage, apps)."""

from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from api.v1.tenants import limits
from api.v1.tenants.models import TntStorageObject
from core import storage
from core.apps import CORE_APPS

from .conftest import put_on


def _student(client, headers, name="Ama"):
    return client.post(
        "/school/students",
        json={"first_name": name, "last_name": "Mensah"},
        headers=headers,
    )


class TestStudents:
    def test_the_plan_caps_active_students(
        self, client, db, school, school_admin, plan
    ):
        _, headers = school_admin
        plan.max_students = 1
        db.commit()
        put_on(db, school, plan)

        assert _student(client, headers).status_code == 201
        resp = _student(client, headers, "Kofi")
        assert resp.status_code == 422
        assert resp.json()["code"] == "plan_limit"
        assert "allows 1 active students" in resp.json()["message"]

    def test_no_plan_no_limit(self, client, db, school, school_admin):
        _, headers = school_admin
        put_on(db, school, None)
        assert _student(client, headers).status_code == 201
        assert _student(client, headers, "Kofi").status_code == 201


class TestStaff:
    def test_the_plan_caps_staff_accounts(self, client, db, school, school_admin, plan):
        _, headers = school_admin
        plan.max_staff = 1  # the administrator already holds it
        db.commit()
        put_on(db, school, plan)

        resp = client.post(
            "/users/",
            json={"email": f"t_{uuid.uuid4().hex[:8]}@test.com", "full_name": "T"},
            headers=headers,
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["code"] == "plan_limit"

    def test_counts_leave_out_family_and_support_accounts(
        self, db, school, school_admin
    ):
        from tests.helpers.users import create_verified_user

        create_verified_user(db, company_id=school.id, portal_kind="guardian")
        create_verified_user(db, company_id=school.id, is_support=True)
        assert limits.count_staff(db, school.id) == 1


class TestStorage:
    def test_files_are_counted_and_uncounted(self, db, school):
        backend, key = storage.store_bytes(
            b"x" * 1000,
            subdir=f"tests/{uuid.uuid4().hex}",
            filename="a.txt",
            mime_type="text/plain",
            company_id=school.id,
        )
        assert limits.storage_bytes(db, school.id) == 1000
        storage.delete_stored(backend, key)
        db.expire_all()
        assert limits.storage_bytes(db, school.id) == 0
        assert (
            db.query(TntStorageObject).filter(TntStorageObject.key == key).first()
            is None
        )

    def test_a_file_that_does_not_fit_is_refused(self, db, school, plan):
        plan.max_storage_mb = 0
        db.commit()
        put_on(db, school, plan)
        with pytest.raises(HTTPException) as caught:
            storage.store_bytes(
                b"x",
                subdir=f"tests/{uuid.uuid4().hex}",
                filename="a.txt",
                mime_type="text/plain",
                company_id=school.id,
            )
        assert caught.value.detail["code"] == "plan_limit"
        assert limits.storage_bytes(db, school.id) == 0


class TestApps:
    def test_the_plan_narrows_the_apps(self, client, db, school, school_admin, plan):
        _, headers = school_admin
        plan.apps = ["school", "attendance"]
        db.commit()
        put_on(db, school, plan)

        enabled = set(client.get("/users/me", headers=headers).json()["enabled_apps"])
        assert {"school", "attendance", *CORE_APPS} >= enabled
        assert "school" in enabled
        assert "fees" not in enabled

        page = client.get("/company/apps", headers=headers).json()
        assert page["plan_limits_apps"] is True
        assert "fees" not in page["offered_apps"]

    def test_the_school_choice_still_narrows_within_the_plan(
        self, client, db, school, school_admin, plan
    ):
        _, headers = school_admin
        plan.apps = ["school", "attendance"]
        school.installed_apps = ["school", "fees"]
        db.commit()
        put_on(db, school, plan)

        enabled = set(client.get("/users/me", headers=headers).json()["enabled_apps"])
        assert "school" in enabled
        assert "attendance" not in enabled
        assert "fees" not in enabled
