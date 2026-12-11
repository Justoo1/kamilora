import uuid
from datetime import UTC, datetime, timedelta

from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    SopVersion,
    SopVersionState,
)
from api.v1.users.models import User
from core.security import hash_password
from tests.conftest import doc_type_sequence_id

ENDPOINT = "/sop_tracker/reports/latest-approved"


def _make_doc(
    db,
    seeded_company,
    *,
    name: str | None = None,
    active: bool = True,
):
    """Seed a Document + DocumentType + owner User. Returns (doc, owner, doc_type)."""
    suffix = uuid.uuid4().hex[:8]
    owner = User(
        id=uuid.uuid4(),
        email=f"la_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(owner)
    db.flush()

    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"LAType {suffix}",
        code_prefix=f"LA-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"LA-{suffix}"),
    )
    db.add(dt)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=name or f"LADoc {suffix}",
        type_id=dt.id,
        owner_id=owner.id,
        type_count=1,
        active=active,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc, owner, dt


def _add_version(
    db,
    seeded_company,
    doc,
    owner,
    *,
    rev_number: int = 1,
    state=SopVersionState.approved,
    is_effective: bool = True,
    days_ago: int = 30,
):
    now = datetime.now(UTC)
    approved_at = now - timedelta(days=days_ago)
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=state,
        owner_id=owner.id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=approved_at if state == SopVersionState.approved else None,
        date_effective=approved_at if state == SopVersionState.approved else None,
        is_effective=is_effective,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _build_other_tenant_admin(client, db):
    from api.v1.company.models import Company
    from api.v1.users.models import User as UserModel
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_la_{uuid.uuid4().hex[:8]}@test.com"
    password = "TestPassword123!"
    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(UserModel).filter(UserModel.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    user.company_id = other_company.id

    user.is_admin = True
    db.commit()
    db.refresh(user)

    token = client.post(
        "/auth/token", data={"username": email, "password": password}
    ).json()["access_token"]
    return other_company, user, {"Authorization": f"Bearer {token}"}


def test_latest_approved_returns_one_row_per_doc(
    client, db, seeded_company, sop_admin_headers
):
    doc_a, owner_a, _ = _make_doc(db, seeded_company, name="Alpha Doc")
    _add_version(db, seeded_company, doc_a, owner_a, rev_number=1)
    doc_b, owner_b, _ = _make_doc(db, seeded_company, name="Bravo Doc")
    _add_version(db, seeded_company, doc_b, owner_b, rev_number=1)

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    target_ids = {str(doc_a.id), str(doc_b.id)}
    matching = [it for it in items if it["document_id"] in target_ids]
    assert len(matching) == 2
    # Sorted alphabetically by document_name.
    names = [it["document_name"] for it in matching]
    assert names == sorted(names)


def test_latest_approved_returns_latest_rev_when_multiple_versions(
    client, db, seeded_company, sop_admin_headers
):
    doc, owner, _ = _make_doc(db, seeded_company)
    _add_version(db, seeded_company, doc, owner, rev_number=1, days_ago=90)
    _add_version(db, seeded_company, doc, owner, rev_number=2, days_ago=60)
    v3 = _add_version(db, seeded_company, doc, owner, rev_number=3, days_ago=30)

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    matching = [it for it in items if it["document_id"] == str(doc.id)]
    assert len(matching) == 1
    assert matching[0]["rev_number"] == 3
    assert matching[0]["version_id"] == str(v3.id)


def test_latest_approved_excludes_docs_with_no_approved_version(
    client, db, seeded_company, sop_admin_headers
):
    doc, owner, _ = _make_doc(db, seeded_company)
    _add_version(
        db, seeded_company, doc, owner, rev_number=1, state=SopVersionState.draft
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)


def test_latest_approved_excludes_inactive_documents(
    client, db, seeded_company, sop_admin_headers
):
    doc, owner, _ = _make_doc(db, seeded_company)
    _add_version(db, seeded_company, doc, owner, rev_number=1)

    # Soft-delete directly via ORM.
    doc.active = False
    db.commit()

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)


def test_latest_approved_includes_is_effective_flag(
    client, db, seeded_company, sop_admin_headers
):
    doc_true, owner_true, _ = _make_doc(db, seeded_company)
    _add_version(
        db, seeded_company, doc_true, owner_true, rev_number=1, is_effective=True
    )
    doc_false, owner_false, _ = _make_doc(db, seeded_company)
    _add_version(
        db, seeded_company, doc_false, owner_false, rev_number=1, is_effective=False
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    by_id = {it["document_id"]: it for it in items}
    assert by_id[str(doc_true.id)]["is_effective"] is True
    assert by_id[str(doc_false.id)]["is_effective"] is False


def test_latest_approved_includes_owner_email(
    client, db, seeded_company, sop_admin_headers
):
    doc, owner, _ = _make_doc(db, seeded_company)
    _add_version(db, seeded_company, doc, owner, rev_number=1)

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    matching = [it for it in items if it["document_id"] == str(doc.id)]
    assert len(matching) == 1
    assert matching[0]["owner_email"] == owner.email
    assert matching[0]["owner_id"] == str(owner.id)


def test_latest_approved_role_matrix(
    client, db, seeded_company, sop_user_headers, sop_admin_headers
):
    doc, owner, _ = _make_doc(db, seeded_company)
    _add_version(db, seeded_company, doc, owner, rev_number=1)

    resp_user = client.get(ENDPOINT, headers=sop_user_headers)
    assert resp_user.status_code == 200, resp_user.text

    resp_admin = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp_admin.status_code == 200, resp_admin.text


def test_latest_approved_cross_tenant_isolation(
    client, db, seeded_company, sop_admin_headers
):
    doc, owner, _ = _make_doc(db, seeded_company)
    _add_version(db, seeded_company, doc, owner, rev_number=1)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(ENDPOINT, headers=other_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)
