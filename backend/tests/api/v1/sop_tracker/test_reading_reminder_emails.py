"""Tests for the reading-reminder email dispatch pass in sop_daily_reconciliation.

Covers SOP-604: 3-day employee + manager-batch reminders and 1-day
manager-last reminders.
"""

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from api.v1.hr.models import Employee, EmploymentType
from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    Reading,
    SopReadingStatus,
    SopReadingStatusLabel,
    SopVersion,
    SopVersionState,
)
from api.v1.sop_tracker.tasks import sop_daily_reconciliation
from api.v1.users.models import User
from core.security import hash_password
from tests.conftest import doc_type_sequence_id


def _make_doc_with_effective_version(db, seeded_company, *, date_effective):
    """Create a Document + DocumentType + approved SopVersion with the given
    date_effective. Returns (doc, version, dt)."""
    suffix = uuid.uuid4().hex[:8]
    owner = User(
        id=uuid.uuid4(),
        email=f"owner_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(owner)
    db.flush()

    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RemType {suffix}",
        code_prefix=f"RM-{suffix[:4]}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"RM-{suffix[:4]}"),
    )
    db.add(dt)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RemDoc {suffix}",
        type_id=dt.id,
        owner_id=owner.id,
        type_count=1,
    )
    db.add(doc)
    db.flush()

    version = SopVersion(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        document_id=doc.id,
        state=SopVersionState.approved,
        owner_id=owner.id,
        rev_number=1,
        revision_count=1,
        datetime_approved=datetime.now(UTC) - timedelta(days=1),
        date_effective=date_effective,
        is_effective=False,
    )
    db.add(version)
    db.commit()
    db.refresh(doc)
    db.refresh(version)
    db.refresh(dt)
    return doc, version, dt


def _make_user(db, seeded_company, *, email=None):
    suffix = uuid.uuid4().hex[:8]
    user = User(
        id=uuid.uuid4(),
        # An explicit empty email means "no email" — store NULL, not "". The
        # unique index on users.email rejects a second "" (and an orphaned ""
        # row from an interrupted run would poison later tests), whereas NULLs
        # never collide. Unset (None) still gets a unique generated address.
        email=(email or None) if email is not None else f"reader_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _make_employee(db, seeded_company, user, *, manager_employee=None):
    """Create an HR Employee linked to the user. Optionally with a manager."""
    suffix = uuid.uuid4().hex[:6]
    emp = Employee(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        first_name=f"Em{suffix[:3]}",
        last_name="Reader",
        employment_type=EmploymentType.full_time,
        user_id=user.id if user else None,
        manager_id=manager_employee.id if manager_employee else None,
    )
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _make_reading(
    db,
    seeded_company,
    user,
    doc,
    version,
    *,
    read_status=SopReadingStatus.unread,
    status=SopReadingStatusLabel.new,
    active=True,
):
    r = Reading(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        user_id=user.id,
        version_id=version.id,
        document_id=doc.id,
        version_code=f"RM:001:{version.rev_number:02d}",
        status=status,
        read_status=read_status,
        active=active,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _today_utc():
    return datetime.now(UTC).date()


def _eff_dt(days_from_now: int):
    return datetime.combine(
        _today_utc() + timedelta(days=days_from_now),
        datetime.min.time(),
        tzinfo=UTC,
    )


def _calls_for_template(mock_task, template_marker: str):
    """Return list of (recipient, subject, body) for calls whose body
    contains template_marker."""
    out = []
    for call in mock_task.delay.call_args_list:
        args = call.args
        if len(args) >= 3 and template_marker in args[2]:
            out.append((args[0], args[1], args[2]))
    return out


# Distinct text markers for each template body (matches templates/*.html).
EMPLOYEE_TEMPLATE_MARKER = "Your SOP reading is due"  # fallback below if absent
MANAGER_BATCH_MARKER = "outstanding SOP readings due"
MANAGER_LAST_MARKER = "last automated reminder"


def _is_employee_call(body: str) -> bool:
    # Employee template references reading_url and days_left=3, but the
    # most reliable distinguishing feature is that it does NOT contain
    # either manager-template marker.
    return MANAGER_BATCH_MARKER not in body and MANAGER_LAST_MARKER not in body


def test_employee_email_sent_at_3_days_out(db, seeded_company):
    """3-day-out reading w/ no manager → 1 employee email sent."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(3)
    )
    reader = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader)  # no manager
    _make_reading(db, seeded_company, reader, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    # At least one call to the employee's email.
    recipients = [c.args[0] for c in mock_task.delay.call_args_list]
    assert reader.email in recipients

    # Confirm the call was an employee template (not manager_*).
    employee_calls = [
        c
        for c in mock_task.delay.call_args_list
        if c.args[0] == reader.email and _is_employee_call(c.args[2])
    ]
    assert len(employee_calls) >= 1


def test_manager_batched_email_at_3_days_out(db, seeded_company):
    """2 readers sharing 1 manager → 2 employee emails + 1 manager-batched email."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(3)
    )

    # Manager user + employee.
    mgr_user = _make_user(db, seeded_company)
    mgr_emp = _make_employee(db, seeded_company, mgr_user)

    reader1 = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader1, manager_employee=mgr_emp)
    _make_reading(db, seeded_company, reader1, doc, version)

    reader2 = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader2, manager_employee=mgr_emp)
    _make_reading(db, seeded_company, reader2, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    recipients = [c.args[0] for c in mock_task.delay.call_args_list]

    # Both employees emailed.
    assert recipients.count(reader1.email) >= 1
    assert recipients.count(reader2.email) >= 1

    # Manager receives exactly one batched email (manager template marker).
    mgr_batched = [
        c
        for c in mock_task.delay.call_args_list
        if c.args[0] == mgr_user.email and MANAGER_BATCH_MARKER in c.args[2]
    ]
    assert len(mgr_batched) == 1


def test_manager_last_warning_at_1_day_out(db, seeded_company):
    """1-day-out reading → manager receives sop_reminder_manager_last email."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(1)
    )
    mgr_user = _make_user(db, seeded_company)
    mgr_emp = _make_employee(db, seeded_company, mgr_user)

    reader = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader, manager_employee=mgr_emp)
    _make_reading(db, seeded_company, reader, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    mgr_last_calls = [
        c
        for c in mock_task.delay.call_args_list
        if c.args[0] == mgr_user.email and MANAGER_LAST_MARKER in c.args[2]
    ]
    assert len(mgr_last_calls) == 1


def test_no_email_for_read_status_read(db, seeded_company):
    """Reading already 'read' → no reminder email."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(3)
    )
    reader = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader)
    _make_reading(
        db,
        seeded_company,
        reader,
        doc,
        version,
        read_status=SopReadingStatus.read,
        status=SopReadingStatusLabel.old,
    )

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    recipients = [c.args[0] for c in mock_task.delay.call_args_list]
    assert reader.email not in recipients


def test_no_email_outside_3d_or_1d_windows(db, seeded_company):
    """5-days-out reading → no reminder email."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(5)
    )
    reader = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader)
    _make_reading(db, seeded_company, reader, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    recipients = [c.args[0] for c in mock_task.delay.call_args_list]
    assert reader.email not in recipients


def test_idempotent_within_same_day(db, seeded_company):
    """Running twice on the same day sends zero new emails the second time."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(3)
    )
    reader = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader)
    _make_reading(db, seeded_company, reader, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task_1:
        sop_daily_reconciliation()
    first_run_calls = len(mock_task_1.delay.call_args_list)
    assert first_run_calls >= 1

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task_2:
        sop_daily_reconciliation()
    second_run_calls = len(mock_task_2.delay.call_args_list)
    assert second_run_calls == 0


def test_email_skipped_when_reader_has_no_user_email(db, seeded_company):
    """User row with empty email → no email sent for that reading."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(3)
    )
    reader = _make_user(db, seeded_company, email="")
    _make_employee(db, seeded_company, reader)
    _make_reading(db, seeded_company, reader, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    recipients = [c.args[0] for c in mock_task.delay.call_args_list]
    assert "" not in recipients
    assert reader.email not in recipients


def test_3d_reading_with_no_manager_still_emails_employee(db, seeded_company):
    """Employee with manager_id=None → employee email is sent; no manager batch."""
    doc, version, _dt = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_eff_dt(3)
    )
    reader = _make_user(db, seeded_company)
    _make_employee(db, seeded_company, reader)  # no manager
    _make_reading(db, seeded_company, reader, doc, version)

    with patch("api.v1.sop_tracker.services.email.send_email_task") as mock_task:
        sop_daily_reconciliation()

    recipients = [c.args[0] for c in mock_task.delay.call_args_list]
    # Employee got their email.
    assert reader.email in recipients
    # No manager-batched call surfaced.
    manager_batched = [
        c for c in mock_task.delay.call_args_list if MANAGER_BATCH_MARKER in c.args[2]
    ]
    assert manager_batched == []
