"""Adversarial QA pass for Partners — security boundaries and edge cases beyond
the happy-path suites: cross-tenant isolation, mass-assignment of ``user_id``
(bypassing the dedicated link-user guards), input validation, referential
integrity, and lifecycle.

A happy-path test proves the feature works; a QA test proves it can't be abused.

``@pytest.mark.xfail(strict=True)`` marks a CONFIRMED bug owned by the partners
module author (Nii Nartey <ictkemba@gmail.com>). The assertion encodes the
SECURE behaviour we expect; the suite stays green while the bug is open, and the
moment it's fixed the strict-xfail flips to XPASS and fails the suite — a
built-in reminder to drop the marker. Repro + impact live in
``qa/reports/2026-06-04-partners.md``.
"""

import uuid

import pytest

from api.v1.users.models import User
from core.security import hash_password

# ── helpers ───────────────────────────────────────────────────────────────────


def _make_company(db, name):
    from api.v1.company.models import Company

    c = Company(id=uuid.uuid4(), company_name=name)
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def _make_user(db, company_id, email=None):
    u = User(
        email=email or f"qa_{uuid.uuid4().hex[:8]}@test.com",
        password=hash_password("test-password"),
        company_id=company_id,
        email_verified=True,
        active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _make_partner(db, company_id, **kw):
    from api.v1.partners.models import Partner

    p = Partner(
        id=uuid.uuid4(),
        company_id=company_id,
        name=kw.pop("name", "Foreign Partner"),
        partner_type=kw.pop("partner_type", "individual"),
        **kw,
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _make_tag(db, company_id, name="Foreign Tag"):
    from api.v1.partners.models import PartnerTag

    t = PartnerTag(id=uuid.uuid4(), company_id=company_id, name=name)
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def _create(client, headers, **payload):
    payload.setdefault("partner_type", "individual")
    payload.setdefault("name", "Probe")
    return client.post("/partners/", json=payload, headers=headers)


@pytest.fixture
def other_company(db):
    c = _make_company(db, "QA Partners Other Tenant")
    yield c
    # best-effort teardown of rows seeded into the foreign tenant
    from api.v1.partners.models import Partner, PartnerTag

    db.query(Partner).filter(Partner.company_id == c.id).delete()
    db.query(PartnerTag).filter(PartnerTag.company_id == c.id).delete()
    db.query(User).filter(User.company_id == c.id).delete()
    db.commit()


# ── AuthN ───────────────────────────────────────────────────────────────────


def test_unauthenticated_is_blocked(client):
    assert client.get("/partners/").status_code in (401, 403)


def test_companyless_user_blocked(client, companyless_user_headers):
    assert client.get("/partners/", headers=companyless_user_headers).status_code == 403


# ── Cross-tenant isolation ────────────────────────────────────────────────────


def test_list_excludes_other_tenant_partners(
    client, db, partners_admin_headers, other_company
):
    foreign = _make_partner(
        db, other_company.id, name="Tenant-B Co", partner_type="company"
    )
    ids = {
        i["id"]
        for i in client.get("/partners/", headers=partners_admin_headers).json()[
            "items"
        ]
    }
    assert str(foreign.id) not in ids


def test_cross_tenant_update_returns_404(
    client, db, partners_admin_headers, other_company
):
    foreign = _make_partner(db, other_company.id)
    r = client.put(
        f"/partners/{foreign.id}",
        json={"name": "Hijacked"},
        headers=partners_admin_headers,
    )
    assert r.status_code == 404


def test_cross_tenant_delete_returns_404(
    client, db, partners_admin_headers, other_company
):
    foreign = _make_partner(db, other_company.id)
    r = client.delete(f"/partners/{foreign.id}", headers=partners_admin_headers)
    assert r.status_code == 404


def test_cross_tenant_children_returns_404(
    client, db, partners_admin_headers, other_company
):
    foreign = _make_partner(
        db, other_company.id, name="Tenant-B Co", partner_type="company"
    )
    r = client.get(f"/partners/{foreign.id}/children", headers=partners_admin_headers)
    assert r.status_code == 404


def test_create_with_foreign_parent_rejected(
    client, db, partners_admin_headers, other_company
):
    foreign_parent = _make_partner(
        db, other_company.id, name="Tenant-B Co", partner_type="company"
    )
    r = _create(
        client,
        partners_admin_headers,
        name="Orphan",
        parent_id=str(foreign_parent.id),
    )
    assert r.status_code == 422


def test_set_tags_rejects_foreign_tenant_tag(
    client, db, partners_admin_headers, other_company
):
    foreign_tag = _make_tag(db, other_company.id)
    p = _create(client, partners_admin_headers, name="TagHost").json()
    r = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [str(foreign_tag.id)]},
        headers=partners_admin_headers,
    )
    assert r.status_code == 422


# ── Mass-assignment: user_id (BUGS) ───────────────────────────────────────────
# The dedicated link-user endpoint enforces three things the body-level
# assignment skips entirely:
#   1. `delete` permission (link_user_endpoint guards with require_partners_delete)
#   2. the target user belongs to the SAME tenant
#   3. one-user-per-partner / one-partner-per-user uniqueness
# create_partner does `Partner(**data.model_dump())` and update_partner does a
# blind `setattr` loop, and PartnerCreate/PartnerUpdate both expose `user_id` —
# so the body is a backdoor around all three guards.


def test_create_rejects_user_id_from_another_tenant(
    client, db, partners_admin_headers, other_company
):
    foreign_user = _make_user(db, other_company.id)
    r = _create(
        client, partners_admin_headers, name="MA-create", user_id=str(foreign_user.id)
    )
    try:
        assert r.status_code == 422, r.text
    finally:
        if r.status_code == 201:
            from api.v1.partners.models import Partner

            db.query(Partner).filter(Partner.id == r.json()["id"]).delete()
            db.commit()


def test_update_cannot_link_user_via_body_without_delete_perm(
    client, db, partners_editor_headers, seeded_company
):
    local_user = _make_user(db, seeded_company.id)
    p = _create(client, partners_editor_headers, name="MA-update").json()
    r = client.put(
        f"/partners/{p['id']}",
        json={"user_id": str(local_user.id)},
        headers=partners_editor_headers,
    )
    # Linking is a delete-gated operation; doing it via PUT must be refused.
    assert r.status_code in (403, 422), r.text


# ── Referential integrity ─────────────────────────────────────────────────────


def test_link_user_unknown_id_rejected(client, partners_admin_headers):
    p = _create(client, partners_admin_headers, name="LinkHost").json()
    r = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(uuid.uuid4())},
        headers=partners_admin_headers,
    )
    assert r.status_code == 422


def test_set_tags_unknown_id_rejected(client, partners_admin_headers):
    p = _create(client, partners_admin_headers, name="TagHost2").json()
    r = client.post(
        f"/partners/{p['id']}/tags",
        json={"tag_ids": [str(uuid.uuid4())]},
        headers=partners_admin_headers,
    )
    assert r.status_code == 422


def test_create_with_unknown_parent_rejected(client, partners_admin_headers):
    r = _create(
        client, partners_admin_headers, name="Orphan2", parent_id=str(uuid.uuid4())
    )
    assert r.status_code == 422


# ── Input validation ──────────────────────────────────────────────────────────


def test_blank_name_rejected(client, partners_admin_headers):
    assert _create(client, partners_admin_headers, name="").status_code == 422


def test_oversized_name_rejected(client, partners_admin_headers):
    assert _create(client, partners_admin_headers, name="x" * 256).status_code == 422


def test_whitespace_only_name_rejected(client, partners_admin_headers):
    assert _create(client, partners_admin_headers, name="   ").status_code == 422


# ── Lifecycle / abuse ─────────────────────────────────────────────────────────


def test_get_children_on_individual_rejected(client, partners_admin_headers):
    p = _create(client, partners_admin_headers, name="LoneIndividual").json()
    r = client.get(f"/partners/{p['id']}/children", headers=partners_admin_headers)
    assert r.status_code == 422


def test_double_link_same_user_conflicts(
    client, db, partners_admin_headers, seeded_company
):
    user = _make_user(db, seeded_company.id)
    p = _create(client, partners_admin_headers, name="LinkTwice").json()
    first = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(user.id)},
        headers=partners_admin_headers,
    )
    assert first.status_code == 200
    second = client.post(
        f"/partners/{p['id']}/link-user",
        json={"user_id": str(user.id)},
        headers=partners_admin_headers,
    )
    assert second.status_code == 409


def test_unlink_when_none_linked_conflicts(client, partners_admin_headers):
    p = _create(client, partners_admin_headers, name="NoUser").json()
    r = client.delete(f"/partners/{p['id']}/link-user", headers=partners_admin_headers)
    assert r.status_code == 409
