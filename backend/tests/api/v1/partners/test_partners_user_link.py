from api.v1.users.models import User
from core.security import hash_password


def _make_user(db, seeded_company, email):
    u = User(
        email=email,
        password=hash_password("test-password"),
        company_id=seeded_company.id,
        email_verified=True,
        active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _create_partner(client, headers, name="P"):
    r = client.post(
        "/partners/",
        json={"partner_type": "individual", "name": name},
        headers=headers,
    )
    assert r.status_code == 201
    return r.json()


def test_link_user_happy_path(client, partners_admin_headers, db, seeded_company):
    u = _make_user(db, seeded_company, "linkme@example.com")
    p = _create_partner(client, partners_admin_headers)
    r = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(u.id)},
        headers=partners_admin_headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["id"] == str(u.id)
    assert body["user"]["email"] == "linkme@example.com"


def test_link_user_cross_company_rejected(client, partners_admin_headers, db):
    from api.v1.company.models import Company

    other = Company(company_name="Outside Co")
    db.add(other)
    db.commit()
    db.refresh(other)
    u = User(
        email="x@x.com",
        password=hash_password("test-password"),
        company_id=other.id,
        email_verified=True,
        active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    p = _create_partner(client, partners_admin_headers)
    r = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(u.id)},
        headers=partners_admin_headers,
    )
    assert r.status_code == 422


def test_link_user_already_linked_to_other_partner(
    client, partners_admin_headers, db, seeded_company
):
    u = _make_user(db, seeded_company, "dup@example.com")
    p1 = _create_partner(client, partners_admin_headers, name="P1")
    p2 = _create_partner(client, partners_admin_headers, name="P2")
    r = client.post(
        f"/partners/{p1['id']}/link-user",
        json={"user_id": str(u.id)},
        headers=partners_admin_headers,
    )
    assert r.status_code == 200
    r2 = client.post(
        f"/partners/{p2['id']}/link-user",
        json={"user_id": str(u.id)},
        headers=partners_admin_headers,
    )
    assert r2.status_code == 409
    assert "already linked" in r2.json()["message"].lower()


def test_link_user_partner_already_has_user(
    client, partners_admin_headers, db, seeded_company
):
    u1 = _make_user(db, seeded_company, "u1@example.com")
    u2 = _make_user(db, seeded_company, "u2@example.com")
    p = _create_partner(client, partners_admin_headers)
    client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(u1.id)},
        headers=partners_admin_headers,
    )
    r = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(u2.id)},
        headers=partners_admin_headers,
    )
    assert r.status_code == 409
    assert "Unlink the existing" in r.json()["message"]


def test_unlink_user_happy_path(client, partners_admin_headers, db, seeded_company):
    u = _make_user(db, seeded_company, "unlink@example.com")
    p = _create_partner(client, partners_admin_headers)
    client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(u.id)},
        headers=partners_admin_headers,
    )
    r = client.delete(f"/partners/{p['id']}/link-user", headers=partners_admin_headers)
    assert r.status_code == 200
    assert r.json()["user"] is None


def test_unlink_user_when_none_linked(client, partners_admin_headers):
    p = _create_partner(client, partners_admin_headers)
    r = client.delete(f"/partners/{p['id']}/link-user", headers=partners_admin_headers)
    assert r.status_code == 409
    assert "no linked user" in r.json()["message"].lower()


def test_link_user_requires_admin(client, partners_editor_headers, db, seeded_company):
    u = _make_user(db, seeded_company, "perm@example.com")
    p_resp = client.post(
        "/partners/",
        json={"partner_type": "individual", "name": "P"},
        headers=partners_editor_headers,
    )
    p = p_resp.json()
    r = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(u.id)},
        headers=partners_editor_headers,
    )
    assert r.status_code == 403
