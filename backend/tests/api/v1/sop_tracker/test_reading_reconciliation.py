"""Tests for the sop_reading_propagation Celery task (SOP-405)."""

import uuid
from datetime import UTC, datetime, timedelta

from api.v1.hr.models import Employee, EmploymentType
from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    LatestDocumentReadStatus,
    Reading,
    ReadingGroup,
    SopReadingStatus,
    SopReadingStatusLabel,
    SopVersion,
    SopVersionState,
)
from api.v1.sop_tracker.tasks import sop_reading_propagation
from api.v1.users.models import User
from core.security import hash_password
from tests.api.v1.sop_tracker.conftest import grant_sop_group
from tests.conftest import doc_type_sequence_id


def _make_user(db, seeded_company):
    suffix = uuid.uuid4().hex[:8]
    u = User(
        id=uuid.uuid4(),
        email=f"recon_user_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(u)
    db.commit()
    grant_sop_group(db, u.id)
    db.refresh(u)
    return u


def _make_employee(db, seeded_company, user=None):
    suffix = uuid.uuid4().hex[:8]
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"Recon{suffix[:3]}",
        last_name="Emp",
        employment_type=EmploymentType.full_time,
        user_id=user.id if user else None,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _make_doc_with_approved_version(
    db, seeded_company, owner_user_id, *, rev_number=1, state=SopVersionState.approved
):
    suffix = uuid.uuid4().hex[:6]
    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"ReconType {suffix}",
        code_prefix=f"RC-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"RC-{suffix}"),
    )
    db.add(dt)
    db.flush()
    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"ReconDoc {suffix}",
        type_id=dt.id,
        owner_id=owner_user_id,
        type_count=1,
    )
    db.add(doc)
    db.flush()
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=state,
        owner_id=owner_user_id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=datetime.now(UTC)
        if state == SopVersionState.approved
        else None,
    )
    db.add(v)
    db.commit()
    db.refresh(doc)
    db.refresh(v)
    return doc, v


def _add_version(db, seeded_company, doc, owner_user_id, *, rev_number, date_effective):
    v = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner_user_id,
        rev_number=rev_number,
        revision_count=rev_number,
        datetime_approved=datetime.now(UTC),
        date_effective=date_effective,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return v


def _make_reading_group(db, seeded_company, *, employees, documents):
    rg = ReadingGroup(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"ReconRG {uuid.uuid4().hex[:6]}",
    )
    rg.employees = employees
    rg.documents = documents
    db.add(rg)
    db.commit()
    db.refresh(rg)
    return rg


def test_reconciliation_creates_missing_readings(db, seeded_company):
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, version = _make_doc_with_approved_version(db, seeded_company, user.id)
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    result = sop_reading_propagation()
    assert result["readings_created"] >= 1

    row = (
        db.query(Reading)
        .filter(Reading.user_id == user.id, Reading.version_id == version.id)
        .one()
    )
    assert row.read_status == SopReadingStatus.unread
    assert row.status == SopReadingStatusLabel.new
    assert row.active is True


def test_reconciliation_is_idempotent(db, seeded_company):
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, _ = _make_doc_with_approved_version(db, seeded_company, user.id)
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    first = sop_reading_propagation()
    assert first["readings_created"] >= 1
    before_count = db.query(Reading).filter(Reading.user_id == user.id).count()

    second = sop_reading_propagation()
    after_count = db.query(Reading).filter(Reading.user_id == user.id).count()
    assert after_count == before_count
    # No new rows for THIS user on the second run.
    assert second["readings_created"] == 0 or after_count == before_count


def test_reconciliation_reactivates_inactive_when_membership_returns(
    db, seeded_company
):
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, version = _make_doc_with_approved_version(db, seeded_company, user.id)
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    # Manually create an inactive Reading row.
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user.id,
        version_id=version.id,
        document_id=doc.id,
        version_code="RC-x:001:01",
        status=SopReadingStatusLabel.new,
        read_status=SopReadingStatus.unread,
        active=False,
    )
    db.add(r)
    db.commit()

    sop_reading_propagation()

    db.refresh(r)
    assert r.active is True


def test_reconciliation_deactivates_orphaned_readings(db, seeded_company):
    user = _make_user(db, seeded_company)
    # No employee linked, no reading group. Create stray active Reading.
    doc, version = _make_doc_with_approved_version(db, seeded_company, user.id)
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user.id,
        version_id=version.id,
        document_id=doc.id,
        version_code="RC-x:001:01",
        status=SopReadingStatusLabel.new,
        read_status=SopReadingStatus.unread,
        active=True,
    )
    db.add(r)
    db.commit()

    sop_reading_propagation()
    db.refresh(r)
    assert r.active is False


def test_reconciliation_skips_unlinked_employees(db, seeded_company):
    linked_user = _make_user(db, seeded_company)
    linked_emp = _make_employee(db, seeded_company, user=linked_user)
    unlinked_emp = _make_employee(db, seeded_company, user=None)
    doc, version = _make_doc_with_approved_version(db, seeded_company, linked_user.id)
    _make_reading_group(
        db, seeded_company, employees=[linked_emp, unlinked_emp], documents=[doc]
    )

    sop_reading_propagation()

    rows = db.query(Reading).filter(Reading.version_id == version.id).all()
    # Only the linked employee's user should have a row.
    assert len(rows) == 1
    assert rows[0].user_id == linked_user.id


def test_reconciliation_skips_docs_without_approved_version(db, seeded_company):
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, draft_version = _make_doc_with_approved_version(
        db, seeded_company, user.id, state=SopVersionState.draft
    )
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    sop_reading_propagation()

    rows = (
        db.query(Reading)
        .filter(Reading.document_id == doc.id, Reading.user_id == user.id)
        .all()
    )
    assert rows == []


def test_reconciliation_updated_status_for_rev_above_1(db, seeded_company):
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, version = _make_doc_with_approved_version(
        db, seeded_company, user.id, rev_number=3
    )
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    sop_reading_propagation()

    row = (
        db.query(Reading)
        .filter(Reading.user_id == user.id, Reading.version_id == version.id)
        .one()
    )
    assert row.read_status == SopReadingStatus.updated
    assert row.status == SopReadingStatusLabel.update


def test_reconciliation_skips_version_pending_effective_date(db, seeded_company):
    """A newly-approved revision with a future date_effective must not be
    propagated — readers stay on the previously-effective revision until its
    grace period elapses."""
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, v1 = _make_doc_with_approved_version(db, seeded_company, user.id, rev_number=1)
    v1.date_effective = datetime.now(UTC) - timedelta(days=1)
    db.add(v1)
    db.commit()
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    sop_reading_propagation()
    rows = db.query(Reading).filter(Reading.document_id == doc.id).all()
    assert len(rows) == 1
    assert rows[0].version_id == v1.id

    v2 = _add_version(
        db,
        seeded_company,
        doc,
        user.id,
        rev_number=2,
        date_effective=datetime.now(UTC) + timedelta(days=14),
    )

    sop_reading_propagation()
    rows = db.query(Reading).filter(Reading.document_id == doc.id).all()
    assert len(rows) == 1
    assert rows[0].version_id == v1.id
    assert rows[0].active is True
    assert not db.query(Reading).filter(Reading.version_id == v2.id).first()


def test_reconciliation_propagates_new_version_once_effective(db, seeded_company):
    """Once a pending revision's date_effective has passed, propagation
    creates a Reading row for it without disturbing the prior version's row."""
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, v1 = _make_doc_with_approved_version(db, seeded_company, user.id, rev_number=1)
    v1.date_effective = datetime.now(UTC) - timedelta(days=15)
    db.add(v1)
    db.commit()
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])
    sop_reading_propagation()

    v2 = _add_version(
        db,
        seeded_company,
        doc,
        user.id,
        rev_number=2,
        date_effective=datetime.now(UTC) - timedelta(seconds=1),
    )

    sop_reading_propagation()
    rows = (
        db.query(Reading)
        .filter(Reading.document_id == doc.id, Reading.user_id == user.id)
        .all()
    )
    version_ids = {r.version_id for r in rows}
    assert v1.id in version_ids
    assert v2.id in version_ids


def test_reconciliation_survives_employee_in_two_groups_sharing_a_document(
    db, seeded_company
):
    """An employee in two reading groups that both list the same document needs
    ONE reading for its latest version. The task's session does not autoflush,
    so the second group's "already exists?" check cannot see the row queued for
    the first group: the task used to queue it twice, the batch insert hit
    uq_sop_reading_user_version, and the whole run rolled back — every run, for
    every company (production, 2026-11-20, seen in GlitchTip)."""
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, version = _make_doc_with_approved_version(db, seeded_company, user.id)
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    result = sop_reading_propagation()

    assert result["readings_created"] >= 1
    rows = (
        db.query(Reading)
        .filter(Reading.user_id == user.id, Reading.version_id == version.id)
        .all()
    )
    assert len(rows) == 1
    assert rows[0].active is True


def test_reconciliation_writes_the_readers_tab_snapshot(db, seeded_company):
    """TS4-7: a reading the task fills in also gets its LatestDocumentReadStatus
    row, which is what the document's Readers tab lists."""
    user = _make_user(db, seeded_company)
    emp = _make_employee(db, seeded_company, user=user)
    doc, version = _make_doc_with_approved_version(db, seeded_company, user.id)
    _make_reading_group(db, seeded_company, employees=[emp], documents=[doc])

    sop_reading_propagation()

    db.expire_all()
    snap = (
        db.query(LatestDocumentReadStatus)
        .filter(
            LatestDocumentReadStatus.user_id == user.id,
            LatestDocumentReadStatus.document_id == doc.id,
        )
        .one()
    )
    assert snap.version_id == version.id
    assert snap.read_status == SopReadingStatus.unread
