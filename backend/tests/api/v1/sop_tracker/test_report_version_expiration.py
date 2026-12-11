import uuid
from datetime import UTC, date, datetime, time, timedelta

from dateutil.relativedelta import relativedelta

from api.v1.sop_tracker.filters import ReviewStatus
from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    SopVersion,
    SopVersionState,
)
from api.v1.sop_tracker.services.documents import review_status_for
from api.v1.users.models import User
from core.security import hash_password
from core.validators import company_today
from tests.conftest import doc_type_sequence_id

ENDPOINT = "/sop_tracker/reports/version-expiration"


def _make_doc_with_approved_version(
    db,
    seeded_company,
    *,
    next_review_offset_days: int | None = None,
    state=SopVersionState.approved,
    rev_number: int = 1,
):
    """Seed a Document + DocumentType + SopVersion.

    next_review_offset_days=N means next_review_date will be N days from today.
    Set None to skip the version entirely (returns doc with no approved version).

    "Today" and the effective day are the company's (the report counts in its
    time zone); the effective timestamp is noon UTC so it is the same calendar
    day in every region's zone.
    """
    today = company_today(db, seeded_company.id)
    suffix = uuid.uuid4().hex[:8]
    owner = User(
        id=uuid.uuid4(),
        email=f"ve_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(owner)
    db.flush()

    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"VEType {suffix}",
        code_prefix=f"VE-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"VE-{suffix}"),
    )
    db.add(dt)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"VEDoc {suffix}",
        type_id=dt.id,
        owner_id=owner.id,
        type_count=1,
    )
    db.add(doc)
    db.flush()

    if next_review_offset_days is None:
        db.commit()
        db.refresh(doc)
        return doc, None

    # Solve: next_review = today + offset → date_effective = next_review - 2y
    target_nrd = today + timedelta(days=next_review_offset_days)
    date_effective = datetime.combine(
        target_nrd - relativedelta(years=2),
        time(12, 0),
        tzinfo=UTC,
    )
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=state,
        owner_id=owner.id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=date_effective - timedelta(days=14),
        date_effective=date_effective,
        is_effective=True,
    )
    db.add(v)
    db.commit()
    db.refresh(doc)
    db.refresh(v)
    return doc, v


def _build_other_tenant_super_user(client, db):
    from api.v1.company.models import Company
    from api.v1.users.models import User as UserModel
    from core.security import generate_otp

    other_company = Company(
        id=uuid.uuid4(), company_name=f"Other Tenant {uuid.uuid4().hex[:6]}"
    )
    db.add(other_company)
    db.commit()
    db.refresh(other_company)

    email = f"other_ve_su_{uuid.uuid4().hex[:8]}@test.com"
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


def test_expiration_returns_documents_within_window(
    client, db, seeded_company, sop_super_user_headers
):
    # 4 months out: inside the default 6-month window, before the 3-month
    # review window opens → "current".
    doc, v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=120
    )
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    matching = [it for it in items if it["document_id"] == str(doc.id)]
    assert len(matching) == 1
    assert matching[0]["review_status"] == "current"
    assert matching[0]["version_id"] == str(v.id)


def test_expiration_due_soon_status(client, db, seeded_company, sop_super_user_headers):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=15
    )
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    matching = [it for it in items if it["document_id"] == str(doc.id)]
    assert len(matching) == 1
    assert matching[0]["review_status"] == "due_soon"


def test_expiration_overdue_excluded_by_default(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=-30
    )
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)


def test_expiration_overdue_included_with_flag(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=-30
    )
    resp = client.get(
        f"{ENDPOINT}?include_overdue=true", headers=sop_super_user_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    matching = [it for it in items if it["document_id"] == str(doc.id)]
    assert len(matching) == 1
    assert matching[0]["review_status"] == "overdue"
    assert matching[0]["days_until_due"] < 0


def test_expiration_window_truncates_far_future(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=365
    )
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)


def test_expiration_month_param_widens_window(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=365
    )
    resp = client.get(f"{ENDPOINT}?month=15", headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert any(it["document_id"] == str(doc.id) for it in items)


def test_expiration_skips_documents_with_no_approved_version(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=15, state=SopVersionState.draft
    )
    resp = client.get(
        f"{ENDPOINT}?include_overdue=true", headers=sop_super_user_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)


def test_expiration_sort_order_overdue_first(
    client, db, seeded_company, sop_super_user_headers
):
    doc_overdue, _ = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=-10
    )
    doc_due_soon, _ = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=15
    )
    doc_current, _ = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=150
    )

    resp = client.get(
        f"{ENDPOINT}?include_overdue=true", headers=sop_super_user_headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    targets = {str(doc_overdue.id), str(doc_due_soon.id), str(doc_current.id)}
    filtered = [it for it in items if it["document_id"] in targets]
    assert len(filtered) == 3
    # Sorted by days_until_due ascending → overdue first.
    assert filtered[0]["document_id"] == str(doc_overdue.id)
    assert filtered[1]["document_id"] == str(doc_due_soon.id)
    assert filtered[2]["document_id"] == str(doc_current.id)


def test_expiration_open_to_version_tier(
    client, db, seeded_company, sop_admin_headers, sop_super_user_headers
):
    # Version-expiration report is gated by ``require_versions_read``; both
    # Version-tier users and platform admins can read it. The old super-user-
    # only gate retired with the single-app sop_tracker permission model.
    resp_admin = client.get(ENDPOINT, headers=sop_admin_headers)
    assert resp_admin.status_code == 200, resp_admin.text

    resp_su = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp_su.status_code == 200, resp_su.text


def test_expiration_cross_tenant_isolation(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=15
    )
    _other_company, _other_user, other_headers = _build_other_tenant_super_user(
        client, db
    )
    resp = client.get(ENDPOINT, headers=other_headers)
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert not any(it["document_id"] == str(doc.id) for it in items)


# ── Review due date = effective + 2 years (Odoo parity) ─────────────────────
# Regression for the "Due for Expiration" report subtracting 3 months from the
# due date: SOPs effective Nov 18, 2024 printed "76 days overdue" on
# Nov 2, 2026 although their review is not due until Nov 18, 2026, and
# AE:014:03 (effective Feb 3, 2025) printed "1 days" left instead of 93.

_REPORT_DAY = date(2026, 11, 2)


def test_review_due_two_years_after_effective_not_overdue():
    due, days, status = review_status_for(date(2024, 11, 18), _REPORT_DAY)
    assert due == date(2026, 11, 18)
    assert days == 16
    assert status == ReviewStatus.due_soon


def test_review_due_outside_review_window_is_current():
    due, days, status = review_status_for(date(2025, 2, 3), _REPORT_DAY)
    assert due == date(2027, 2, 3)
    assert days == 93
    assert status == ReviewStatus.current


def test_review_window_opens_three_months_before_due():
    # Due Feb 3, 2027 → window opens Nov 3, 2026.
    assert review_status_for(date(2025, 2, 3), date(2026, 11, 3))[2] == (
        ReviewStatus.due_soon
    )


def test_review_due_today_is_not_overdue_until_the_next_day():
    assert review_status_for(date(2024, 11, 2), _REPORT_DAY)[2] == (
        ReviewStatus.due_soon
    )
    assert review_status_for(date(2024, 11, 1), _REPORT_DAY) == (
        date(2026, 11, 1),
        -1,
        ReviewStatus.overdue,
    )


def test_review_status_accepts_datetime_effective():
    effective = datetime(2024, 11, 18, 9, 30, tzinfo=UTC)
    assert review_status_for(effective, _REPORT_DAY)[0] == date(2026, 11, 18)


def test_expiration_reports_due_date_and_days_from_effective_plus_two_years(
    client, db, seeded_company, sop_super_user_headers
):
    doc, v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=16
    )
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    [row] = [it for it in resp.json()["items"] if it["document_id"] == str(doc.id)]
    expected_due = v.date_effective.date() + relativedelta(years=2)
    assert expected_due == company_today(db, seeded_company.id) + timedelta(days=16)
    assert row["next_review_date"] == expected_due.isoformat()
    assert row["days_until_due"] == 16
    assert row["review_status"] == "due_soon"


def test_expiration_window_measured_against_due_date(
    client, db, seeded_company, sop_super_user_headers
):
    # Due in ~7 months: outside a 6-month window. (With the old −3 months the
    # row was pulled in, because its "next review" looked 4 months out.)
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=213
    )
    resp = client.get(f"{ENDPOINT}?month=6", headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    assert not any(it["document_id"] == str(doc.id) for it in resp.json()["items"])

    resp = client.get(f"{ENDPOINT}?month=8", headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    assert any(it["document_id"] == str(doc.id) for it in resp.json()["items"])


def test_expiration_due_today_listed_without_include_overdue(
    client, db, seeded_company, sop_super_user_headers
):
    doc, _v = _make_doc_with_approved_version(
        db, seeded_company, next_review_offset_days=0
    )
    resp = client.get(ENDPOINT, headers=sop_super_user_headers)
    assert resp.status_code == 200, resp.text
    [row] = [it for it in resp.json()["items"] if it["document_id"] == str(doc.id)]
    assert row["days_until_due"] == 0
    assert row["review_status"] == "due_soon"


def test_review_due_counts_from_company_local_effective_day():
    # Approved 9:35 pm UTC Feb 2, 2025 = Feb 3 in Nairobi, which is the date the
    # report prints as "effective" — the review is due Feb 3, 2027 there.
    from zoneinfo import ZoneInfo

    effective = datetime(2025, 2, 2, 21, 35, tzinfo=UTC)
    nairobi = ZoneInfo("Africa/Nairobi")
    assert review_status_for(effective, _REPORT_DAY, nairobi)[0] == date(2027, 2, 3)
    assert review_status_for(effective, _REPORT_DAY, UTC)[0] == date(2027, 2, 2)
