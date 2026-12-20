"""The timetable generator's solver: a pure function from a :class:`Problem`
to a :class:`Solution`, with no database. ``timetable_generate`` builds the
problem from a term's data and saves what comes back.

The model (Google OR-Tools CP-SAT):

- ``x[t, d, i]`` = task ``t`` (a class subject) has a lesson on day ``d`` in
  teaching period ``i``. A variable exists only where the class, the teacher
  and the room are free (pinned lessons and other classes' lessons are fixed
  data).
- **Hard rules:** each task gets exactly its lessons; one lesson per class,
  teacher and room at a time; no lesson in a teacher's unavailable times; at
  most ``max_per_day`` lessons of one subject a day (pinned ones count).
- **Soft rules**, weighted: double periods asked for (two lessons in
  back-to-back periods, ``Problem.adjacent``), a subject spread over the week
  (a second lesson on a day, other than its double, costs), few gaps in a
  teacher's day, a class's free periods at the ends of the day.

When nothing fits, the hard rules that can be named (each task's count, each
teacher's unavailable times, each task's daily limit) are enforced through
assumption literals, and the solver's own explanation of infeasibility
(``sufficient_assumptions_for_infeasibility``) is returned as their labels.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

#: How much one unit of each soft rule costs at "Normal" importance.
BASE_WEIGHTS = {
    "doubles": 10,
    "spread": 4,
    # Per lesson a day above or below the class's even share; moving one
    # lesson to even two days out costs it twice.
    "even_days": 2,
    "teacher_gaps": 1,
    "class_gaps": 3,
}
#: Importance → multiplier of the base weight.
IMPORTANCE = {"off": 0, "low": 1, "normal": 2, "high": 4}
SOFT_RULES = tuple(BASE_WEIGHTS)

Cell = tuple[int, int]  # (weekday, index of the teaching period)


@dataclass(frozen=True)
class Task:
    """A class subject whose lessons the generator places."""

    key: str
    class_key: str
    #: Who teaches its lessons (None: no teacher, no teacher rule).
    teacher_key: str | None
    #: The room's key (lower-cased name); None: no room rule.
    room_key: str | None
    #: Lessons to place, beyond its pinned ones.
    count: int
    #: Double periods asked for (pinned pairs count towards them).
    doubles: int = 0
    #: Its pinned lessons in the chosen class.
    pinned: tuple[Cell, ...] = ()
    subject: str = ""
    class_name: str = ""


@dataclass
class Problem:
    #: The school days (0 = Monday), in order.
    days: list[int]
    #: Names of the teaching periods in order (breaks and inactive periods
    #: left out); a cell's index points into this list.
    periods: list[str]
    #: Indexes ``i`` where period ``i`` and ``i + 1`` are back to back (no
    #: break between them): where a double period can go.
    adjacent: set[int]
    tasks: list[Task]
    #: Cells each chosen class already has a lesson in (its pinned lessons).
    class_busy: dict[str, set[Cell]] = field(default_factory=dict)
    #: Cells each teacher already teaches in (pinned lessons and lessons of
    #: classes not chosen).
    teacher_busy: dict[str, set[Cell]] = field(default_factory=dict)
    #: Cells each room is already used in.
    room_busy: dict[str, set[Cell]] = field(default_factory=dict)
    #: Cells each teacher can't teach.
    unavailable: dict[str, set[Cell]] = field(default_factory=dict)
    teacher_names: dict[str, str] = field(default_factory=dict)
    #: Each chosen class's name, keyed like ``Task.class_key``.
    class_names: dict[str, str] = field(default_factory=dict)
    #: Each day's name, keyed by weekday.
    day_names: dict[int, str] = field(default_factory=dict)
    max_per_day: int = 2
    #: Importance of each soft rule: off, low, normal or high.
    importance: dict[str, str] = field(default_factory=dict)
    time_limit: float = 60.0
    workers: int = 8
    seed: int = 1


@dataclass
class Solution:
    #: ``solved``, ``infeasible`` or ``timeout``.
    status: str
    #: Each placed lesson: (task key, weekday, period index).
    placements: list[tuple[str, int, int]] = field(default_factory=list)
    #: When infeasible: the rules that can't all hold together.
    conflicts: list[str] = field(default_factory=list)
    #: ``True`` when the solver proved no better timetable exists.
    optimal: bool = False
    report: dict = field(default_factory=dict)


def weight(problem: Problem, rule: str) -> int:
    return BASE_WEIGHTS[rule] * IMPORTANCE.get(
        problem.importance.get(rule, "normal"), 2
    )


def _day_count(cells, day: int) -> int:
    return sum(1 for d, _ in cells if d == day)


def solve(problem: Problem) -> Solution:
    model = cp_model.CpModel()
    days = problem.days
    n_periods = len(problem.periods)
    cells = [(d, i) for d in days for i in range(n_periods)]

    # Named hard rules, enforced through literals so the solver can say which
    # of them clash. Each literal → its label.
    named: dict[int, str] = {}
    assumptions: list = []

    def rule(label: str):
        lit = model.new_bool_var(label)
        named[lit.index] = label
        assumptions.append(lit)
        return lit

    teacher_rule: dict[str, object] = {}

    x: dict[tuple[str, int, int], object] = {}
    for t in problem.tasks:
        busy_class = problem.class_busy.get(t.class_key, set())
        busy_teacher = (
            problem.teacher_busy.get(t.teacher_key, set()) if t.teacher_key else set()
        )
        busy_room = problem.room_busy.get(t.room_key, set()) if t.room_key else set()
        off = problem.unavailable.get(t.teacher_key, set()) if t.teacher_key else set()
        for c in cells:
            if c in busy_class or c in busy_teacher or c in busy_room:
                continue
            var = model.new_bool_var(f"x[{t.key},{c[0]},{c[1]}]")
            x[(t.key, *c)] = var
            if c in off:
                lit = teacher_rule.get(t.teacher_key)
                if lit is None:
                    name = problem.teacher_names.get(t.teacher_key, "A teacher")
                    lit = teacher_rule[t.teacher_key] = rule(
                        f"{name}'s unavailable times"
                    )
                model.add(var == 0).only_enforce_if(lit)

    by_task: dict[str, dict[Cell, object]] = defaultdict(dict)
    for (k, d, i), v in x.items():
        by_task[k][(d, i)] = v

    # Each task gets exactly its lessons.
    for t in problem.tasks:
        lit = rule(f"{t.subject} in {t.class_name} ({t.count + len(t.pinned)} periods)")
        model.add(sum(by_task[t.key].values()) == t.count).only_enforce_if(lit)

    # One lesson per class, teacher and room at a time.
    per_class: dict[tuple, list] = defaultdict(list)
    per_teacher: dict[tuple, list] = defaultdict(list)
    per_room: dict[tuple, list] = defaultdict(list)
    task_by_key = {t.key: t for t in problem.tasks}
    for (k, d, i), v in x.items():
        t = task_by_key[k]
        per_class[(t.class_key, d, i)].append(v)
        if t.teacher_key:
            per_teacher[(t.teacher_key, d, i)].append(v)
        if t.room_key:
            per_room[(t.room_key, d, i)].append(v)
    for group in (per_class, per_teacher, per_room):
        for vs in group.values():
            if len(vs) > 1:
                model.add_at_most_one(vs)

    # At most ``max_per_day`` lessons of one subject a day.
    for t in problem.tasks:
        lit = None
        for d in days:
            vs = [v for (dd, _), v in by_task[t.key].items() if dd == d]
            pinned = _day_count(t.pinned, d)
            room = max(problem.max_per_day - pinned, 0)
            if len(vs) <= room:
                continue
            if lit is None:
                lit = rule(
                    f"at most {problem.max_per_day} {t.subject} lessons a day in {t.class_name}"
                )
            model.add(sum(vs) <= room).only_enforce_if(lit)

    # ── First pass: the hard rules alone ─────────────────────────────────────
    # Finding any timetable is quick; the soft rules make the first one much
    # harder to find, so they are added afterwards, starting from this one.
    model.add_assumptions(assumptions)
    started = time.monotonic()
    solver = _solver(problem, problem.time_limit)
    status = solver.solve(model)
    if status == cp_model.INFEASIBLE:
        return Solution(status="infeasible", conflicts=_explain(model, problem, named))
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution(status="timeout")
    first = {key: solver.boolean_value(v) for key, v in x.items()}

    # ── Then the soft rules, in two stages ───────────────────────────────────
    # Double periods and spread first (they shape each class's week), then
    # the gaps, without giving back what the first stage won. Asked all at
    # once, the gaps swamp the search and the doubles are hardly improved.
    shape, gaps = _soft_rules(model, problem, x, by_task, task_by_key)
    best = first
    optimal = not (shape or gaps)
    stages = [cost for cost in (shape, gaps) if cost]
    kept = []
    for n, cost in enumerate(stages):
        left = problem.time_limit - (time.monotonic() - started)
        if left < 1:
            optimal = False
            break
        share = left if n == len(stages) - 1 else left / 2
        objective = sum(kept) + sum(cost) if kept else sum(cost)
        found = _improve(model, problem, x, best, objective, share)
        if found is None:
            optimal = False
            break
        best, value, stage_optimal = found
        optimal = stage_optimal
        if cost is shape and gaps:
            # The next stage may not make doubles and spread worse.
            model.add(sum(cost) <= value)
            kept = list(cost)

    placements = sorted(key for key, on in best.items() if on)
    return Solution(
        status="solved",
        placements=placements,
        optimal=optimal,
        report=report(problem, placements),
    )


def _improve(model, problem: Problem, x, start: dict, objective, seconds: float):
    """Minimise ``objective`` from the timetable ``start``. The solver gets a
    complete starting point: ``start`` with every helper variable of the soft
    rules worked out for it (a hint of the lessons alone leaves it unable to
    rebuild the timetable). Returns (lessons, objective value, optimal) or
    None when nothing was found in time."""
    began = time.monotonic()
    # The named rules' literals are only there to explain a timetable that
    # can't be made; with assumptions set the solver searches with half its
    # tools (no presolve, no neighbourhood search), so they are fixed true.
    if model.proto.assumptions:
        for index in list(model.proto.assumptions):
            model.add(model.get_bool_var_from_proto_index(index) == 1)
        model.clear_assumptions()
    model.minimize(objective)
    model.clear_hints()
    fixed = model.clone()
    for key, v in x.items():
        fixed.add(fixed.get_bool_var_from_proto_index(v.index) == start[key])
    helper = _solver(problem, min(seconds / 4, 20))
    if helper.solve(fixed) in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for i in range(len(model.proto.variables)):
            model.add_hint(
                model.get_int_var_from_proto_index(i),
                helper.value(fixed.get_int_var_from_proto_index(i)),
            )
    solver = _solver(problem, seconds - (time.monotonic() - began))
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    lessons = {key: solver.boolean_value(v) for key, v in x.items()}
    return lessons, round(solver.objective_value), status == cp_model.OPTIMAL


def _solver(problem: Problem, seconds: float) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(max(seconds, 1))
    solver.parameters.num_workers = problem.workers
    solver.parameters.random_seed = problem.seed
    return solver


def _soft_rules(model, problem: Problem, x, by_task, task_by_key) -> tuple[list, list]:
    """Add the soft rules to the model; return their cost terms: those of
    double periods and spread, and those of gaps."""
    days = problem.days
    n_periods = len(problem.periods)
    cost = []

    def occ(t: Task, d: int, i: int):
        """1 when the task has a lesson then (placed or pinned)."""
        if (d, i) in t.pinned:
            return 1
        return by_task[t.key].get((d, i), 0)

    # Double periods: y[t, d, i] = a double in periods i and i + 1, at most
    # one a day. A day whose pinned lessons already make a double counts as
    # one given and gets no variable.
    doubles: dict[str, dict[int, list]] = defaultdict(dict)
    w_doubles = weight(problem, "doubles")
    for t in problem.tasks:
        if t.doubles <= 0 or not w_doubles:
            continue
        fixed = 0
        ys = []
        for d in days:
            if _has_double(problem, set(t.pinned), d):
                fixed += 1
                doubles[t.key][d] = [1]
                continue
            day_ys: dict[int, object] = {}
            for i in sorted(problem.adjacent):
                a, b = occ(t, d, i), occ(t, d, i + 1)
                if (isinstance(a, int) and not a) or (isinstance(b, int) and not b):
                    continue
                if isinstance(a, int) and isinstance(b, int):
                    continue
                y = model.new_bool_var(f"dbl[{t.key},{d},{i}]")
                for part in (a, b):
                    if not isinstance(part, int):
                        model.add_implication(y, part)
                day_ys[i] = y
            if len(day_ys) > 1:
                model.add_at_most_one(day_ys.values())
            doubles[t.key][d] = list(day_ys.values())
            ys += day_ys.values()
        wanted = max(t.doubles - fixed, 0)
        if not ys:
            continue
        # No more doubles than asked: the rest of the lessons spread out.
        model.add(sum(ys) <= wanted)
        if wanted:
            short = model.new_int_var(0, wanted, f"dbl_short[{t.key}]")
            model.add(short >= wanted - sum(ys))
            cost.append(w_doubles * short)

    # Spread: a second lesson of a subject on a day costs (not its double).
    w_spread = weight(problem, "spread")
    if w_spread:
        for t in problem.tasks:
            for d in days:
                vs = [v for (dd, _), v in by_task[t.key].items() if dd == d]
                if not vs:
                    continue
                pinned = _day_count(t.pinned, d)
                dbl = doubles.get(t.key, {}).get(d, [])
                extra = model.new_int_var(0, n_periods, f"extra[{t.key},{d}]")
                model.add(extra >= sum(vs) + pinned - 1 - sum(dbl))
                cost.append(w_spread * extra)

    # Even days: each class's lessons spread over its days, so no day is far
    # fuller or emptier than its share. With ``total`` lessons over ``n``
    # days, a day of ``total // n`` or ``ceil(total / n)`` lessons is even;
    # each lesson above or below that costs.
    w_even = weight(problem, "even_days")
    if w_even:
        class_days: dict[str, dict[int, list]] = defaultdict(lambda: defaultdict(list))
        lessons: dict[str, int] = defaultdict(int)
        for t in problem.tasks:
            lessons[t.class_key] += t.count
        for (k, d, _), v in x.items():
            class_days[task_by_key[k].class_key][d].append(v)
        for class_key, by_day in class_days.items():
            busy = problem.class_busy.get(class_key, set())
            lo, hi = _even_share(lessons[class_key] + len(busy), len(days))
            for d in days:
                vs = by_day.get(d, [])
                if not vs:
                    continue  # nothing to move: the day is what it is
                n = sum(vs) + _day_count(busy, d)
                over = model.new_int_var(0, n_periods, f"over[{class_key},{d}]")
                under = model.new_int_var(0, n_periods, f"under[{class_key},{d}]")
                model.add(over >= n - hi)
                model.add(under >= lo - n)
                cost.append(w_even * (over + under))

    # Gaps: free periods between the first and last lesson of a day. With
    # ``first`` and ``last`` bounding every busy period, the gaps are
    # ``last - first + 1 - lessons``; a day with no lesson costs nothing
    # (``last`` may sit one below ``first``).
    def gaps(name: str, occupancy: dict[Cell, list], fixed: set[Cell], w: int):
        if not w or n_periods < 3:
            return
        for d in days:
            busy = []
            for i in range(n_periods):
                vs = occupancy.get((d, i), [])
                if (d, i) in fixed:
                    busy.append(1)
                elif len(vs) == 1:
                    busy.append(vs[0])
                elif vs:
                    b = model.new_bool_var(f"busy[{name},{d},{i}]")
                    model.add(b == sum(vs))
                    busy.append(b)
                else:
                    busy.append(0)
            if all(isinstance(b, int) for b in busy):
                continue
            first = model.new_int_var(0, n_periods, f"first[{name},{d}]")
            last = model.new_int_var(-1, n_periods - 1, f"last[{name},{d}]")
            model.add(last >= first - 1)
            for i, b in enumerate(busy):
                if isinstance(b, int):
                    if b:
                        model.add(first <= i)
                        model.add(last >= i)
                    continue
                model.add(first <= i).only_enforce_if(b)
                model.add(last >= i).only_enforce_if(b)
            # Implied by the above (every lesson lies between first and last),
            # but stated so the solver sees a gap can't be negative: without
            # it a timetable with no gaps can't be proven best and the search
            # runs to the time limit.
            model.add(last - first + 1 >= sum(busy))
            cost.append(w * (last - first + 1 - sum(busy)))

    shape, cost = cost, []
    teacher_occ: dict[str, dict[Cell, list]] = defaultdict(lambda: defaultdict(list))
    class_occ: dict[str, dict[Cell, list]] = defaultdict(lambda: defaultdict(list))
    for (k, d, i), v in x.items():
        t = task_by_key[k]
        class_occ[t.class_key][(d, i)].append(v)
        if t.teacher_key:
            teacher_occ[t.teacher_key][(d, i)].append(v)
    for key, occupancy in teacher_occ.items():
        gaps(
            f"t{key}",
            occupancy,
            problem.teacher_busy.get(key, set()),
            weight(problem, "teacher_gaps"),
        )
    for key, occupancy in class_occ.items():
        gaps(
            f"c{key}",
            occupancy,
            problem.class_busy.get(key, set()),
            weight(problem, "class_gaps"),
        )
    return shape, cost


def _explain(
    model: cp_model.CpModel, problem: Problem, named: dict[int, str]
) -> list[str]:
    """The named rules that can't all hold together. Asked again with one
    worker, which is what reports a small set."""
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_time_in_seconds = float(min(problem.time_limit, 60))
    status = solver.solve(model)
    if status != cp_model.INFEASIBLE:
        return []
    core = solver.sufficient_assumptions_for_infeasibility()
    labels = [named[i] for i in core if i in named]
    return sorted(dict.fromkeys(labels), key=str.lower)


# ── How well the soft rules were met ─────────────────────────────────────────


def report(problem: Problem, placements: list[tuple[str, int, int]]) -> dict:
    """Plain counts and lines for the person deciding whether to accept."""
    cells: dict[str, set[Cell]] = {t.key: set(t.pinned) for t in problem.tasks}
    for k, d, i in placements:
        cells[k].add((d, i))

    doubles_asked = doubles_given = 0
    doubles_short: list[str] = []
    crowded: list[str] = []
    for t in problem.tasks:
        mine = cells[t.key]
        if t.doubles:
            given = 0
            for d in problem.days:
                i = 0
                while i < len(problem.periods) - 1:
                    if i in problem.adjacent and (d, i) in mine and (d, i + 1) in mine:
                        given += 1
                        break  # one double a day counts
                    i += 1
            given = min(given, t.doubles)
            doubles_asked += t.doubles
            doubles_given += given
            if given < t.doubles:
                doubles_short.append(
                    f"{t.subject} in {t.class_name}: {given} of {t.doubles} double periods"
                )
        for d in problem.days:
            n = _day_count(mine, d)
            if n > 1 and not (n == 2 and t.doubles and _has_double(problem, mine, d)):
                crowded.append(
                    f"{t.subject} in {t.class_name}: {n} lessons on {problem.day_names.get(d, d)}"
                )

    teacher_cells: dict[str, set[Cell]] = defaultdict(set)
    class_cells: dict[str, set[Cell]] = defaultdict(set)
    for t in problem.tasks:
        if t.teacher_key:
            teacher_cells[t.teacher_key] |= cells[t.key]
        class_cells[t.class_key] |= cells[t.key]
    for key in teacher_cells:
        teacher_cells[key] |= problem.teacher_busy.get(key, set())
    # A chosen class's pinned lessons of subjects with nothing to place.
    for key in class_cells:
        class_cells[key] |= problem.class_busy.get(key, set())

    uneven: list[str] = []
    for key, mine in class_cells.items():
        per_day = [_day_count(mine, d) for d in problem.days]
        lo, hi = _even_share(len(mine), len(problem.days))
        if per_day and (min(per_day) < lo or max(per_day) > hi):
            share = str(lo) if lo == hi else f"{lo} or {hi}"
            uneven.append(
                f"{problem.class_names.get(key, '—')}: {min(per_day)} to "
                f"{max(per_day)} lessons a day (an even week has {share})"
            )
    uneven.sort(key=str.lower)

    def day_gaps(mine: set[Cell]) -> dict[int, int]:
        out = {}
        for d in problem.days:
            idx = sorted(i for dd, i in mine if dd == d)
            if len(idx) >= 2:
                g = (idx[-1] - idx[0] + 1) - len(idx)
                if g:
                    out[d] = g
        return out

    def worst(
        names: dict[str, str], groups: dict[str, set[Cell]]
    ) -> tuple[int, list[str]]:
        total = 0
        lines: list[tuple[int, str]] = []
        for key, mine in groups.items():
            for d, g in day_gaps(mine).items():
                total += g
                lines.append(
                    (
                        g,
                        f"{names.get(key, '—')} on {problem.day_names.get(d, d)}: "
                        f"{g} free period{'s' if g != 1 else ''} between lessons",
                    )
                )
        lines.sort(key=lambda gl: (-gl[0], gl[1].lower()))
        return total, [line for _, line in lines[:10]]

    teacher_gaps, teacher_lines = worst(problem.teacher_names, teacher_cells)
    class_gaps, class_lines = worst(problem.class_names, class_cells)
    return {
        "lessons_placed": len(placements),
        "pinned_kept": sum(len(t.pinned) for t in problem.tasks),
        "doubles_asked": doubles_asked,
        "doubles_given": doubles_given,
        "doubles_short": doubles_short,
        "subjects_crowded": crowded,
        "uneven_days": uneven,
        "teacher_gaps": teacher_gaps,
        "teacher_gap_days": teacher_lines,
        "class_gaps": class_gaps,
        "class_gap_days": class_lines,
    }


def _even_share(total: int, days: int) -> tuple[int, int]:
    """The fewest and most lessons a day of an even week."""
    if days <= 0:
        return 0, total
    return total // days, -(-total // days)


def _has_double(problem: Problem, mine: set[Cell], d: int) -> bool:
    return any((d, i) in mine and (d, i + 1) in mine for i in problem.adjacent)
