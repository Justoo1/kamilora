"""Tests for the review-cycle notifications pass inside sop_daily_reconciliation.

These tests freeze "today" rather than trying to invert
``compute_next_review_date`` (= date_effective + 2y). That formula's
image has month-length gaps (relativedelta clamps day-of-month), so for some
real calendar dates *no* date_effective yields exactly 90 / 30 days until
review — which used to make these tests flaky depending on the run date.
Instead we pin date_effective to a fixed clean value, compute the version's
real next_review_date, and freeze the task's notion of "today" to
``next_review_date - N days`` so ``days_until_review`` is exactly N by
construction, independent of the wall-clock date.
"""

import uuid
from datetime import UTC, datetime, time, timedelta

import api.v1.sop_tracker.tasks as sop_tasks
from api.v1.sop_tracker.models import (
    Document,
    DocumentType,
    SopVersion,
    SopVersionState,
)
from api.v1.sop_tracker.services.reports import compute_next_review_date
from api.v1.sop_tracker.tasks import sop_daily_reconciliation
from api.v1.users.models import User
from core.security import hash_password
from core.validators import company_zone
from tests.api.v1.sop_tracker.conftest import chatter_messages
from tests.conftest import doc_type_sequence_id

# A clean, mid-month effective date — its next_review_date lands on the 15th
# too, well clear of any month-end clamping. The actual value doesn't matter;
# tests derive "today" from the version's computed next_review_date.
_FIXED_EFFECTIVE = datetime(2024, 1, 15, tzinfo=UTC)


def _make_doc_with_effective_version(db, seeded_company, *, date_effective):
    """Insert a Document + DocumentType + approved+is_effective version."""
    suffix = uuid.uuid4().hex[:8]
    owner = User(
        id=uuid.uuid4(),
        email=f"rev_{suffix}@test.com",
        password=hash_password("test-password"),
        company_id=seeded_company.id,
    )
    db.add(owner)
    db.flush()

    dt = DocumentType(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RevType {suffix}",
        code_prefix=f"RV-{suffix}",
        sequence_id=doc_type_sequence_id(db, seeded_company.id, f"RV-{suffix}"),
    )
    db.add(dt)
    db.flush()

    doc = Document(
        id=uuid.uuid4(),
        company_id=seeded_company.id,
        name=f"RevDoc {suffix}",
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
        datetime_approved=date_effective - timedelta(days=14),
        date_effective=date_effective,
        is_effective=True,
    )
    db.add(version)
    db.commit()
    db.refresh(doc)
    db.refresh(version)
    return doc, version, owner


def _count_notifications(db, *, doc_id, phase):
    """Count review-cycle chatter posts on the document thread for a phase
    ('due in 90 days' / 'due in 30 days' / 'overdue')."""
    return len(
        chatter_messages(
            db,
            res_model="sop_documents",
            res_id=doc_id,
            body_contains=f"SOP review {phase}",
        )
    )


def _freeze_today(monkeypatch, day):
    """Freeze the task module's ``datetime.now()`` to UTC midnight on ``day``.

    ``_emit_review_cycle_notifications`` reads ``datetime.now(UTC).date()`` from
    the tasks module, so patching the module-level ``datetime`` controls the
    review-cycle pass's notion of "today" without touching production code.
    """

    frozen = datetime.combine(day, time.min, tzinfo=UTC)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return frozen

    monkeypatch.setattr(sop_tasks, "datetime", _FrozenDatetime)


def _make_review_doc(db, seeded_company):
    """Create a doc + effective version with the fixed effective date and
    return ``(doc, next_review_date)``."""
    doc, version, _ = _make_doc_with_effective_version(
        db, seeded_company, date_effective=_FIXED_EFFECTIVE
    )
    return doc, compute_next_review_date(version, company_zone(db, seeded_company.id))


def test_review_cycle_90d_notification_emits(db, seeded_company, monkeypatch):
    """When today is exactly 90 days before next_review_date, emit due_90d."""
    doc, nrd = _make_review_doc(db, seeded_company)
    _freeze_today(monkeypatch, nrd - timedelta(days=90))

    result = sop_daily_reconciliation()

    assert _count_notifications(db, doc_id=doc.id, phase="due in 90 days") >= 1
    assert result.get("review_notifications_created", 0) >= 1


def test_review_cycle_30d_notification_emits(db, seeded_company, monkeypatch):
    """Today is 30 days before next_review_date → emit due_30d."""
    doc, nrd = _make_review_doc(db, seeded_company)
    _freeze_today(monkeypatch, nrd - timedelta(days=30))

    sop_daily_reconciliation()
    assert _count_notifications(db, doc_id=doc.id, phase="due in 30 days") >= 1


def test_review_cycle_overdue_notification_emits(db, seeded_company, monkeypatch):
    """Today is past next_review_date → emit overdue (days < 0 branch)."""
    doc, nrd = _make_review_doc(db, seeded_company)
    _freeze_today(monkeypatch, nrd + timedelta(days=5))

    sop_daily_reconciliation()
    assert _count_notifications(db, doc_id=doc.id, phase="overdue") >= 1


def test_review_cycle_skipped_when_outside_threshold(db, seeded_company, monkeypatch):
    """Today is 45 days before next_review_date (not 90, not 30, not overdue) → no emit."""
    doc, nrd = _make_review_doc(db, seeded_company)
    _freeze_today(monkeypatch, nrd - timedelta(days=45))

    sop_daily_reconciliation()
    assert _count_notifications(db, doc_id=doc.id, phase="due in 90 days") == 0
    assert _count_notifications(db, doc_id=doc.id, phase="due in 30 days") == 0
    assert _count_notifications(db, doc_id=doc.id, phase="overdue") == 0


def test_review_cycle_is_idempotent_within_cycle(db, seeded_company, monkeypatch):
    """Running the task twice in the same cycle window doesn't double-emit."""
    doc, nrd = _make_review_doc(db, seeded_company)
    _freeze_today(monkeypatch, nrd - timedelta(days=90))

    sop_daily_reconciliation()
    first_count = _count_notifications(db, doc_id=doc.id, phase="due in 90 days")
    assert first_count >= 1

    sop_daily_reconciliation()
    second_count = _count_notifications(db, doc_id=doc.id, phase="due in 90 days")
    assert second_count == first_count, (
        "review-cycle notification emitted twice in same cycle"
    )
