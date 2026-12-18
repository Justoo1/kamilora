"""Admissions test tenants: a school with a year, levels and classes, a live
public site, and one real security-group user per role (never an admin,
who bypasses every check and so proves nothing).
"""

import io
import json
import time
import uuid
from datetime import date, timedelta
from unittest.mock import patch as mock_patch

import pytest
from PIL import Image

from tests.helpers.users import bearer_for_email, create_verified_user


@pytest.fixture(autouse=True)
def no_site_port(monkeypatch):
    """Emailed site links are compared without a port; a developer's .env
    may set SITE_PORT for their own stack (the dev frontend's 3100)."""
    from core.config import config

    monkeypatch.setattr(config, "SITE_PORT", "")

A = "/admissions"
TODAY = date.today()


@pytest.fixture
def company(db):
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    row = Company(
        id=uuid.uuid4(),
        company_name=f"Hilltop {uuid.uuid4().hex[:6]}",
        timezone="UTC",
        default_currency="GHS",
    )
    db.add(row)
    db.flush()
    seed_sequences_for_company(db, row.id)
    db.commit()
    db.refresh(row)
    return row


def make_user(db, company, *groups: tuple[str, str]):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"adm_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    for app, name in groups:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == app, SecurityGroup.name == name)
            .first()
        )
        assert row is not None, f"({app}, {name}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id)}


@pytest.fixture
def manager(db, company):
    return make_user(db, company, ("admissions", "Admissions Manager"))


@pytest.fixture
def officer(db, company):
    return make_user(db, company, ("admissions", "Admissions User"))


@pytest.fixture
def viewer(db, company):
    return make_user(db, company, ("admissions", "Admissions Viewer"))


@pytest.fixture
def outsider(db, company):
    return make_user(db, company)


@pytest.fixture
def head(db, company):
    """Runs School and the website: sets the school up, reads students."""
    return make_user(
        db, company, ("school", "School Manager"), ("website", "Website Manager")
    )


@pytest.fixture
def sent():
    from api.v1.admissions.services import notices

    with mock_patch.object(notices.send_email_task, "delay") as delay:
        yield delay


# ── API shortcuts ─────────────────────────────────────────────────────────────


def call(client, method, headers, path, status, **kwargs):
    r = client.request(method, path, headers=headers, **kwargs)
    expected = status if isinstance(status, tuple) else (status,)
    assert r.status_code in expected, r.text
    return r.json() if r.content else None


def post(client, headers, path, body=None, status=(200, 201)):
    return call(client, "POST", headers, f"{A}{path}", status, json=body or {})


def get(client, headers, path, status=200, **params):
    """A whole-number ``status`` is the answer expected; anything else is
    the list's own ``status`` filter."""
    if not isinstance(status, int):
        params["status"], status = status, 200
    return call(client, "GET", headers, f"{A}{path}", status, params=params or None)


def patch(client, headers, path, body, status=200):
    return call(client, "PATCH", headers, f"{A}{path}", status, json=body)


def put(client, headers, path, body, status=200):
    return call(client, "PUT", headers, f"{A}{path}", status, json=body)


def delete(client, headers, path, status=204):
    return call(client, "DELETE", headers, f"{A}{path}", status)


def fields(body) -> dict:
    for holder in (body.get("details"), body.get("detail"), body):
        if isinstance(holder, dict) and isinstance(holder.get("fields"), dict):
            return holder["fields"]
    raise AssertionError(f"no field errors in {body}")


def message(body) -> str:
    if isinstance(body, dict):
        detail = body.get("detail", body)
        if isinstance(detail, dict):
            return " ".join(
                [
                    str(detail.get("message", "")),
                    *map(str, (detail.get("fields") or {}).values()),
                ]
            )
        return " ".join(
            str(v) for v in (body.get("message"), detail, body.get("details")) if v
        )
    return str(body)


def thread(client, headers, res_model, res_id) -> str:
    r = client.get(f"/chatter/{res_model}/{res_id}/messages", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["items"] if isinstance(body, dict) and "items" in body else body
    return "\n".join(m.get("body") or "" for m in items)


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), (20, 120, 110)).save(buf, format="PNG")
    return buf.getvalue()


# ── The school ────────────────────────────────────────────────────────────────


@pytest.fixture
def school(client, head):
    """A current year around today, two grade levels and a class in each."""
    h = head["headers"]

    def make(path, body):
        return call(client, "POST", h, f"/school{path}", 201, json=body)

    year = make(
        "/academic-years",
        {
            "name": "This year",
            "start_date": (TODAY - timedelta(days=100)).isoformat(),
            "end_date": (TODAY + timedelta(days=200)).isoformat(),
            "is_current": True,
            "terms": [],
        },
    )
    p1 = make("/grade-levels", {"name": "Primary 1", "sequence": 10})
    p2 = make("/grade-levels", {"name": "Primary 2", "sequence": 20})

    def klass(name, level, **extra):
        return make(
            "/classes",
            {
                "name": name,
                "academic_year_id": year["id"],
                "grade_level_id": level["id"],
                **extra,
            },
        )

    return {
        "year": year,
        "p1": p1,
        "p2": p2,
        "p1a": klass("Primary 1A", p1, capacity=1),
        "p2a": klass("Primary 2A", p2),
    }


@pytest.fixture
def host(client, head):
    """A switched-on site; the hostname the public routes are called with."""
    h = head["headers"]
    call(client, "POST", h, "/website/site", (200, 201), json={})
    name = f"{uuid.uuid4().hex[:10]}.example.test"
    call(
        client,
        "POST",
        h,
        "/website/domains",
        (200, 201),
        json={"kind": "custom", "value": name},
    )
    pages = call(client, "GET", h, "/website/pages", 200, params={"size": 100})
    for page in pages["items"]:
        call(client, "POST", h, f"/website/pages/{page['id']}/publish", (200, 201))
    call(
        client,
        "POST",
        h,
        "/website/site/publish",
        (200, 201),
        json={"is_published": True},
    )
    return name


DOCUMENTS = [
    {"label": "Birth certificate", "required": True},
    {"label": "Last school report"},
]


@pytest.fixture
def open_form(client, manager, school):
    """Applications open for Primary 1 only, one document required."""
    return put(
        client,
        manager["headers"],
        "/settings",
        {
            "is_open": True,
            "intake_label": "2027/28",
            "academic_year_id": school["year"]["id"],
            "grade_level_ids": [school["p1"]["id"]],
            "instructions": "Bring the original birth certificate to the interview.",
            "documents": DOCUMENTS,
            "notify_emails": ["Office@Hilltop.example"],
        },
    )


def child(school, **overrides) -> dict:
    """An application as the office would type it."""
    body = {
        "grade_level_id": school["p1"]["id"],
        "first_name": "Kofi",
        "last_name": f"Owusu{uuid.uuid4().hex[:5]}",
        "gender": "male",
        "date_of_birth": "2020-03-14",
        "previous_school": "Little Stars Nursery",
        "address": "12 Ring Road",
        "city": "Accra",
        "guardians": [
            {
                "name": "Ama Owusu",
                "relationship": "mother",
                "phone": "+233 20 111 2222",
                "email": f"ama.{uuid.uuid4().hex[:6]}@example.org",
            }
        ],
    }
    body.update(overrides)
    return body


def new_application(client, headers, school, **overrides) -> dict:
    return post(client, headers, "/applications", child(school, **overrides), 201)


def move(client, headers, app_id, to, note=None, status=200):
    body = {"status": to, **({"note": note} if note else {})}
    return post(client, headers, f"/applications/{app_id}/status", body, status)


def public_info(client, host, status=200):
    return call(client, "GET", {"X-Site-Host": host}, f"{A}/public/info", status)


def apply(client, host, school, *, status=200, files=None, token=None, **overrides):
    """Send the public form. The token says it was opened a minute ago."""
    from api.v1.website import spam
    from api.v1.website.models import WebDomain

    body = child(school)
    body.update(declaration_accepted=True, declared_by="Ama Owusu")
    body.update(overrides)
    if token is None:
        from core.db import SessionLocal

        with SessionLocal() as session:
            company_id = (
                session.query(WebDomain.company_id)
                .filter(WebDomain.hostname == host)
                .scalar()
            )
        token = spam.issue_token(f"admissions:{company_id}", at=time.time() - 60)
    body["token"] = token
    if files is None:
        files = {"doc_birth_certificate": ("birth.png", png(), "image/png")}
    r = client.post(
        f"{A}/public/apply",
        headers={"X-Site-Host": host},
        data={"payload": json.dumps(body)},
        files=files or None,
    )
    assert r.status_code == status, r.text
    return r.json()
