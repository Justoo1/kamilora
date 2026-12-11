import uuid
from datetime import UTC, datetime, timedelta

import api.v1.sop_tracker.services.sop_index_snapshots as sop_index_snapshots
from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    SopIndexSnapshot,
    SopIndexSnapshotCategory,
    SopIndexSnapshotDocument,
    SopVersion,
    SopVersionState,
)
from api.v1.sop_tracker.services.sop_index_snapshots import (
    prune_expired_sop_index_snapshots,
)
from api.v1.users.models import User
from core.security import hash_password
from tests.conftest import doc_type_sequence_id

ENDPOINT = "/sop_tracker/reports/sop-index-snapshots"


def _make_type(db, seeded_company, *, name=None, prefix=None, is_internal=False):
    suffix = uuid.uuid4().hex[:8]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"{name or 'SnapType'} {suffix}",
        code_prefix=prefix or f"SNP-{suffix}",
        is_internal=is_internal,
        sequence_id=doc_type_sequence_id(
            db, seeded_company.id, prefix or f"SNP-{suffix}"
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
        email=f"snap_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(owner)
    db.commit()
    db.refresh(owner)
    return owner


def _make_doc_with_approved_version(
    db, seeded_company, doc_type, owner, *, name=None, type_count=1
):
    suffix = uuid.uuid4().hex[:8]
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=name or f"SnapDoc {suffix}",
        type_id=doc_type.id,
        owner_id=owner.id,
        type_count=type_count,
        active=True,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)

    now = datetime.now(UTC)
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner.id,
        rev_number=1,
        revision_count=1,
        datetime_approved=now,
        date_effective=now,
        is_effective=True,
    )
    db.add(v)
    db.commit()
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

    email = f"other_snap_{uuid.uuid4().hex[:8]}@test.com"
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


def test_create_snapshot_freezes_current_index(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="Freeze Type", prefix="FRZ")
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="Doc A")

    resp = client.post(
        ENDPOINT,
        headers=sop_admin_headers,
        json={"name": "Frozen Index Snapshot", "include_internal": False},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["name"] == "Frozen Index Snapshot"
    assert body["include_internal"] is False
    cats = [c for c in body["categories"] if c["type_id"] == str(dt.id)]
    assert len(cats) == 1
    assert [d["name"] for d in cats[0]["documents"]] == ["Doc A"]


def test_create_without_name_auto_names_from_current_month(
    client, db, seeded_company, sop_admin_headers, monkeypatch
):
    """Auto-naming, isolated from whatever this month already holds and from
    wall-clock timing.

    An unnamed POST UPSERTS this calendar month's snapshot (one record per
    month, matching the old Odoo generator), so it returns the EXISTING name
    if one exists. This test used to depend on no other test having created a
    snapshot first, and broke on 1 September when an earlier test's hardcoded
    "August 2026 SOP Index" was the row it upserted — green all August by
    coincidence. It also independently raced: comparing the endpoint's own
    `datetime.now(UTC)` against a second, separately-taken one here is racy
    right at a UTC month boundary. Both are fixed together: clear out any
    pre-existing snapshot for this company, and freeze the service module's
    notion of "now" so both sides agree by construction.
    """
    from api.v1.sop_tracker.models import SopIndexSnapshot

    db.query(SopIndexSnapshot).filter(
        SopIndexSnapshot.company_id == seeded_company.id
    ).delete(synchronize_session=False)
    db.commit()

    frozen = datetime(2026, 3, 14, 12, 0, tzinfo=UTC)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(sop_index_snapshots, "datetime", _FrozenDatetime)

    resp = client.post(ENDPOINT, headers=sop_admin_headers, json={})
    assert resp.status_code == 201, resp.text
    expected = f"{frozen:%B %Y} SOP Index"
    assert resp.json()["name"] == expected


def test_create_without_name_twice_in_same_month_updates_in_place(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="Upsert Type", prefix="UPS")
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="Upsert Doc 1")

    first = client.post(ENDPOINT, headers=sop_admin_headers, json={})
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]
    first_cats = [c for c in first.json()["categories"] if c["type_id"] == str(dt.id)]
    assert len(first_cats[0]["documents"]) == 1

    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="Upsert Doc 2", type_count=2
    )

    second = client.post(ENDPOINT, headers=sop_admin_headers, json={})
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first_id, (
        "should update the same month's snapshot, not create a new one"
    )
    second_cats = [c for c in second.json()["categories"] if c["type_id"] == str(dt.id)]
    assert len(second_cats[0]["documents"]) == 2

    db.expire_all()
    count = (
        db.query(SopIndexSnapshot)
        .filter(SopIndexSnapshot.id == uuid.UUID(first_id))
        .count()
    )
    assert count == 1
    total_this_snapshot = (
        db.query(SopIndexSnapshot)
        .filter(
            SopIndexSnapshot.company_id == seeded_company.id,
            SopIndexSnapshot.name == first.json()["name"],
        )
        .count()
    )
    assert total_this_snapshot == 1


def test_create_with_explicit_name_always_creates_new(
    client, db, seeded_company, sop_admin_headers
):
    first = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Explicit One"}
    )
    second = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Explicit Two"}
    )
    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["id"] != second.json()["id"]


def test_create_requires_manage_permission(
    client, db, seeded_company, sop_user_headers
):
    resp = client.post(
        ENDPOINT,
        headers=sop_user_headers,
        json={"name": "Blocked snapshot"},
    )
    assert resp.status_code == 403, resp.text


def test_list_snapshots_returns_counts(client, db, seeded_company, sop_admin_headers):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="ListCount Type")
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="LC Doc 1")
    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="LC Doc 2", type_count=2
    )

    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Count snapshot"}
    )
    assert created.status_code == 201, created.text
    snapshot_id = created.json()["id"]

    resp = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    items = {i["id"]: i for i in resp.json()["items"]}
    assert snapshot_id in items
    row = items[snapshot_id]
    assert row["category_count"] >= 1
    assert row["document_count"] >= 2


def test_list_role_sop_user_allowed_read_only(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Readable snapshot"}
    )
    assert created.status_code == 201, created.text

    resp = client.get(ENDPOINT, headers=sop_user_headers)
    assert resp.status_code == 200, resp.text


def test_get_snapshot_detail(client, db, seeded_company, sop_admin_headers):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="Detail Type")
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="Detail Doc")

    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Detail snapshot"}
    )
    snapshot_id = created.json()["id"]

    resp = client.get(f"{ENDPOINT}/{snapshot_id}", headers=sop_admin_headers)
    assert resp.status_code == 200, resp.text
    cats = [c for c in resp.json()["categories"] if c["type_id"] == str(dt.id)]
    assert len(cats) == 1
    assert cats[0]["documents"][0]["name"] == "Detail Doc"


def test_get_snapshot_cross_tenant_404(client, db, seeded_company, sop_admin_headers):
    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Tenant snapshot"}
    )
    snapshot_id = created.json()["id"]

    _other_company, _other_user, other_headers = _build_other_tenant_admin(client, db)
    resp = client.get(f"{ENDPOINT}/{snapshot_id}", headers=other_headers)
    assert resp.status_code == 404, resp.text


def test_regenerate_picks_up_new_documents(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="Regen Type")
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="Regen Doc 1")

    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Regen snapshot"}
    )
    snapshot_id = created.json()["id"]
    original_cats = [
        c for c in created.json()["categories"] if c["type_id"] == str(dt.id)
    ]
    assert len(original_cats[0]["documents"]) == 1

    # A new document is approved after the snapshot was generated.
    _make_doc_with_approved_version(
        db, seeded_company, dt, owner, name="Regen Doc 2", type_count=2
    )

    resp = client.post(
        f"{ENDPOINT}/{snapshot_id}/regenerate", headers=sop_admin_headers
    )
    assert resp.status_code == 200, resp.text
    new_cats = [c for c in resp.json()["categories"] if c["type_id"] == str(dt.id)]
    assert len(new_cats[0]["documents"]) == 2


def test_regenerate_requires_manage_permission(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Protected snapshot"}
    )
    snapshot_id = created.json()["id"]

    resp = client.post(f"{ENDPOINT}/{snapshot_id}/regenerate", headers=sop_user_headers)
    assert resp.status_code == 403, resp.text


def test_mark_printed_sets_timestamp_and_only_needs_read(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Printable snapshot"}
    )
    snapshot_id = created.json()["id"]
    assert created.json()["last_printed_at"] is None

    resp = client.post(
        f"{ENDPOINT}/{snapshot_id}/mark-printed", headers=sop_user_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["last_printed_at"] is not None


def test_delete_snapshot_cascades_categories_and_documents(
    client, db, seeded_company, sop_admin_headers
):
    owner = _make_owner(db, seeded_company)
    dt = _make_type(db, seeded_company, name="Delete Type")
    _make_doc_with_approved_version(db, seeded_company, dt, owner, name="Delete Doc")

    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Delete snapshot"}
    )
    snapshot_id = created.json()["id"]

    resp = client.delete(f"{ENDPOINT}/{snapshot_id}", headers=sop_admin_headers)
    assert resp.status_code == 204, resp.text

    db.expire_all()
    assert (
        db.query(SopIndexSnapshot)
        .filter(SopIndexSnapshot.id == uuid.UUID(snapshot_id))
        .first()
        is None
    )
    assert (
        db.query(SopIndexSnapshotCategory)
        .filter(SopIndexSnapshotCategory.snapshot_id == uuid.UUID(snapshot_id))
        .count()
        == 0
    )
    assert (
        db.query(SopIndexSnapshotDocument)
        .join(
            SopIndexSnapshotCategory,
            SopIndexSnapshotCategory.id
            == SopIndexSnapshotDocument.snapshot_category_id,
        )
        .filter(SopIndexSnapshotCategory.snapshot_id == uuid.UUID(snapshot_id))
        .count()
        == 0
    )


def test_delete_requires_manage_permission(
    client, db, seeded_company, sop_admin_headers, sop_user_headers
):
    created = client.post(
        ENDPOINT, headers=sop_admin_headers, json={"name": "Protected from delete"}
    )
    snapshot_id = created.json()["id"]

    resp = client.delete(f"{ENDPOINT}/{snapshot_id}", headers=sop_user_headers)
    assert resp.status_code == 403, resp.text


def test_prune_expired_snapshots_deletes_only_old_rows(db, seeded_company):
    fresh = SopIndexSnapshot(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name="Fresh snapshot",
        include_internal=False,
    )
    stale = SopIndexSnapshot(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name="Stale snapshot",
        include_internal=False,
    )
    db.add_all([fresh, stale])
    db.commit()
    fresh_id, stale_id = fresh.id, stale.id

    # Backdate the stale row past the 24-month retention window.
    db.query(SopIndexSnapshot).filter(SopIndexSnapshot.id == stale_id).update(
        {SopIndexSnapshot.created_at: datetime.now(UTC) - timedelta(days=800)},
        synchronize_session=False,
    )
    db.commit()

    deleted = prune_expired_sop_index_snapshots(db)
    db.commit()

    assert deleted >= 1
    remaining_ids = {
        r.id
        for r in db.query(SopIndexSnapshot)
        .filter(SopIndexSnapshot.id.in_([fresh_id, stale_id]))
        .all()
    }
    assert fresh_id in remaining_ids
    assert stale_id not in remaining_ids
