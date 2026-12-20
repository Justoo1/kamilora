"""Phase 15b: the operator console's routes, the school's own view, and what
a switched-off school loses in public (emails, its website)."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import pytest
from fastapi import HTTPException

from api.v1.tenants import accounts
from api.v1.tenants.models import AccountState, TntAccount, TntEvent, TntPlan
from api.v1.tenants.notices import render
from core.email_settings import AUTH, PLATFORM, email_enabled
from core.validators import company_today

from .conftest import put_on


def _plan_json(**kw):
    body = {
        "code": f"T{uuid.uuid4().hex[:6]}",
        "name": f"Test plan {uuid.uuid4().hex[:6]}",
        "period_months": 12,
        "trial_days": 30,
        "base_price": "100.00",
        "per_student_price": "2.50",
        "max_students": 300,
    }
    body.update(kw)
    return body


class TestAccess:
    def test_only_operators(self, client, school_admin):
        _, headers = school_admin
        for path in (
            "/tenants/operator/schools",
            "/tenants/operator/plans",
            "/tenants/operator/settings",
        ):
            assert client.get(path, headers=headers).status_code == 403

    def test_school_view_is_for_its_administrators(self, client, db, school):
        from tests.helpers.users import bearer, create_verified_user

        user = create_verified_user(db, company_id=school.id)
        resp = client.get("/tenants/my", headers=bearer(user.email, user.id))
        assert resp.status_code == 403


class TestPlans:
    def test_create_list_update_delete(self, client, db, operator):
        _, headers = operator
        resp = client.post(
            "/tenants/operator/plans",
            json=_plan_json(apps=["School", "fees"]),
            headers=headers,
        )
        assert resp.status_code == 201, resp.text
        plan = resp.json()
        assert plan["code"] == plan["code"].upper()
        assert plan["apps"] == ["dashboard", "fees", "school", "settings"]
        assert plan["is_free"] is False

        listed = client.get(
            "/tenants/operator/plans", params={"q": plan["name"]}, headers=headers
        ).json()
        assert [p["id"] for p in listed["items"]] == [plan["id"]]

        again = client.post(
            "/tenants/operator/plans",
            json=_plan_json(code=plan["code"].lower()),
            headers=headers,
        )
        assert again.status_code == 422
        assert "already used" in again.text

        bad = client.post(
            "/tenants/operator/plans", json=_plan_json(period_months=5), headers=headers
        )
        assert bad.status_code == 422

        body = _plan_json(code=plan["code"], name=plan["name"], base_price="0")
        body["per_student_price"] = "0"
        updated = client.put(
            f"/tenants/operator/plans/{plan['id']}", json=body, headers=headers
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["is_free"] is True

        gone = client.delete(f"/tenants/operator/plans/{plan['id']}", headers=headers)
        assert gone.status_code == 204

    def test_a_plan_in_use_is_not_deleted(self, client, db, operator, school, plan):
        _, headers = operator
        put_on(db, school, plan)
        resp = client.post(
            "/tenants/operator/plans/bulk-delete",
            json={"ids": [str(plan.id)]},
            headers=headers,
        )
        assert resp.status_code == 200
        assert resp.json()["deleted"] == 0
        assert "plan of 1 school" in resp.json()["failed"][0]["reason"]
        assert db.get(TntPlan, plan.id) is not None


class TestSchools:
    def test_list_and_detail(self, client, db, operator, school, school_admin):
        _, headers = operator
        admin, _ = school_admin
        resp = client.get(
            "/tenants/operator/schools",
            params={"q": school.company_name},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        items = resp.json()["items"]
        assert [i["school_name"] for i in items] == [school.company_name]
        assert items[0]["staff"] == 1
        assert items[0]["state_label"] == "Active"

        detail = client.get(
            f"/tenants/operator/schools/{items[0]['id']}", headers=headers
        ).json()
        assert detail["admins"] == [admin.email]
        assert detail["usage"]["students"] == 0

    def test_state_change_with_hold(self, client, db, operator, school, school_admin):
        _, headers = operator
        _, school_headers = school_admin
        account = accounts.account_for(db, school.id)

        resp = client.post(
            f"/tenants/operator/schools/{account.id}/state",
            json={"state": "off", "reason": "Asked by the school", "hold": True},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["state"] == "off"
        assert resp.json()["held"] is True
        assert client.get("/company/apps", headers=school_headers).status_code == 403

        seen = client.get("/tenants/my", headers=school_headers).json()
        assert seen["state"] == "off"
        assert any("Asked by the school" in e["body"] for e in seen["events"])
        # The hold line is the operator's own.
        assert all(e["kind"] != "hold" for e in seen["events"])

        again = client.post(
            f"/tenants/operator/schools/{account.id}/state",
            json={"state": "off", "reason": "x", "hold": True},
            headers=headers,
        )
        assert again.status_code == 422

        closed = client.post(
            f"/tenants/operator/schools/{account.id}/state",
            json={"state": "closed", "reason": "x"},
            headers=headers,
        )
        assert closed.status_code == 422

    def test_giving_a_plan_starts_its_trial(self, client, db, operator, school, plan):
        _, headers = operator
        account = accounts.account_for(db, school.id)
        resp = client.post(
            f"/tenants/operator/schools/{account.id}/plan",
            json={"plan_id": str(plan.id), "reason": "Signed up by phone"},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["state"] == "trial"
        today = company_today(db, school.id)
        assert body["covered_until"] == (today + timedelta(days=30)).isoformat()

    def test_extending_brings_a_school_back(self, client, db, operator, school, plan):
        _, headers = operator
        today = company_today(db, school.id)
        account = put_on(
            db, school, plan, state=AccountState.read_only, covered_until=today
        )
        resp = client.post(
            f"/tenants/operator/schools/{account.id}/cover",
            json={"until": (today + timedelta(14)).isoformat(), "reason": "Goodwill"},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["state"] == "trial"

        past = client.post(
            f"/tenants/operator/schools/{account.id}/cover",
            json={"until": (today - timedelta(1)).isoformat(), "reason": "x"},
            headers=headers,
        )
        assert past.status_code == 422

    def test_settings(self, client, db, operator):
        _, headers = operator
        current = client.get("/tenants/operator/settings", headers=headers).json()
        body = {
            k: current[k]
            for k in (
                "billing_company_id",
                "signup_enabled",
                "default_plan_id",
                "grace_days",
                "read_only_days",
                "delete_after_days",
                "invoice_days_before",
            )
        }
        resp = client.put(
            "/tenants/operator/settings",
            json={**body, "delete_after_days": 10},
            headers=headers,
        )
        assert resp.status_code == 422
        resp = client.put("/tenants/operator/settings", json=body, headers=headers)
        assert resp.status_code == 200, resp.text


class TestSwitchedOffInPublic:
    def test_only_sign_in_and_platform_emails_go(self, db, school):
        put_on(db, school, state=AccountState.off)
        assert email_enabled(AUTH, school.id, db=db)
        assert email_enabled(PLATFORM, school.id, db=db)
        assert not email_enabled("composed", school.id, db=db)
        assert not email_enabled("fees_bills", school.id, db=db)

        put_on(db, school, state=AccountState.read_only)
        assert email_enabled("composed", school.id, db=db)

    def test_the_website_is_not_found(self, db, school):
        from api.v1.website.models import DomainKind, WebDomain, WebSite
        from api.v1.website.services.public import site_for_host

        host = f"t{uuid.uuid4().hex[:8]}.example.com"
        db.add(
            WebSite(
                company_id=school.id,
                name="Site",
                is_published=True,
                ping_token=secrets.token_hex(16),
            )
        )
        db.add(WebDomain(company_id=school.id, hostname=host, kind=DomainKind.custom))
        db.commit()
        try:
            put_on(db, school, state=AccountState.read_only)
            assert site_for_host(db, host).company_id == school.id
            put_on(db, school, state=AccountState.off)
            with pytest.raises(HTTPException) as caught:
                site_for_host(db, host)
            assert caught.value.status_code == 404
        finally:
            db.query(WebDomain).filter(WebDomain.company_id == school.id).delete()
            db.query(WebSite).filter(WebSite.company_id == school.id).delete()
            db.commit()


def test_notices_escape_the_school_name(db, school):
    account = TntAccount(school_id=school.id, school_name="<b>Bad</b> & Co")
    for kind, values in (
        ("trial_ends", {"days_left": 7}),
        ("read_only", {"was_trial": True}),
        ("off", {}),
    ):
        subject, body = render(kind, account, **values)
        assert "<b>Bad</b>" not in body
        assert "&lt;b&gt;Bad&lt;/b&gt;" in body
        assert subject


def test_events_record_who(db, school, operator, client, plan):
    user, headers = operator
    account = accounts.account_for(db, school.id)
    client.post(
        f"/tenants/operator/schools/{account.id}/plan",
        json={"plan_id": str(plan.id), "reason": "Upgrade"},
        headers=headers,
    )
    event = (
        db.query(TntEvent)
        .filter(TntEvent.account_id == account.id, TntEvent.kind == "plan")
        .one()
    )
    assert event.actor_id == user.id
    assert event.actor_name
