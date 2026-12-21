"""Phase 15e: support access, a school's export, closing and deleting it."""

from __future__ import annotations

import csv
import io
import uuid
import zipfile
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from api.v1.company.models import Company
from api.v1.company.services import create_company
from api.v1.sequences.seed import seed_sequences_for_company
from api.v1.tenants import accounts, school_data, support
from api.v1.tenants.models import (
    AccountState,
    ExportState,
    TntAccount,
    TntEvent,
    TntExport,
    TntStorageObject,
)
from api.v1.users.models import User
from core import storage
from tests.helpers.users import TEST_PASSWORD, bearer, create_verified_user

from .conftest import put_on


def _events(db, account, kind=None):
    query = db.query(TntEvent).filter(TntEvent.account_id == account.id)
    if kind:
        query = query.filter(TntEvent.kind == kind)
    return query.all()


def _student(client, headers, name="Ama"):
    r = client.post(
        "/school/students",
        json={"first_name": name, "last_name": "Mensah"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()


# ── Support access ────────────────────────────────────────────────────────────


class TestSupport:
    def _open(self, client, account, operator_headers):
        r = client.post(
            f"/tenants/operator/schools/{account.id}/support-session",
            headers=operator_headers,
        )
        return r

    def test_closed_until_the_school_turns_it_on(
        self, client, db, school, school_admin, operator
    ):
        _, admin_h = school_admin
        _, op_h = operator
        account = put_on(db, school)
        r = self._open(client, account, op_h)
        assert r.status_code == 409
        assert "Settings → Subscription" in r.json()["message"]

        r = client.post("/tenants/my/support", headers=admin_h)
        assert r.status_code == 200, r.text
        assert r.json()["support_until"] is not None
        r = self._open(client, account, op_h)
        assert r.status_code == 200, r.text
        assert r.json()["ticket"]

        visits = _events(db, account, "support_visit")
        assert len(visits) == 1 and visits[0].visible_to_school

    def test_a_support_session_reads_as_the_school_and_changes_nothing(
        self, client, db, school, school_admin, operator
    ):
        _, admin_h = school_admin
        _, op_h = operator
        account = put_on(db, school)
        _student(client, admin_h)
        client.post("/tenants/my/support", headers=admin_h)
        ticket = self._open(client, account, op_h).json()["ticket"]
        h = {**op_h, support.HEADER: ticket}

        me = client.get("/users/me", headers=h)
        assert me.status_code == 200, me.text
        assert me.json()["company_id"] == str(school.id)
        assert me.json()["school"]["support_session"] is True
        listed = client.get("/school/students", headers=h)
        assert listed.status_code == 200, listed.text
        assert listed.json()["total"] == 1

        r = client.post(
            "/school/students",
            json={"first_name": "Kofi", "last_name": "Mensah"},
            headers=h,
        )
        assert r.status_code == 403
        assert r.json()["code"] == "support_read_only"
        # Nor may it turn its own access back on, or export.
        assert client.post("/tenants/my/support", headers=h).status_code == 403

        # The operator's own requests (no ticket) are still the operator's.
        assert client.get("/tenants/operator/schools", headers=op_h).status_code == 200

        # The school turns it off: the session ends at once.
        client.delete("/tenants/my/support", headers=admin_h)
        accounts.forget(school.id)
        r = client.get("/school/students", headers=h)
        assert r.status_code == 403
        assert r.json()["code"] == "support_ended"

    def test_a_ticket_is_only_good_with_the_operators_own_sign_in(
        self, client, db, school, school_admin, operator
    ):
        _, admin_h = school_admin
        _, op_h = operator
        account = put_on(db, school)
        client.post("/tenants/my/support", headers=admin_h)
        ticket = self._open(client, account, op_h).json()["ticket"]

        other = create_verified_user(db, is_admin=True)
        r = client.get(
            "/users/me",
            headers={**bearer(other.email, other.id), support.HEADER: ticket},
        )
        assert r.status_code == 403
        assert r.json()["code"] == "support_ended"
        r = client.get("/users/me", headers={**op_h, support.HEADER: "not-a-ticket"})
        assert r.status_code == 403

    def test_the_support_account_is_hidden_and_cannot_sign_in(
        self, client, db, school, school_admin, operator
    ):
        _, admin_h = school_admin
        _, op_h = operator
        account = put_on(db, school)
        client.post("/tenants/my/support", headers=admin_h)
        self._open(client, account, op_h)
        hidden = (
            db.query(User)
            .filter(User.company_id == school.id, User.is_support.is_(True))
            .one()
        )
        assert hidden.is_admin
        listed = client.get("/users/", headers=admin_h).json()
        rows = listed if isinstance(listed, list) else listed.get("items", [])
        assert hidden.email not in [u["email"] for u in rows]
        r = client.post(
            "/auth/token",
            data={"username": hidden.email, "password": TEST_PASSWORD},
        )
        assert r.status_code == 400

    def test_a_staff_member_cannot_turn_it_on(self, client, db, school):
        put_on(db, school)
        staff = create_verified_user(db, company_id=school.id)
        r = client.post("/tenants/my/support", headers=bearer(staff.email, staff.id))
        assert r.status_code == 403


# ── Export ────────────────────────────────────────────────────────────────────


def _read_zip(client, url, headers):
    r = client.get(url, headers=headers)
    assert r.status_code == 200, r.text
    return zipfile.ZipFile(io.BytesIO(r.content))


def _csv(zf, table):
    with zf.open(f"data/{table}.csv") as handle:
        return list(csv.DictReader(io.TextIOWrapper(handle, encoding="utf-8")))


class TestExport:
    def test_the_school_exports_its_rows_and_files_without_secrets(
        self, client, db, school, school_admin
    ):
        admin, admin_h = school_admin
        put_on(db, school)
        _student(client, admin_h, "Abena")
        backend, key = storage.store_bytes(
            b"hello",
            subdir="tests",
            filename=f"{uuid.uuid4().hex}.txt",
            mime_type="text/plain",
            company_id=school.id,
        )
        # Another school's student is never in this export.
        other = Company(company_name=f"Other {uuid.uuid4().hex[:6]}")
        db.add(other)
        db.commit()
        seed_sequences_for_company(db, other.id)
        db.commit()
        other_admin = create_verified_user(db, company_id=other.id, is_admin=True)
        _student(client, bearer(other_admin.email, other_admin.id), "Elsewhere")

        try:
            r = client.post("/tenants/my/exports", headers=admin_h)
            assert r.status_code == 200, r.text
            [export] = r.json()["exports"]
            assert export["state"] == "ready" and export["can_download"]

            zf = _read_zip(
                client, f"/tenants/my/exports/{export['id']}/download", admin_h
            )
            users = _csv(zf, "users")
            assert admin.email in [u["email"] for u in users]
            assert "password" not in users[0] and "secret" not in users[0]
            names = [s["first_name"] for s in _csv(zf, "sch_students")]
            assert names == ["Abena"]
            assert zf.read(f"files/{key}") == b"hello"
            assert "README.txt" in zf.namelist()
            # The profile, saved without a company, comes with its user.
            assert admin.id.hex in "".join(
                p["user_id"].replace("-", "") for p in _csv(zf, "user_profiles")
            )

            # Another school can't download it.
            r = client.get(
                f"/tenants/my/exports/{export['id']}/download",
                headers=bearer(other_admin.email, other_admin.id),
            )
            assert r.status_code == 404
        finally:
            storage.delete_stored(backend, key)
            db.rollback()
            db.query(User).filter(User.company_id == other.id).update(
                {User.company_id: None}
            )
            db.commit()

    def test_one_export_at_a_time_and_expired_ones_go(
        self, client, db, school, school_admin, monkeypatch
    ):
        _, admin_h = school_admin
        account = put_on(db, school)
        monkeypatch.setattr("app.tasks.tenants.export_school.delay", lambda *_: None)
        assert client.post("/tenants/my/exports", headers=admin_h).status_code == 200
        r = client.post("/tenants/my/exports", headers=admin_h)
        assert r.status_code == 409
        # Done and seven days on: the file goes, the row stays as history.
        row = db.query(TntExport).filter(TntExport.school_id == school.id).one()
        from api.v1.tenants import export

        export.write(db, row.id)
        db.refresh(row)
        assert row.state == ExportState.ready
        row.expires_at = accounts.now() - timedelta(minutes=1)
        db.commit()
        assert export.drop_expired(db) >= 1
        db.refresh(row)
        assert row.key is None
        body = client.get("/tenants/my", headers=admin_h).json()
        assert body["exports"][0]["state"] == "expired"
        assert not body["exports"][0]["can_download"]
        assert account.id

    def test_an_export_that_never_ran_does_not_block_the_next(
        self, client, db, school, school_admin, monkeypatch
    ):
        """A lost task message (a worker restarted without the task) leaves
        an export queued for good; after an hour it is failed, so the school
        can ask again. The hourly run does the same for every school."""
        _, admin_h = school_admin
        put_on(db, school)
        monkeypatch.setattr("app.tasks.tenants.export_school.delay", lambda *_: None)
        assert client.post("/tenants/my/exports", headers=admin_h).status_code == 200
        lost = db.query(TntExport).filter(TntExport.school_id == school.id).one()
        lost_id = lost.id
        lost.created_at = accounts.now() - timedelta(hours=2)
        db.commit()

        r = client.post("/tenants/my/exports", headers=admin_h)
        assert r.status_code == 200, r.text
        states = {e["id"]: e["state"] for e in r.json()["exports"]}
        assert states.pop(str(lost_id)) == "failed"
        assert list(states.values()) == ["queued"]

        # One running for longer than RUNNING_HOURS lost its worker.
        from api.v1.tenants import export

        running = (
            db.query(TntExport)
            .filter(
                TntExport.school_id == school.id,
                TntExport.state == ExportState.queued,
            )
            .one()
        )
        running.state = ExportState.running
        db.commit()
        db.execute(
            TntExport.__table__.update()
            .where(TntExport.id == running.id)
            .values(updated_at=accounts.now() - timedelta(hours=7))
        )
        db.commit()
        assert export.give_up_stale(db) >= 1
        db.refresh(running)
        assert running.state == ExportState.failed and running.error

    def test_a_switched_off_school_can_still_export(
        self, client, db, school, school_admin
    ):
        _, admin_h = school_admin
        put_on(db, school, state=AccountState.off)
        assert client.get("/school/students", headers=admin_h).status_code == 403
        assert client.post("/tenants/my/exports", headers=admin_h).status_code == 200


# ── Closing and deleting ──────────────────────────────────────────────────────


class TestClosing:
    def test_close_reopen(self, client, db, school, school_admin, operator):
        _, admin_h = school_admin
        _, op_h = operator
        account = put_on(db, school)
        r = client.post(
            f"/tenants/operator/schools/{account.id}/close",
            json={"reason": "Asked to leave"},
            headers=op_h,
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["state"] == "closed" and body["delete_after"]
        assert client.get("/school/students", headers=admin_h).status_code == 403
        my = client.get("/tenants/my", headers=admin_h)
        assert (
            my.status_code == 200 and my.json()["delete_after"] == body["delete_after"]
        )

        r = client.post(
            f"/tenants/operator/schools/{account.id}/reopen",
            json={"reason": "Came back"},
            headers=op_h,
        )
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "active" and r.json()["delete_after"] is None
        assert client.get("/school/students", headers=admin_h).status_code == 200

    def test_delete_waits_for_the_date_and_the_name(
        self, client, db, school, operator, monkeypatch
    ):
        _, op_h = operator
        account = put_on(db, school)
        client.post(
            f"/tenants/operator/schools/{account.id}/close",
            json={"reason": "Left"},
            headers=op_h,
        )
        url = f"/tenants/operator/schools/{account.id}/delete"
        r = client.post(url, json={"name": school.company_name}, headers=op_h)
        assert r.status_code == 409
        db.refresh(account)
        account.delete_after = accounts.today_for(db, school.id)
        db.commit()
        r = client.post(url, json={"name": "Some other school"}, headers=op_h)
        assert r.status_code == 422
        assert "name" in r.json()["details"]["fields"]
        calls = []
        monkeypatch.setattr(
            "app.tasks.tenants.delete_school.delay", lambda *a: calls.append(a)
        )
        r = client.post(
            url, json={"name": f"  {school.company_name.upper()} "}, headers=op_h
        )
        assert r.status_code == 202, r.text
        assert calls == [(str(account.id), str(operator[0].id))]

    def test_the_billing_company_is_never_closed(self, client, db, school, operator):
        _, op_h = operator
        settings = accounts.get_settings(db)
        before = settings.billing_company_id
        settings.billing_company_id = school.id
        db.commit()
        try:
            account = put_on(db, school)
            r = client.post(
                f"/tenants/operator/schools/{account.id}/close",
                json={"reason": "No"},
                headers=op_h,
            )
            assert r.status_code == 409
            assert "billing company" in r.json()["message"]
        finally:
            settings = accounts.get_settings(db)
            settings.billing_company_id = before
            db.commit()


def _counts(db, school_id) -> dict[str, int]:
    out = {}
    for table in school_data.plan().tables:
        n = db.execute(
            select(func.count())
            .select_from(table)
            .where(school_data.belongs(table, school_id))
        ).scalar()
        if n:
            out[table.name] = n
    return out


def _build(client, db, name):
    """A school with the seeds of every app, an administrator, staff,
    students, a contact, a stored file and support access used once."""
    company = create_company(db, f"{name} {uuid.uuid4().hex[:6]}")
    admin = create_verified_user(db, company_id=company.id, is_admin=True)
    h = bearer(admin.email, admin.id)
    _student(client, h, "Ama")
    _student(client, h, "Kofi")
    r = client.post(
        "/users/",
        json={"email": f"t_{uuid.uuid4().hex[:8]}@test.com", "full_name": "Teacher"},
        headers=h,
    )
    assert r.status_code in (200, 201), r.text
    r = client.post(
        "/partners/", json={"name": f"Supplier {name}", "is_company": True}, headers=h
    )
    assert r.status_code in (200, 201), r.text
    storage.store_bytes(
        b"photo",
        subdir="tests",
        filename=f"{uuid.uuid4().hex}.bin",
        mime_type="application/octet-stream",
        company_id=company.id,
    )
    account = accounts.account_for(db, company.id)
    support.allow(db, account, actor_id=admin.id)
    support.support_user(db, account)
    return company, account


def test_deleting_a_school_takes_all_of_it_and_nothing_else(client, db, operator):
    keep, _ = _build(client, db, "Keep")
    gone, account = _build(client, db, "Gone")
    keep_id, gone_id, account_id = keep.id, gone.id, account.id
    keep_before = _counts(db, keep_id)
    gone_before = _counts(db, gone_id)
    assert gone_before.get("users", 0) >= 3  # admin, teacher, support
    assert gone_before.get("sch_students") == 2
    assert gone_before.get("user_profiles", 0) >= 3
    files = [
        (o.backend, o.key)
        for o in db.query(TntStorageObject).filter(
            TntStorageObject.school_id == gone_id
        )
    ]
    assert files

    from api.v1.tenants import closing

    operator_id = operator[0].id
    closing.close(db, account, reason="Left", actor_id=operator_id)
    assert closing.delete_school(db, account_id, operator_id) is True

    db.expunge_all()
    assert db.query(Company).filter(Company.id == gone_id).first() is None
    assert _counts(db, gone_id) == {}
    assert _counts(db, keep_id) == keep_before
    account = db.get(TntAccount, account_id)
    assert account.deleted_at is not None and account.school_id is None
    assert account.school_name.startswith("Gone")
    assert any(e.kind == "deleted" for e in _events(db, account))
    for backend, key in files:
        with pytest.raises(FileNotFoundError):
            storage.open_stored(backend, key)
