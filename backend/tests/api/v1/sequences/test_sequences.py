"""Sequence Numbers: every read and write is scoped to the caller's own
company.

The admin screen used to call `GET /sequences` with no company filter at
all, so every tenant's rows came back interleaved — looking like duplicates
once two or more companies existed in the same database. These tests pin
the actual fix: the endpoint reads the caller's company from their own
session, not from a client-suppliable parameter, the same way every other
tenant-scoped endpoint in this app does.
"""

from __future__ import annotations

import uuid

import pytest

from core.security import generate_otp


@pytest.fixture
def other_company(db):
    """A second tenant, distinct from `seeded_company` — matched by name so
    parallel xdist workers do not collide, the same reasoning
    `seeded_company` itself documents."""
    from api.v1.company.models import Company
    from api.v1.sequences.seed import seed_sequences_for_company

    existing = (
        db.query(Company)
        .filter(Company.company_name == "Sequences Other Tenant")
        .first()
    )
    if existing:
        return existing

    company = Company(id=uuid.uuid4(), company_name="Sequences Other Tenant")
    db.add(company)
    db.commit()
    db.refresh(company)
    seed_sequences_for_company(db, company.id)
    db.commit()
    return company


def _admin_headers_for(client, db, company):
    """A fresh `is_admin=True` user belonging to `company` — the same shape
    as the root `admin_auth_headers` fixture, parametrised by company so a
    test can hold one admin per tenant side of a cross-tenant check."""
    from api.v1.users.models import User

    email = f"seq_admin_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.is_admin = True
    user.company_id = company.id
    db.commit()

    response = client.post(
        "/auth/token", data={"username": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _create(client, headers, **overrides):
    payload = {
        "name": f"Probe {uuid.uuid4().hex[:8]}",
        "code": None,
        "implementation": "no_gap",
        "prefix": "PROBE-",
        "suffix": "",
        "number_next": 1,
        "padding": 4,
        **overrides,
    }
    response = client.post("/sequences/", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_list_is_scoped_to_the_callers_own_company(
    client, db, admin_auth_headers, seeded_company, other_company
):
    """The literal bug report: before this fix, every tenant's rows came
    back from one call, looking like duplicates once more than one company
    existed."""
    other_headers = _admin_headers_for(client, db, other_company)

    mine = _create(client, admin_auth_headers, name="Mine Only")
    theirs = _create(client, other_headers, name="Theirs Only")

    my_list = client.get("/sequences/", headers=admin_auth_headers).json()
    their_list = client.get("/sequences/", headers=other_headers).json()

    my_ids = {s["id"] for s in my_list}
    their_ids = {s["id"] for s in their_list}

    assert mine["id"] in my_ids
    assert mine["id"] not in their_ids
    assert theirs["id"] in their_ids
    assert theirs["id"] not in my_ids


def test_create_ignores_a_client_supplied_company_id(
    client, db, admin_auth_headers, seeded_company, other_company
):
    """A payload naming another tenant's `company_id` must not plant a row
    there — the server stamps the caller's own company regardless of what
    the body asked for."""
    created = _create(
        client, admin_auth_headers, name="Spoofed", company_id=str(other_company.id)
    )
    assert created["company_id"] == str(seeded_company.id)

    other_headers = _admin_headers_for(client, db, other_company)
    their_ids = {
        s["id"] for s in client.get("/sequences/", headers=other_headers).json()
    }
    assert created["id"] not in their_ids


def test_a_sequence_from_another_company_404s_everywhere(
    client, db, admin_auth_headers, seeded_company, other_company
):
    """Get, update, delete and draw all refuse a sequence belonging to a
    different, specific company — 404, not 403, so a guessed id never
    confirms another tenant's row exists."""
    mine = _create(client, admin_auth_headers, name="Mine To Protect")
    other_headers = _admin_headers_for(client, db, other_company)

    assert (
        client.get(f"/sequences/{mine['id']}", headers=other_headers).status_code == 404
    )
    assert (
        client.patch(
            f"/sequences/{mine['id']}",
            headers=other_headers,
            json={"prefix": "HACKED-"},
        ).status_code
        == 404
    )
    assert (
        client.get(f"/sequences/{mine['id']}/next", headers=other_headers).status_code
        == 404
    )
    assert (
        client.delete(f"/sequences/{mine['id']}", headers=other_headers).status_code
        == 404
    )

    # Untouched: the hostile patch/delete attempts above did not land.
    still_mine = client.get(f"/sequences/{mine['id']}", headers=admin_auth_headers)
    assert still_mine.status_code == 200, still_mine.text
    assert still_mine.json()["prefix"] == "PROBE-"


def test_draw_next_by_code_is_reachable_and_not_shadowed_by_sequence_id(
    client, admin_auth_headers, seeded_company
):
    """`GET /sequences/next` is a literal path registered alongside the
    parameterized `GET /sequences/{sequence_id}`. Starlette matches routes
    in registration order, not by specificity, so registering the
    parameterized one first would make this literal one unreachable --
    any call here would 422 with "next" rejected as an invalid sequence id
    instead of ever running `draw_next_by_code`."""
    code = f"probe-next-{uuid.uuid4().hex[:8]}"
    created = _create(client, admin_auth_headers, code=code, name="Probe")

    drawn = client.get(
        f"/sequences/next?code={created['code']}", headers=admin_auth_headers
    )
    assert drawn.status_code == 200, drawn.text
    assert drawn.json()["formatted"] == "PROBE-0001"


def test_the_owner_can_still_read_update_delete_and_draw_their_own(
    client, admin_auth_headers, seeded_company
):
    """The scoping fix narrows access, it does not also break it for the
    caller who actually owns the row."""
    mine = _create(client, admin_auth_headers, name="Owned End To End")

    drawn = client.get(f"/sequences/{mine['id']}/next", headers=admin_auth_headers)
    assert drawn.status_code == 200, drawn.text
    assert drawn.json()["formatted"] == "PROBE-0001"

    updated = client.patch(
        f"/sequences/{mine['id']}", headers=admin_auth_headers, json={"prefix": "OWN-"}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["prefix"] == "OWN-"

    deleted = client.delete(f"/sequences/{mine['id']}", headers=admin_auth_headers)
    assert deleted.status_code == 204, deleted.text
    assert (
        client.get(f"/sequences/{mine['id']}", headers=admin_auth_headers).status_code
        == 404
    )
