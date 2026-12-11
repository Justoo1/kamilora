"""Owner, 2026-11-26: a post-dose sample is due a fixed time after EACH animal's dose, and the
animals are dosed one after another (group 1 first), so the sampling task lasts until the last
animal dosed has been sampled (``Task.span_min``), and the necropsy waits for it."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from api.v1.facility.planner.engine.expand import schedule
from api.v1.facility.planner.engine.reader import read

SYN = Path(__file__).parent / "synthetic"


def _tasks(name):
    m = read((SYN / name).read_text(encoding="utf-8"), name)[1]
    return schedule(m, date(2027, 1, 11))


def _end(t):
    return t.start + timedelta(minutes=max(t.minutes, t.span_min))


def test_dog_samples_last_until_the_last_dog_dosed_is_sampled():
    tasks = _tasks(
        "s5_dog_oral_tk.html"
    )  # 4 groups x 4 dogs, dosed from 09:00, 5 min each
    pk = {
        t.detail: t
        for t in tasks
        if t.key == "blood_pk" and t.date == date(2027, 1, 11)
    }
    one_h = pk["1 h post dose"]
    assert (
        one_h.start == datetime(2027, 1, 11, 10, 0) and one_h.minutes == 58
    )  # 10 + 3 min x 16 dogs
    # The first dog is dosed at 09:00, the 16th at 09:00 + 15 x 5 min = 10:15: sampled 11:15-11:18.
    assert one_h.span_min == 78 and _end(one_h) == datetime(2027, 1, 11, 11, 18)
    day2 = next(
        t for t in tasks if t.key == "blood_pk" and t.detail == "24 h post dose"
    )
    assert day2.span_min == 78  # follows Day 1's dose
    assert all(t.span_min == 0 for t in tasks if t.key != "blood_pk")


def test_rat_samples_already_cover_the_dosing():
    for t in _tasks("s3_rat_oral_escalation.html") + _tasks(
        "s4_rat_pk_per_timepoint.html"
    ):
        if t.key == "blood_pk" and t.span_min:
            assert (
                t.span_min <= t.minutes + 30
            )  # rats are bled slower than they are dosed
