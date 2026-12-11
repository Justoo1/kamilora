"""Sprint 7 hardening (ERP-622): automates what Sprint 4's manual smoke test
proved by hand — ``tasks.escalation_sweep()`` run twice against the same
overdue Deviation + CAPA fixture notifies exactly once, not twice, on the
same day. Direct regression test for the ``last_escalation_sent_at`` throttle:
if it stops being set/checked, the second run's assertion catches it.

Rows are built directly via the ORM, bypassing the state machine/HTTP layer —
this task only needs a non-terminal state and a past-due date, not a real
lifecycle walk. ``CELERY_TASK_ALWAYS_EAGER`` is already set in
``tests/conftest.py``, so ``escalation_sweep`` is just a plain callable here,
same as ``sop_tracker``'s own reconciliation task tests.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from api.v1.deviation_tracker.domain.state_machine import (
    CapaState,
    DeviationRecordType,
    DeviationState,
)
from api.v1.deviation_tracker.models import Capa, Deviation
from api.v1.deviation_tracker.tasks import escalation_sweep


def _make_overdue_deviation(db, seeded_company):
    deviation = Deviation(
        company_id=seeded_company.id,
        deviation_number=f"DEV-ESC-{uuid.uuid4().hex[:8]}",
        record_type=DeviationRecordType.deviation,
        description="Overdue deviation fixture for escalation sweep test.",
        state=DeviationState.in_progress,
        due_date=date.today() - timedelta(days=1),
        last_escalation_sent_at=None,
    )
    db.add(deviation)
    db.commit()
    db.refresh(deviation)
    return deviation


def _make_overdue_capa(db, seeded_company, *, deviation_id):
    capa = Capa(
        company_id=seeded_company.id,
        capa_number=f"CAPA-ESC-{uuid.uuid4().hex[:8]}",
        deviation_id=deviation_id,
        problem_description="Overdue CAPA fixture for escalation sweep test.",
        state=CapaState.in_progress,
        target_completion_date=date.today() - timedelta(days=1),
        last_escalation_sent_at=None,
    )
    db.add(capa)
    db.commit()
    db.refresh(capa)
    return capa


def test_escalation_sweep_notifies_once_then_is_throttled_same_day(db, seeded_company):
    # A CAPA needs a linked Deviation to satisfy its required FK — this one
    # has no due_date of its own, so it is never itself swept (the sweep's
    # own query filters out a null due_date before it ever reaches the
    # non-terminal-state / throttle checks).
    deviation_for_capa = Deviation(
        company_id=seeded_company.id,
        deviation_number=f"DEV-ESC-{uuid.uuid4().hex[:8]}",
        record_type=DeviationRecordType.deviation,
        description="Support row for the CAPA FK — not itself swept.",
        state=DeviationState.draft,
        due_date=None,
    )
    db.add(deviation_for_capa)
    db.commit()
    db.refresh(deviation_for_capa)

    deviation = _make_overdue_deviation(db, seeded_company)
    capa = _make_overdue_capa(db, seeded_company, deviation_id=deviation_for_capa.id)

    first_result = escalation_sweep()
    assert first_result["deviations_notified"] == 1, first_result
    assert first_result["capas_notified"] == 1, first_result

    db.expire_all()
    db.refresh(deviation)
    db.refresh(capa)
    assert deviation.last_escalation_sent_at is not None
    assert capa.last_escalation_sent_at is not None
    first_deviation_notified_at = deviation.last_escalation_sent_at
    first_capa_notified_at = capa.last_escalation_sent_at

    second_result = escalation_sweep()
    assert second_result["deviations_notified"] == 0, second_result
    assert second_result["capas_notified"] == 0, second_result

    db.expire_all()
    db.refresh(deviation)
    db.refresh(capa)
    # Not re-notified: the throttle timestamp is untouched by the second run.
    assert deviation.last_escalation_sent_at == first_deviation_notified_at
    assert capa.last_escalation_sent_at == first_capa_notified_at
