"""Timing phrases from real designs → rules."""

from __future__ import annotations

import pytest

from api.v1.facility.planner.engine.selectors import parse_selector
from api.v1.facility.planner.engine.timing import parse_timing


def kinds(text, **kw):
    return [
        (r.kind, r.days, r.slots, r.relation, r.timepoints, r.window)
        for r in parse_timing(text, **kw).rules
    ]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Twice Daily (AM/PM)", [("daily", [], ["AM", "PM"], "", [], [])]),
        ("Prior to first day of dosing", [("days", [1], [], "predose", [], [])]),
        (
            "Will be collected prior to dose administration on Days 1and 7.",
            [("days", [1, 7], [], "predose", [], [])],
        ),
        (
            "Pretest, prior to first dose and weekly thereafter",
            [
                ("pretest", [], [], "", [], []),
                ("days", [1], [], "predose", [], []),
                ("weekly", [], [], "", [], []),
            ],
        ),
        (
            "Pretest, prior to each dose and 1-2 hours post dose daily",
            [
                ("pretest", [], [], "", [], []),
                ("each_dose", [], [], "predose", [], []),
                ("each_dose", [], [], "postdose", [], [1.0, 2.0]),
            ],
        ),
        (
            "Prior to study start and once at the end of the study",
            [("pretest", [], [], "", [], []), ("end", [], [], "", [], [])],
        ),
        (
            "pretest and on day of each scheduled necropsy",
            [("pretest", [], [], "", [], []), ("necropsy", [], [], "", [], [])],
        ),
        (
            "following the final day 7 collections",
            [("after_day", [7], [], "after_collections", [], [])],
        ),
        (
            "Dose Formulation samples will be collected on Day 1 and from final week.",
            [("days", [1], [], "", [], []), ("near_end_dosing", [], [], "", [], [])],
        ),
    ],
)
def test_phrases(text, expected):
    assert kinds(text) == expected


def test_time_points_then_days_are_separate():
    rules = parse_timing(
        "at 15-minutes post-dose, 4- and 24-hours post-dose and on Days 4 and 7"
    ).rules
    assert ("days", [4, 7]) in [(r.kind, r.days) for r in rules]
    tp = next(r for r in rules if r.timepoints)
    assert tp.timepoints == [0.25, 4.0, 24.0] and tp.days == [1]


def test_days_then_time_point_count():
    t = parse_timing(
        "collected on Day 1 and 91 from TK animals at 6 time points, Groups 2-5 and 1 time point Group 1"
    )
    assert t.rules[0].days == [1, 91] and [n for n, _ in t.timepoint_counts] == [6, 1]


def test_non_collection_days():
    t = parse_timing("At each sample collection and once daily on non-collection days.")
    daily = next(r for r in t.rules if r.kind == "daily")
    assert daily.except_collection_days and any(
        r.kind == "each_collection" for r in t.rules
    )


def test_hours_from_a_table_header():
    t = parse_timing(
        "Predose, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0 and 24h", hours_default=True
    )
    assert t.timepoints == ["pre", 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 24.0]


@pytest.mark.parametrize(
    "text,field,value",
    [
        ("Three animals per per group will have blood collected", "n_per_group", 3),
        ("from 3/sex/groups at 6 time points", "n_per_sex_group", 3),
        ("from TK assigned animals", "cohorts", ["tk"]),
        ("on main study animals on day of scheduled necropsies", "cohorts", ["main"]),
        (
            "Predose, near end of dosing- test systems (excluding TK animals)",
            "exclude_cohorts",
            ["tk"],
        ),
        ("(Group 1 and Groups 3-5)", "groups", [1, 3, 4, 5]),
    ],
)
def test_selectors(text, field, value):
    sel, _ = parse_selector(text, 5)
    assert getattr(sel, field) == value


def test_group_range_typo_is_flagged():
    sel, problems = parse_selector("6/sex/ TK groups 2-45", 5)
    assert sel.groups == [2, 3, 4, 5] and problems


def rules(text):
    return parse_timing(text).rules


def test_weeks_and_week_notes():
    r = rules(
        "Predose, week 13 (13 weeks test systems only) and week 39 (remaining test systems)"
    )
    w = next(x for x in r if x.kind == "weeks")
    assert w.weeks == [13, 39] and w.day_who[13] == ["13 weeks test systems only"]


def test_day_notes():
    r = rules(
        "blood collected on Days 1 (all animals), 28 (assigned animals) and 91 at 8 timepoints up to 24 hours post dose"
    )
    d = next(x for x in r if x.kind == "days")
    assert d.days == [1, 28, 91] and d.day_who == {
        1: ["all animals"],
        28: ["assigned animals"],
    }
    assert (
        parse_timing("at 8 timepoints up to 24 hours post dose").timepoints == []
    )  # "up to" is not a time point


@pytest.mark.parametrize(
    "text,kind,check",
    [
        ("Every other day", "every", lambda r: r.every_n == 2),
        ("every 3 days", "every", lambda r: r.every_n == 3),
        (
            "Once weekly during the recovery phase",
            "weekly",
            lambda r: r.phase == "recovery",
        ),
        (
            "Daily from Day 1 through Day 28",
            "days",
            lambda r: r.days == list(range(1, 29)),
        ),
        (
            "Approximately 1-hour post each dose",
            "each_dose",
            lambda r: r.every_dose and r.timepoints == [1.0],
        ),
        (
            "once during the acclimation phase and prior to the primary necropsy",
            "necropsy",
            lambda r: r.start == "primary",
        ),
        (
            "collected from the first, mid-point and last preparation",
            "preparations",
            lambda r: r.which == ["first", "mid", "last"],
        ),
        ("Pretest and at Week 13", "weeks", lambda r: r.weeks == [13]),
        (
            "All test systems assigned to necropsy for hematology",
            "necropsy",
            lambda r: True,
        ),
    ],
)
def test_more_vocabulary(text, kind, check):
    r = next(x for x in rules(text) if x.kind == kind)
    assert check(r)


def test_partly_understood_is_flagged():
    t = parse_timing("pre-treatment and 39 post first dose near Tmax")
    assert t.partial and "39" in t.leftover
    assert not parse_timing("Twice Daily (AM/PM)").partial
