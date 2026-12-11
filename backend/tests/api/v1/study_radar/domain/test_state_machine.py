"""The transition table (spec 5.1, 3.3).

The point of these tests is exhaustiveness: every ordered pair of states is
either in the table and reachable, or absent and rejected. The legacy system
allowed arbitrary writes to ``state``, so "which moves are legal" was whatever
the last ``write()`` override happened to permit.
"""

import itertools

import pytest

from api.v1.study_radar.domain.errors import DomainError
from api.v1.study_radar.domain.state_machine import (
    TERMINAL_STATES,
    TRANSITIONS,
    SignatureMeaning,
    StudyState,
    TransitionContext,
    allowed_targets,
    validate_transition,
)

#: A caller holding everything, so permission never masks a precondition test.
ALL_VERBS = frozenset(t.required_permission for t in TRANSITIONS.values())

#: A context in which every precondition is satisfied.
SATISFIED = TransitionContext(
    sale_order_linked=True,
    costing_provided=True,
    numbering_parts_set=True,
    study_number_set=True,
    study_director_assigned=True,
    completed_status_codes=frozenset(
        {
            "uninitiated",
            "protocol_issued",
            "experimental",
            "report_typing",
            "unaudited_draft_report_delivered",
            "draft_report_delivered",
        }
    ),
    started_status_codes=frozenset({"uninitiated", "protocol_issued", "experimental"}),
)


# ── Exhaustive coverage of the pair space ─────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "target"),
    [p for p in itertools.product(StudyState, StudyState) if p in TRANSITIONS],
)
def test_every_pair_in_the_table_is_reachable(source, target):
    transition = validate_transition(source, target, SATISFIED, ALL_VERBS)
    assert transition.source is source
    assert transition.target is target


@pytest.mark.parametrize(
    ("source", "target"),
    [p for p in itertools.product(StudyState, StudyState) if p not in TRANSITIONS],
)
def test_every_pair_absent_from_the_table_is_rejected(source, target):
    """Reject by default -- this is the property the legacy system lacked."""
    with pytest.raises(DomainError) as exc:
        validate_transition(source, target, SATISFIED, ALL_VERBS)
    assert exc.value.code == "transition.not_allowed"
    assert exc.value.status_hint == 409


@pytest.mark.parametrize("state", list(StudyState))
def test_a_state_cannot_transition_to_itself(state):
    """A same-state no-op is not silently accepted; it is not in the table."""
    assert (state, state) not in TRANSITIONS


# ── Shape of the lifecycle ────────────────────────────────────────────────────


def test_the_happy_path_walks_end_to_end():
    path = [
        StudyState.new,
        StudyState.negotiation,
        StudyState.blue_sky,
        StudyState.won,
        StudyState.uninitiated,
        StudyState.protocol_issued,
        StudyState.experimental,
        StudyState.report_typing,
        StudyState.unaudited_draft_report_delivered,
        StudyState.draft_report_delivered,
        StudyState.final_report_delivered,
        StudyState.completed,
    ]
    for source, target in itertools.pairwise(path):
        validate_transition(source, target, SATISFIED, ALL_VERBS)


@pytest.mark.parametrize("state", [s for s in StudyState if s not in TERMINAL_STATES])
def test_cancellable_from_every_non_terminal_state(state):
    validate_transition(state, StudyState.cancelled, SATISFIED, ALL_VERBS)


@pytest.mark.parametrize("state", [s for s in StudyState if s not in TERMINAL_STATES])
def test_archivable_from_every_non_terminal_state(state):
    """Archiving does not wait for the end of the ladder -- a study can be
    shelved from wherever it is, unconditionally (see
    test_archiving_has_no_precondition_to_trap_a_study)."""
    validate_transition(state, StudyState.completed, SATISFIED, ALL_VERBS)


@pytest.mark.parametrize("state", sorted(TERMINAL_STATES, key=lambda s: s.value))
def test_terminal_states_have_no_exits(state):
    assert allowed_targets(state) == ()


def test_a_study_cannot_skip_a_stage():
    with pytest.raises(DomainError):
        validate_transition(
            StudyState.won, StudyState.experimental, SATISFIED, ALL_VERBS
        )


def test_a_study_cannot_move_backwards():
    with pytest.raises(DomainError):
        validate_transition(
            StudyState.experimental, StudyState.protocol_issued, SATISFIED, ALL_VERBS
        )


def test_a_cancelled_study_cannot_be_revived_through_the_table():
    assert allowed_targets(StudyState.cancelled) == ()


# ── Permissions ───────────────────────────────────────────────────────────────


def test_missing_permission_is_forbidden_not_merely_invalid():
    with pytest.raises(DomainError) as exc:
        validate_transition(
            StudyState.new, StudyState.negotiation, SATISFIED, frozenset()
        )
    assert exc.value.code == "transition.forbidden"
    assert exc.value.status_hint == 403


def test_permission_is_checked_before_preconditions():
    """Otherwise the error message leaks study state to someone with no rights
    to the transition at all."""
    empty = TransitionContext()
    with pytest.raises(DomainError) as exc:
        validate_transition(StudyState.new, StudyState.negotiation, empty, frozenset())
    assert exc.value.code == "transition.forbidden"


def test_pair_validity_is_checked_before_permission():
    with pytest.raises(DomainError) as exc:
        validate_transition(
            StudyState.new, StudyState.experimental, SATISFIED, frozenset()
        )
    assert exc.value.code == "transition.not_allowed"


@pytest.mark.parametrize(
    ("source", "target", "verb"),
    [
        (StudyState.new, StudyState.negotiation, "manage_pipeline"),
        (StudyState.protocol_issued, StudyState.experimental, "manage_operations"),
        (
            StudyState.unaudited_draft_report_delivered,
            StudyState.draft_report_delivered,
            "quality_review",
        ),
        (
            StudyState.draft_report_delivered,
            StudyState.final_report_delivered,
            "approve_report",
        ),
        (StudyState.final_report_delivered, StudyState.completed, "archive_study"),
    ],
)
def test_each_transition_names_its_verb(source, target, verb):
    assert TRANSITIONS[(source, target)].required_permission == verb


# ── Preconditions ─────────────────────────────────────────────────────────────


def test_negotiation_needs_a_quotation():
    ctx = TransitionContext(sale_order_linked=False)
    with pytest.raises(DomainError) as exc:
        validate_transition(StudyState.new, StudyState.negotiation, ctx, ALL_VERBS)
    assert exc.value.code == "transition.precondition_failed"


def test_won_needs_the_parts_a_study_number_is_built_from():
    ctx = TransitionContext(numbering_parts_set=False)
    with pytest.raises(DomainError) as exc:
        validate_transition(StudyState.blue_sky, StudyState.won, ctx, ALL_VERBS)
    assert "study code, species and site" in exc.value.message


def test_uninitiated_needs_a_study_director():
    ctx = TransitionContext(study_director_assigned=False)
    with pytest.raises(DomainError) as exc:
        validate_transition(StudyState.won, StudyState.uninitiated, ctx, ALL_VERBS)
    assert "study director" in exc.value.message


def test_experimental_needs_the_protocol_milestones_complete():
    ctx = TransitionContext(completed_status_codes=frozenset())
    with pytest.raises(DomainError) as exc:
        validate_transition(
            StudyState.protocol_issued, StudyState.experimental, ctx, ALL_VERBS
        )
    assert "protocol_issued" in exc.value.message


def test_archiving_has_no_precondition_to_trap_a_study():
    """Archiving used to be gated on open invoice-schedule lines; that gate is
    gone, so a study can be shelved regardless of what's still unbilled --
    same unconditional shape as cancelling."""
    empty = TransitionContext()
    for state in StudyState:
        if state in TERMINAL_STATES:
            continue
        validate_transition(state, StudyState.completed, empty, ALL_VERBS)


def test_force_does_not_bypass_a_non_overridable_precondition():
    """force is scoped to the transitions that declare themselves overridable;
    it is not a master key."""
    ctx = TransitionContext(study_director_assigned=False, force=True)
    with pytest.raises(DomainError):
        validate_transition(StudyState.won, StudyState.uninitiated, ctx, ALL_VERBS)


def test_cancellation_has_no_precondition_to_trap_a_study():
    """A study that cannot be cancelled is a study that cannot be cleaned up."""
    empty = TransitionContext()
    for state in StudyState:
        if state in TERMINAL_STATES:
            continue
        validate_transition(state, StudyState.cancelled, empty, ALL_VERBS)


# ── Regulated-change metadata ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "target", "meaning"),
    [
        (
            StudyState.won,
            StudyState.uninitiated,
            SignatureMeaning.study_director_assignment,
        ),
        (
            StudyState.uninitiated,
            StudyState.protocol_issued,
            SignatureMeaning.protocol_issue,
        ),
        (
            StudyState.draft_report_delivered,
            StudyState.final_report_delivered,
            SignatureMeaning.report_approval,
        ),
    ],
)
def test_regulated_transitions_require_a_signature(source, target, meaning):
    assert TRANSITIONS[(source, target)].required_signature is meaning


def test_every_signed_transition_also_requires_a_reason():
    """A signature without a recorded reason is half an audit record."""
    for transition in TRANSITIONS.values():
        if transition.required_signature is not None:
            assert transition.requires_reason, transition


def test_every_cancellation_requires_a_reason():
    for (source, target), transition in TRANSITIONS.items():
        if target is StudyState.cancelled:
            assert transition.requires_reason, source


def test_the_table_cannot_be_mutated_at_runtime():
    with pytest.raises(TypeError):
        TRANSITIONS[(StudyState.new, StudyState.completed)] = None  # type: ignore[index]


def test_side_effects_are_named_not_callables():
    """Strings keep the domain layer free of imports from the services it
    triggers; the dispatch table lives in services/transitions.py."""
    for transition in TRANSITIONS.values():
        assert all(isinstance(name, str) for name in transition.side_effects)
