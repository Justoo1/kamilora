"""Deriving a study's fine-grained status from its milestones.

The rule, from the legacy system:

    The status of the earliest-sequenced milestone that has no actual
    completion date; if all are complete, the status of the last-sequenced
    completed milestone.

The legacy implementation (``study.py:get_status_based_on_milestones``) mixes
``!= True`` and ``== False`` comparisons against a *date* field, which is why it
is hard to follow — and it is dead code besides, its only caller having been
commented out. Here a milestone is incomplete iff ``date_actual_completion is
None``. No truthiness, no comparison against booleans.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID


@dataclass(frozen=True)
class MilestoneFact:
    """The only three things status derivation needs from a milestone.

    Built by ``services/milestones.py`` from ORM rows; kept as a frozen
    dataclass so this module never touches a Session.
    """

    milestone_id: UUID
    status_id: UUID
    sequence: int
    date_actual_completion: date | None

    @property
    def is_complete(self) -> bool:
        return self.date_actual_completion is not None


def derive_current_status(milestones: list[MilestoneFact]) -> UUID | None:
    """Return the status a study is currently in, or ``None``.

    ``None`` means "cannot be derived" — the study has no milestones at all.
    That is distinct from "the study is finished", which returns the last
    completed milestone's status.

    Ties on ``sequence`` are broken by ``milestone_id`` so the result is stable
    across calls and across processes; two milestones sharing a sequence would
    otherwise derive different statuses depending on row order.
    """
    if not milestones:
        return None

    incomplete = [m for m in milestones if not m.is_complete]
    if incomplete:
        earliest = min(incomplete, key=lambda m: (m.sequence, str(m.milestone_id)))
        return earliest.status_id

    latest = max(milestones, key=lambda m: (m.sequence, str(m.milestone_id)))
    return latest.status_id
