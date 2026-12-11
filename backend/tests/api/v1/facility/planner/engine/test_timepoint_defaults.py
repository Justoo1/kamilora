"""Owner's rules of 2026-11-23: BID is always twice a day and TID three times daily; a design that
gives only how many PK time points there are ("12 timepoints over 24 hours") gets that many
planned times: 15, 30 and 60 minutes after dosing, then the rest spread out for the half-life."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from api.v1.facility.planner.engine import compare, serialize
from api.v1.facility.planner.engine.expand import schedule
from api.v1.facility.planner.engine.reader import _per_day, read
from api.v1.facility.planner.engine.timing import default_timepoints

HERE = Path(__file__).parent / "synthetic"


@pytest.mark.parametrize(
    "text,n",
    [
        ("Oral gavage, BID for 7 days", 2),
        ("b.i.d.", 2),
        ("twice daily", 2),
        ("TID", 3),
        ("t.i.d.", 3),
        ("three times daily", 3),
        ("thrice daily", 3),
        ("QID", 4),
        ("once daily", 1),
    ],
)
def test_doses_a_day(text, n):
    assert _per_day(text.lower()) == n


def test_planned_times():
    assert default_timepoints(12, 24) == [0.25, 0.5, 1, 2, 3, 4, 6, 8, 10, 12, 16, 24]
    assert default_timepoints(8, 24) == [0.25, 0.5, 1, 2, 4, 6, 12, 24]
    assert default_timepoints(6, 24) == [0.25, 0.5, 1, 2, 6, 24]
    assert default_timepoints(3, 24) == [0.25, 0.5, 1]
    assert default_timepoints(10, 72)[-1] == 72
    for n in range(
        1, 25
    ):  # always n times, rising, ending at the span once past the first three
        hs = default_timepoints(n, 24)
        assert len(hs) == n and hs == sorted(set(hs)) and (n <= 3 or hs[-1] == 24)


def test_counted_time_points_are_scheduled_at_planned_times():
    name = "s4_rat_pk_per_timepoint.html"
    m = read((HERE / name).read_text(), name)[1]
    d = serialize.model_to_dict(m)
    pk = [p for p in d["procedures"] if p["key"] == "blood_pk"]
    times = [o for p in pk for o in compare.occasions(p, d)]
    assert (
        "Groups 2-4: Day 1 at 15 min post-dose" in times
        and "Groups 2-4: Day 1 at 24 h post-dose" in times
    )
    assert sum(1 for t in times if t.startswith("Groups 2-4")) == 12
    # Still the stated sample count (4 animals per time point).
    assert all(c.ok for c in m.checks if c.id.startswith("samples"))
    q = next(
        q
        for q in m.questions
        if q.id.startswith("tp_times") and "12 time point" in q.text
    )
    assert q.default == "Use these times" and "15 min, 30 min, 1 h, 2 h" in q.text
    tasks = [
        t
        for t in schedule(m, date(2027, 1, 11))
        if t.key == "blood_pk" and 2 in t.groups
    ]
    assert tasks and all(
        t.start is not None for t in tasks
    )  # real clock times, not "TP3/12"
