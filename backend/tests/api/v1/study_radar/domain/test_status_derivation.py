"""Status derivation from milestones (spec 5.1).

The rule: the status of the earliest-sequenced milestone with no actual
completion date; if all are complete, the status of the last-sequenced completed
one. The legacy implementation mixed ``!= True`` and ``== False`` comparisons
against a date field, so the cases below are written to pin the behaviour
unambiguously.
"""

from datetime import date
from uuid import UUID, uuid4

from api.v1.study_radar.domain.status_derivation import (
    MilestoneFact,
    derive_current_status,
)

UNINITIATED = uuid4()
PROTOCOL = uuid4()
EXPERIMENTAL = uuid4()
REPORTING = uuid4()

DONE = date(2026, 3, 1)


def m(status_id: UUID, sequence: int, completed: date | None) -> MilestoneFact:
    return MilestoneFact(
        milestone_id=uuid4(),
        status_id=status_id,
        sequence=sequence,
        date_actual_completion=completed,
    )


def test_no_milestones_derives_nothing():
    """None means "cannot derive", not "finished" -- a study with no milestones
    yet is a real state the data-quality screen reports (spec 9.10)."""
    assert derive_current_status([]) is None


def test_single_incomplete_milestone():
    assert derive_current_status([m(UNINITIATED, 1, None)]) == UNINITIATED


def test_earliest_incomplete_wins_even_when_a_later_one_is_complete():
    """Out-of-order completion is normal: a technician can finish a downstream
    activity early. The study is still held at the earliest open one."""
    milestones = [
        m(UNINITIATED, 1, None),
        m(PROTOCOL, 2, DONE),
        m(EXPERIMENTAL, 3, None),
    ]
    assert derive_current_status(milestones) == UNINITIATED


def test_input_order_does_not_matter():
    milestones = [
        m(EXPERIMENTAL, 3, None),
        m(PROTOCOL, 2, None),
        m(UNINITIATED, 1, DONE),
    ]
    assert derive_current_status(milestones) == PROTOCOL


def test_all_complete_derives_the_last_sequenced():
    milestones = [
        m(UNINITIATED, 1, DONE),
        m(PROTOCOL, 2, DONE),
        m(REPORTING, 4, DONE),
        m(EXPERIMENTAL, 3, DONE),
    ]
    assert derive_current_status(milestones) == REPORTING


def test_completion_date_is_the_only_completeness_signal():
    """A milestone is incomplete iff date_actual_completion is None. A start
    date, however recent, does not make it complete."""
    milestones = [
        m(UNINITIATED, 1, DONE),
        m(EXPERIMENTAL, 2, None),
    ]
    assert derive_current_status(milestones) == EXPERIMENTAL


def test_a_far_future_completion_date_still_counts_as_complete():
    """Derivation asks whether the date is set, never whether it has passed --
    the legacy date/boolean confusion is exactly what produced the opposite."""
    milestones = [m(UNINITIATED, 1, date(2099, 1, 1)), m(PROTOCOL, 2, None)]
    assert derive_current_status(milestones) == PROTOCOL


def test_duplicate_sequences_derive_stably():
    """Two milestones sharing a sequence is a misconfiguration, but it must not
    make the derived status depend on row order."""
    a = m(UNINITIATED, 1, None)
    b = m(PROTOCOL, 1, None)
    assert derive_current_status([a, b]) == derive_current_status([b, a])


def test_all_complete_with_duplicate_top_sequence_is_stable():
    a = m(REPORTING, 9, DONE)
    b = m(EXPERIMENTAL, 9, DONE)
    assert derive_current_status([a, b]) == derive_current_status([b, a])
