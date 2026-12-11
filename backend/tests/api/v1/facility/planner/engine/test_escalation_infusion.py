"""Dose escalation and infusion. No real designs of these kinds exist yet, so these use synthetic
designs written from typical nonclinical phrasing (tests/synthetic, see README.txt)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from api.v1.facility.planner.engine.expand import sample_count, schedule
from api.v1.facility.planner.engine.reader import read
from api.v1.facility.planner.engine.timing import parse_timing

SYN = Path(__file__).parent / "synthetic"


def load(name):
    return read((SYN / name).read_text(encoding="utf-8"), name)[1]


def q(m, text):
    return [x for x in m.questions if text.lower() in x.text.lower()]


def test_dog_escalation_with_infusion_and_two_phases():
    m = load("s1_dog_escalation_infusion.html")
    assert m.phases == {"1": [1], "2": [2]}
    p1 = m.regimen_for(1)
    assert [(st.first_day, st.dose.text) for st in p1.steps] == [
        (1, "10 mg/kg"),
        (4, "30 mg/kg"),
        (8, "100 mg/kg"),
        (11, "300 mg/kg"),
    ]
    assert (
        p1.infusion.duration_h == 1
        and p1.washout_days == 3
        and "tolerated" in p1.conditional
    )
    # Phase 2 Day 1 = 7 days after the last Phase 1 dose (Day 11) = Study Day 18; dosed Days 18-24.
    assert m.regimen_for(2).days == list(range(18, 25)) and m.group_start(2) == 18
    ends = {c.key: (c.end_day, c.end_kind) for c in m.cohorts}
    assert ends == {
        "main_phase1": (12, "transfer"),
        "main_phase2": (25, "necropsy"),
    }  # "Day 8 of Phase 2"
    assert q(m, "Phase 2 Day 1 is set to Study Day 18")
    assert (
        len(q(m, "minimum 3-day washout")) == 2
    )  # Days 1->4 and 8->11 leave only 2 days between doses
    assert all(c.ok for c in m.checks)  # n=128: 2 x 4 days x 8 + 4 x 2 days x 8
    tasks = schedule(m, date(2027, 1, 11))
    day1 = [
        (t.start.strftime("%H:%M"), t.detail)
        for t in tasks
        if t.key == "blood_pk" and t.day == 1
    ]
    assert day1[:4] == [
        ("08:30", "pre-dose"),
        ("10:00", "end of infusion"),
        ("10:30", "30 min after end of infusion"),
        ("11:00", "1 h after end of infusion"),
    ]
    dose = [t for t in tasks if t.key == "dosing" and t.day == 4][0]
    assert (
        dose.detail == "30 mg/kg"
        and dose.occupancy_min == 60
        and dose.equipment == {"infusion pump": 2}
    )
    assert [t.day for t in tasks if t.key == "escalation_decision"] == [3, 7, 10]
    assert (
        min(t.day for t in tasks if 2 in t.groups and t.key == "mortality") == 4
    )  # Phase 2 dogs arrive 14 days before
    nec = next(t for t in tasks if t.kind == "terminal")
    # After the 24 h samples: the last dog's ends 10:00 + 3 x 5 min + 3 min = 10:18, so the usual
    # 30 min after the first sample (10:30) still applies (owner's check, 2026-11-26).
    assert nec.start.strftime("%H:%M") == "10:30"


def test_rat_continuous_infusion():
    m = load("s2_rat_continuous_infusion.html")
    inf = m.regimens[0].infusion
    assert inf.continuous and inf.rate == "2 ml/kg/h"
    assert all(c.ok for c in m.checks)
    tasks = schedule(m, date(2027, 1, 11))
    assert [t.day for t in tasks if t.key == "catheter_surgery"] == [-7]
    assert (
        min(t.day for t in tasks) == -14
    )  # animals arrive and acclimate before surgery
    assert [t.day for t in tasks if t.key == "catheter_patency"] == [-6, -4, -2]
    assert {t.day for t in tasks if t.key == "infusion_start"} == {1} and {
        t.day for t in tasks if t.key == "infusion_stop"
    } == {15}
    assert not [
        t for t in tasks if t.key == "dosing"
    ]  # no daily dosing tasks for a continuous infusion
    assert (
        len([t for t in tasks if t.key == "infusion_checks" and t.day == 5]) == 3
    )  # daily + twice daily


def test_rat_oral_escalation_every_3_days():
    m = load("s3_rat_oral_escalation.html")
    steps = m.regimen_for(2).steps
    assert [(s.first_day, s.last_day, s.dose.text) for s in steps] == [
        (1, 3, "50 mg/kg/day"),
        (4, 6, "150 mg/kg/day"),
        (7, 9, "500 mg/kg/day"),
        (10, 12, "1000 mg/kg/day"),
    ]
    assert m.regimen_for(1).days == list(range(1, 13)) and not m.regimen_for(1).steps
    tasks = schedule(m, date(2027, 1, 11))
    g2 = {t.day: t.detail for t in tasks if t.key == "dosing" and t.groups == [2]}
    assert (g2[3], g2[4], g2[12]) == ("50 mg/kg/day", "150 mg/kg/day", "1000 mg/kg/day")
    assert not [t for t in tasks if t.key == "escalation_decision"]  # not conditional


def test_infusion_phrases():
    t = parse_timing(
        "at pre-dose, mid-infusion, at the end of infusion and 0.5, 1 and 2 hours after the end of infusion"
    )
    r = t.rules[0]
    assert r.timepoints == ["pre", "mid", "eoi", 0.5, 1.0, 2.0] and r.anchor == "end"
    t = parse_timing(
        "Femoral vein catheters will be implanted at least 7 days before the start of dosing."
    )
    assert t.rules[0].days == [-7]
    t = parse_timing("Every other day during the pretest period.")
    assert t.rules[0].kind == "every" and t.rules[0].phase == "pretest"


def test_pk_animals_per_time_point():
    """'Groups 2-4 animals (4/animals/time point) ... at 12 timepoints': all three groups, 4 rats bled per time
    point (not all 8). Group 1: 4 rats x 2 timepoints. n = 4x2 + 3x4x12 = 152."""
    m = load("s4_rat_pk_per_timepoint.html")
    pks = [p for p in m.procedures if p.key == "blood_pk"]
    by_groups = {tuple(p.who.groups): p.who.n_per_group for p in pks}
    assert by_groups == {(1,): 4, (2, 3, 4): 4}
    assert sum(sample_count(m, p) for p in pks) == 152
    c = next(c for c in m.checks if c.id.startswith("samples_"))
    assert c.ok and c.stated == 152
