"""The timetable solver on its own: hard rules always hold, soft rules are
met where they can be, and a timetable that can't be made is explained by
the rules that clash."""

import time
from collections import Counter, defaultdict

from api.v1.school.services.timetable_solver import Problem, Task, solve

DAYS = [0, 1, 2, 3, 4]
NAMES = {0: "Monday", 1: "Tuesday", 2: "Wednesday", 3: "Thursday", 4: "Friday"}
# Six periods, a break after the third: doubles fit in 0-1, 1-2, 3-4, 4-5.
PERIODS = ["P1", "P2", "P3", "P4", "P5", "P6"]
ADJACENT = {0, 1, 3, 4}


def _problem(tasks, **extra) -> Problem:
    base = dict(
        days=DAYS,
        periods=PERIODS,
        adjacent=ADJACENT,
        tasks=tasks,
        day_names=NAMES,
        teacher_names={"t1": "Kofi Mensah", "t2": "Efua Owusu", "t3": "Ama Boateng"},
        class_names={"A": "JHS 1A", "B": "JHS 1B"},
        time_limit=10,
        workers=2,
    )
    base.update(extra)
    return Problem(**base)


def _two_classes(**task_extra):
    def t(key, cls, teacher, count, room=None, **kw):
        subject = key.split("-")[0]
        return Task(
            key=key,
            class_key=cls,
            teacher_key=teacher,
            room_key=room,
            count=count,
            subject=subject,
            class_name="JHS 1A" if cls == "A" else "JHS 1B",
            **{**task_extra.get(key, {}), **kw},
        )

    return [
        t("Maths-A", "A", "t1", 5),
        t("English-A", "A", "t2", 5),
        t("Science-A", "A", "t3", 4, room="lab"),
        t("Maths-B", "B", "t1", 5),
        t("English-B", "B", "t2", 5),
        t("Science-B", "B", "t3", 4, room="lab"),
    ]


def _hard_rules_hold(problem: Problem, placements):
    by_task = {t.key: t for t in problem.tasks}
    counts = Counter(k for k, _, _ in placements)
    for t in problem.tasks:
        assert counts[t.key] == t.count, t.key
    seen_class, seen_teacher, seen_room = set(), set(), set()
    per_day = defaultdict(int)
    for k, d, i in placements:
        t = by_task[k]
        assert d in problem.days and 0 <= i < len(problem.periods)
        assert (t.class_key, d, i) not in seen_class
        assert (d, i) not in problem.class_busy.get(t.class_key, set())
        seen_class.add((t.class_key, d, i))
        if t.teacher_key:
            assert (t.teacher_key, d, i) not in seen_teacher
            assert (d, i) not in problem.teacher_busy.get(t.teacher_key, set())
            assert (d, i) not in problem.unavailable.get(t.teacher_key, set())
            seen_teacher.add((t.teacher_key, d, i))
        if t.room_key:
            assert (t.room_key, d, i) not in seen_room
            assert (d, i) not in problem.room_busy.get(t.room_key, set())
            seen_room.add((t.room_key, d, i))
        per_day[(k, d)] += 1
    for (k, d), n in per_day.items():
        pinned = sum(1 for dd, _ in by_task[k].pinned if dd == d)
        assert n + pinned <= problem.max_per_day


def test_places_every_lesson_without_clashes():
    problem = _problem(_two_classes())
    solution = solve(problem)
    assert solution.status == "solved"
    _hard_rules_hold(problem, solution.placements)
    assert solution.report["lessons_placed"] == 28


def test_unavailable_times_busy_cells_and_pins_are_kept_clear():
    tasks = _two_classes()
    # Maths-A has two pinned lessons on Monday, P1 and P2: three to place.
    tasks[0] = Task(
        key="Maths-A",
        class_key="A",
        teacher_key="t1",
        room_key=None,
        count=3,
        pinned=((0, 0), (0, 1)),
        subject="Maths",
        class_name="JHS 1A",
    )
    problem = _problem(
        tasks,
        class_busy={"A": {(0, 0), (0, 1)}},
        teacher_busy={"t1": {(0, 0), (0, 1)}, "t3": {(2, 2)}},
        room_busy={"lab": {(3, 3)}},
        unavailable={"t2": {(d, 0) for d in DAYS}},
    )
    solution = solve(problem)
    assert solution.status == "solved"
    _hard_rules_hold(problem, solution.placements)
    # Monday already has two Maths lessons: none more that day.
    assert not [p for p in solution.placements if p[0] == "Maths-A" and p[1] == 0]
    assert solution.report["pinned_kept"] == 2


def test_double_periods_are_given_and_never_across_a_break():
    tasks = [
        Task(
            key="Science-A",
            class_key="A",
            teacher_key="t3",
            room_key="lab",
            count=4,
            doubles=2,
            subject="Science",
            class_name="JHS 1A",
        ),
        Task(
            key="Maths-A",
            class_key="A",
            teacher_key="t1",
            room_key=None,
            count=5,
            subject="Maths",
            class_name="JHS 1A",
        ),
    ]
    problem = _problem(tasks)
    solution = solve(problem)
    assert solution.status == "solved"
    assert solution.report["doubles_given"] == 2
    assert solution.report["doubles_short"] == []
    science = defaultdict(set)
    for k, d, i in solution.placements:
        if k == "Science-A":
            science[d].add(i)
    pairs = [sorted(cells) for cells in science.values() if len(cells) == 2]
    assert len(pairs) == 2
    for a, b in pairs:
        assert b == a + 1 and a in ADJACENT  # P3-P4 straddles the break
    # Maths spreads: one a day.
    assert Counter(d for k, d, _ in solution.placements if k == "Maths-A") == {
        d: 1 for d in DAYS
    }
    assert solution.report["subjects_crowded"] == []


def test_soft_rules_switched_off_still_solve():
    problem = _problem(
        _two_classes(),
        importance={
            k: "off" for k in ("doubles", "spread", "teacher_gaps", "class_gaps")
        },
    )
    solution = solve(problem)
    assert solution.status == "solved"
    _hard_rules_hold(problem, solution.placements)


def test_a_timetable_that_cannot_be_made_names_the_clashing_rules():
    # Kofi can teach only on Monday (6 periods) but Maths needs 3 lessons and
    # at most 2 may fall on one day.
    tasks = [
        Task(
            key="Maths-A",
            class_key="A",
            teacher_key="t1",
            room_key=None,
            count=3,
            subject="Maths",
            class_name="JHS 1A",
        ),
        Task(
            key="English-A",
            class_key="A",
            teacher_key="t2",
            room_key=None,
            count=4,
            subject="English",
            class_name="JHS 1A",
        ),
    ]
    problem = _problem(
        tasks, unavailable={"t1": {(d, i) for d in DAYS[1:] for i in range(6)}}
    )
    solution = solve(problem)
    assert solution.status == "infeasible"
    assert solution.conflicts == [
        "at most 2 Maths lessons a day in JHS 1A",
        "Kofi Mensah's unavailable times",
        "Maths in JHS 1A (3 periods)",
    ]


def test_gaps_in_teachers_days_are_reported():
    from api.v1.school.services.timetable_solver import report

    task = Task(
        key="Maths-A",
        class_key="A",
        teacher_key="t1",
        room_key=None,
        count=2,
        subject="Maths",
        class_name="JHS 1A",
    )
    problem = _problem([task], max_per_day=2)
    got = report(problem, [("Maths-A", 0, 0), ("Maths-A", 0, 3)])
    assert got["teacher_gaps"] == 2
    assert got["teacher_gap_days"] == [
        "Kofi Mensah on Monday: 2 free periods between lessons"
    ]
    assert got["class_gaps"] == 2
    assert got["subjects_crowded"] == ["Maths in JHS 1A: 2 lessons on Monday"]


def test_a_timetable_with_nothing_to_improve_is_proven_best_at_once():
    """One class, one teacher: a week with no gaps, no crowded days and the
    double given exists, and the solver must know it has found it rather
    than search to the time limit."""
    tasks = [
        Task(
            key="Maths-A",
            class_key="A",
            teacher_key="t1",
            room_key=None,
            count=5,
            doubles=1,
            subject="Maths",
            class_name="JHS 1A",
        ),
        Task(
            key="English-A",
            class_key="A",
            teacher_key="t1",
            room_key=None,
            count=4,
            subject="English",
            class_name="JHS 1A",
        ),
    ]
    problem = _problem(tasks, time_limit=30)
    began = time.monotonic()
    solution = solve(problem)
    took = time.monotonic() - began
    assert solution.status == "solved"
    assert solution.optimal is True
    assert solution.report["teacher_gaps"] == 0
    assert solution.report["class_gaps"] == 0
    assert solution.report["doubles_given"] == 1
    assert took < 15, took


def _one_class(counts: dict[str, int]):
    return [
        Task(
            key=f"{subject}-A",
            class_key="A",
            teacher_key=teacher,
            room_key=None,
            count=n,
            subject=subject,
            class_name="JHS 1A",
        )
        for (subject, n), teacher in zip(
            counts.items(), ("t1", "t2", "t3"), strict=False
        )
    ]


def test_a_class_s_lessons_are_spread_evenly_over_its_days():
    # 15 lessons to place and 3 pinned on Monday (another subject): 18 over
    # five days is 3 or 4 a day, Monday included.
    pinned = {(0, 0), (0, 1), (0, 2)}
    problem = _problem(
        _one_class({"Maths": 5, "English": 5, "Science": 5}),
        class_busy={"A": pinned},
        importance={"even_days": "high"},
    )
    solution = solve(problem)
    assert solution.status == "solved"
    per_day = Counter(d for _, d, _ in solution.placements)
    for d in DAYS:
        assert 3 <= per_day[d] + sum(1 for dd, _ in pinned if dd == d) <= 4, per_day
    assert solution.report["uneven_days"] == []


def test_uneven_days_are_reported():
    # A teacher who can only teach Monday to Wednesday, two a day at most:
    # six lessons can only be 2, 2, 2, 0, 0, where an even week is 1 or 2.
    problem = _problem(
        _one_class({"Maths": 6}),
        unavailable={"t1": {(d, i) for d in (3, 4) for i in range(6)}},
        max_per_day=2,
    )
    solution = solve(problem)
    assert solution.status == "solved"
    assert solution.report["uneven_days"] == [
        "JHS 1A: 0 to 2 lessons a day (an even week has 1 or 2)"
    ]
