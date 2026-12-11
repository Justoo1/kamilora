"""Count checks: the typo rule (a stated total that is the computed one with digits swapped or
one digit off is shown as a likely typo). The checks against real designs were removed with the
company's designs (owner, 2026-11-24); the protocol and escalation tests still read invented
designs end to end."""

from __future__ import annotations

from api.v1.facility.planner.engine import checks


def test_typo_rule():
    assert (
        checks._typo(1334, 1344)
        and checks._typo(1434, 1344)
        and checks._typo(134, 1344)
    )
    assert not checks._typo(420, 414) and not checks._typo(1000, 200)
