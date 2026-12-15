"""Website test tenants, role users and a site.

Every test gets its own company. Every role is a real security-group user,
never an admin (who bypasses every check and so proves nothing). The site
answers on ``<random>.example.test``; the public routes are called with
that hostname in ``X-Site-Host``, the way the site's own server calls them.
"""

import io
import uuid

import pytest
from PIL import Image

from tests.helpers.users import bearer_for_email, create_verified_user

W = "/website"


@pytest.fixture
def company(db):
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    row = Company(
        id=uuid.uuid4(),
        company_name=f"Hilltop {uuid.uuid4().hex[:6]}",
        timezone="Africa/Accra",
        default_currency="GHS",
        email="office@hilltop.example",
        phone="+233 20 000 0000",
        city="Accra",
        primary_color="#0f766e",
    )
    db.add(row)
    db.flush()
    seed_sequences_for_company(db, row.id)
    db.commit()
    db.refresh(row)
    return row


def make_user(db, company, group: str | None):
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    email = f"web_{uuid.uuid4().hex[:8]}@test.com"
    user = create_verified_user(db, email=email, company_id=company.id)
    if group is not None:
        row = (
            db.query(SecurityGroup)
            .filter(SecurityGroup.app_name == "website", SecurityGroup.name == group)
            .first()
        )
        assert row is not None, f"(website, {group}) should be synced at startup"
        db.add(UserGroup(user_id=user.id, group_id=row.id, company_id=company.id))
    db.commit()
    return {"headers": bearer_for_email(email), "id": str(user.id)}


@pytest.fixture
def manager(db, company):
    return make_user(db, company, "Website Manager")


@pytest.fixture
def editor(db, company):
    return make_user(db, company, "Website User")


@pytest.fixture
def viewer(db, company):
    return make_user(db, company, "Website Viewer")


@pytest.fixture
def outsider(db, company):
    """Same tenant, no website group."""
    return make_user(db, company, None)


# ── API shortcuts ─────────────────────────────────────────────────────────────


def post(client, headers, path, body=None, status=(200, 201)):
    r = client.post(
        f"{W}{path}", headers=headers, json=body if body is not None else {}
    )
    expected = status if isinstance(status, tuple) else (status,)
    assert r.status_code in expected, r.text
    return r.json() if r.content else None


def get(client, headers, path, status=200, **params):
    """GET a builder route. A whole-number ``status`` is the answer expected;
    anything else is the list's own ``status`` filter."""
    if not isinstance(status, int):
        params["status"], status = status, 200
    r = client.get(f"{W}{path}", headers=headers, params=params or None)
    assert r.status_code == status, r.text
    return r.json()


def patch(client, headers, path, body, status=200):
    r = client.patch(f"{W}{path}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


def put(client, headers, path, body, status=200):
    r = client.put(f"{W}{path}", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


def delete(client, headers, path, status=204):
    r = client.delete(f"{W}{path}", headers=headers)
    assert r.status_code == status, r.text
    return r.json() if r.content else None


def message(body) -> str:
    """The words of an error response, whichever shape it came in."""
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


def block(kind: str, **fields) -> dict:
    return {"id": uuid.uuid4().hex[:12], "type": kind, **fields}


def png(width=1200, height=800, colour=(20, 120, 110)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, format="PNG")
    return buf.getvalue()


def upload(
    client, headers, data: bytes | None = None, name="photo.png", status=201, **form
):
    r = client.post(
        f"{W}/media",
        headers=headers,
        files={"file": (name, data if data is not None else png(), "image/png")},
        data=form or None,
    )
    assert r.status_code == status, r.text
    return r.json()


# ── A site ────────────────────────────────────────────────────────────────────


@pytest.fixture
def site(client, manager):
    """A site with its starter pages, not yet switched on, with one address."""
    made = post(client, manager["headers"], "/site", {})
    host = f"{uuid.uuid4().hex[:10]}.example.test"
    post(client, manager["headers"], "/domains", {"kind": "custom", "value": host})
    return {**made, "host": host}


@pytest.fixture
def bare_site(client, manager):
    """A site with no pages at all."""
    made = post(client, manager["headers"], "/site", {"with_starter_pages": False})
    host = f"{uuid.uuid4().hex[:10]}.example.test"
    post(client, manager["headers"], "/domains", {"kind": "custom", "value": host})
    return {**made, "host": host}


def pages_by_slug(client, headers) -> dict:
    return {p["slug"]: p for p in get(client, headers, "/pages", size=100)["items"]}


@pytest.fixture
def live_site(client, manager, site):
    """The starter site with every page published and the site switched on."""
    h = manager["headers"]
    for page in pages_by_slug(client, h).values():
        post(client, h, f"/pages/{page['id']}/publish")
    post(client, h, "/site/publish", {"is_published": True})
    return site


def public(client, host, route, status=200, **params):
    r = client.get(
        f"{W}/public{route}", headers={"X-Site-Host": host}, params=params or None
    )
    assert r.status_code == status, r.text
    return r.json()
