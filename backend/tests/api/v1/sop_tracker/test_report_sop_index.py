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

ENDPOINT = "/sop_tracker/reports/sop-index"


def _make_type(
    db,
    seeded_company,
    *,
    name=None,
    prefix=None,
    is_internal=False,
    excluded_index=False,
):
    suffix = uuid.uuid4().hex[:8]
    final_name = f"{name} {suffix}" if name else f"IDXType {suffix}"
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=final_name,
        code_prefix=prefix or f"IDX-{suffix}",
        is_internal=is_internal,
        excluded_index=excluded_index,
        sequence_id=doc_type_sequence_id(
            db, seeded_company.id, prefix or f"IDX-{suffix}"
        ),
    )
    db.add(dt)
    db.commit()
    db.refresh(dt)
    return dt


def _make_owner(db, seeded_company):
    suffix = uuid.uuid4().hex[:8]
    owner = User(
        id=uuid.uuid4(),
        email=f"idx_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    return owner


def _make_doc(
    db,
    seeded_company,
    doc_type,
    owner,
    *,
    name=None,
    type_count=1,
    active=True,
):
    suffix = uuid.uuid4().hex[:8]
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=name or f"IDXDoc {suffix}",
        type_id=doc_type.id,
        owner_id=owner.id,
        type_count=type_count,
        active=active,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


def _add_approved_version(db, seeded_company, doc, owner, *, rev_number=1, days_ago=30):
    now = datetime.now(UTC)
    approved_at = now - timedelta(days=days_ago)
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner.id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=approved_at,
        date_effective=approved_at,
        is_effective=True,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _make_doc_with_approved_version(
    db,
    seeded_company,
    doc_type,
    owner,
    *,
    rev_number=1,
    type_count=1,
    active=True,
    name=None,
):
    doc = _make_doc(
        db,
        seeded_company,
        doc_type,
        owner,
        name=name,
        type_count=type_count,
        active=active,
    )
    _add_approved_version(db, seeded_company, doc, owner, rev_number=rev_number)
    return doc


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

    email = f"other_idx_{uuid.uuid4().hex[:8]}@test.com"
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


def test_sop_index_returns_categories_grouped_by_type(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    type_a = _make_type(db, seeded_company, name="AAA Type")
    type_b = _make_type(db, seeded_company, name="BBB Type")
    _make_doc_with_approved_version(db, seeded_company, type_a, owner, name="A1")
    _make_doc_with_approved_version(
        db, seeded_company, type_a, owner, name="A2", type_count=2
    )
    _make_doc_with_approved_version(db, seeded_company, type_b, owner, name="B1")
    _make_doc_with_approved_version(
        db, seeded_company, type_b, owner, name="B2", type_count=2
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    target_ids = {str(type_a.id), str(type_b.id)}
    matching = [c for c in cats if c["type_id"] in target_ids]
    assert len(matching) == 2
    for c in matching:
        assert len(c["documents"]) == 2


def test_sop_index_documents_sorted_numerically_by_code_not_name(
    client, db, seeded_company, sop_admin_headers
):
    """Doc titles are chosen so alphabetical-by-name order would be wrong —
    only sorting by the numeric code (type_count) gets 001, 002, 003 right."""
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="Sort Type", prefix="SRT")
    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="Zzz should be first", type_count=1
    )
    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="Aaa should be second", type_count=2
    )
    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="Mmm should be third", type_count=3
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    matching = [c for c in resp.json() if c["type_id"] == str(dt.id)]
    assert len(matching) == 1
    codes = [d["code"] for d in matching[0]["documents"]]
    assert codes == ["SRT:001:01", "SRT:002:01", "SRT:003:01"]


def test_sop_index_omits_types_with_no_active_docs(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    type_c = _make_type(db, seeded_company, name="CCC Empty")
    type_d = _make_type(db, seeded_company, name="DDD With Docs")
    _make_doc_with_approved_version(db, seeded_company, type_d, owner, name="D1")
    _make_doc_with_approved_version(
        db, seeded_company, type_d, owner, name="D2", type_count=2
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    type_ids = {c["type_id"] for c in cats}
    assert str(type_c.id) not in type_ids
    assert str(type_d.id) in type_ids


def test_sop_index_excludes_inactive_documents(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    type_x = _make_type(db, seeded_company, name="XXX Type")
    doc1 = _make_doc_with_approved_version(db, seeded_company, type_x, owner, name="X1")
    _make_doc_with_approved_version(
        db, seeded_company, type_x, owner, name="X2", type_count=2
    )
    doc1.active = False
    db.commit()

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    matching = [c for c in cats if c["type_id"] == str(type_x.id)]
    assert len(matching) == 1
    assert len(matching[0]["documents"]) == 1


def test_sop_index_default_excludes_internal_types(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    type_int = _make_type(db, seeded_company, name="Internal Type", is_internal=True)
    type_ext = _make_type(db, seeded_company, name="External Type", is_internal=False)
    _make_doc_with_approved_version(db, seeded_company, type_int, owner, name="I1")
    _make_doc_with_approved_version(db, seeded_company, type_ext, owner, name="E1")

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    type_ids = {c["type_id"] for c in cats}
    assert str(type_int.id) not in type_ids
    assert str(type_ext.id) in type_ids


def test_sop_index_omits_types_flagged_excluded_index(
    client, db, seeded_company, sop_admin_headers
):
    """A type marked 'Exclude from SOP index' is absent, documents and all."""
    owner = _make_owner(db, seeded_company)
    type_excl = _make_type(
        db, seeded_company, name="Excluded Type", excluded_index=True
    )
    type_incl = _make_type(
        db, seeded_company, name="Included Type", excluded_index=False
    )
    excluded_doc = _make_doc_with_approved_version(
        db, seeded_company, type_excl, owner, name="Hidden Doc"
    )
    _make_doc_with_approved_version(
        db, seeded_company, type_incl, owner, name="Visible Doc"
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    type_ids = {c["type_id"] for c in cats}
    assert str(type_excl.id) not in type_ids
    assert str(type_incl.id) in type_ids

    # The excluded type's documents must not resurface under any other category.
    all_doc_ids = {d["id"] for c in cats for d in c["documents"]}
    assert str(excluded_doc.id) not in all_doc_ids


def test_sop_index_excluded_index_applies_to_internal_types_too(
    client, db, seeded_company, sop_admin_headers
):
    """include_internal lifts the internal filter, never the exclusion flag."""
    owner = _make_owner(db, seeded_company)
    dt = _make_type(
        db,
        seeded_company,
        name="Internal Excluded",
        is_internal=True,
        excluded_index=True,
    )
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="IE1")

    resp = client.get(ENDPOINT + "?include_internal=true", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    type_ids = {c["type_id"] for c in resp.json()}
    assert str(dt.id) not in type_ids


def test_sop_index_new_document_types_default_to_included(
    client, db, seeded_company, sop_admin_headers
):
    """A type created through the API shows up without touching the flag."""
    suffix = uuid.uuid4().hex[:6]
    created = client.post(
        "/sop_tracker/document_types/",
        json={"name": f"Default Type {suffix}", "code_prefix": f"DEF-{suffix}"},
        headers=sop_admin_headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["excluded_index"] is False

    dt = db.query(DocumentType).filter(DocumentType.id == created.json()["id"]).one()
    owner = _make_owner(db, seeded_company)
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="Default Doc")

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    assert str(dt.id) in {c["type_id"] for c in resp.json()}


def test_sop_index_include_internal_flag(client, db, seeded_company, sop_admin_headers):
    owner = _make_owner(db, seeded_company)
    type_int = _make_type(db, seeded_company, name="Internal Type", is_internal=True)
    type_ext = _make_type(db, seeded_company, name="External Type", is_internal=False)
    _make_doc_with_approved_version(db, seeded_company, type_int, owner, name="I1")
    _make_doc_with_approved_version(db, seeded_company, type_ext, owner, name="E1")

    resp = client.get(ENDPOINT + "?include_internal=true", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    type_ids = {c["type_id"] for c in cats}
    assert str(type_int.id) in type_ids
    assert str(type_ext.id) in type_ids


def test_sop_index_includes_document_code(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="QC Lab Type", prefix="QC-LAB")
    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="QC Doc", type_count=1, rev_number=2
    )

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    matching = [c for c in cats if c["type_id"] == str(dt.id)]
    assert len(matching) == 1
    assert matching[0]["documents"][0]["code"] == "QC-LAB:001:02"


def test_sop_index_role_sop_user_200(client, db, seeded_company, sop_user_headers):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company)
    _make_doc_with_approved_version(db, seeded_company, dt, owner)

    resp = client.get(ENDPOINT, headers=sop_user_headers)
    assert resp.status_code == 200, resp.text


def test_sop_index_role_sop_viewer_blocked(
    client, db, seeded_company, sop_viewer_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company)
    _make_doc_with_approved_version(db, seeded_company, dt, owner)

    resp = client.get(ENDPOINT, headers=sop_viewer_headers)
    assert resp.status_code == 403, resp.text


def test_sop_index_cross_tenant_isolation(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company)
    _make_doc_with_approved_version(db, seeded_company, dt, owner)

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(ENDPOINT, headers=other_headers)
    assert resp.status_code == 200, resp.text
    cats = resp.json()
    type_ids = {c["type_id"] for c in cats}
    assert str(dt.id) not in type_ids
