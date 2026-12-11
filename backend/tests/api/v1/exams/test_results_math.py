"""The results maths on its own: pooled marks, Absent as 0, Exempt and
not-entered left out, one part carrying the full 100, rounding, grades from
decimal-safe bands, competition ranking and the aggregate."""

import uuid
from decimal import Decimal
from types import SimpleNamespace as NS

from api.v1.exams.models import Component, ScoreStatus
from api.v1.exams.services.common import band_for, band_max, q1, q2
from api.v1.exams.services.results import (
    Res,
    aggregate,
    competition_rank,
    subject_result,
)


def _a(component, max_marks):
    return NS(
        id=uuid.uuid4(), type=NS(component=component), max_marks=Decimal(max_marks)
    )


def _s(score=None, status=ScoreStatus.scored):
    return NS(status=status, score=Decimal(str(score)) if score is not None else None)


def _bands():
    rows = [("A1", 75, 1), ("B2", 70, 2), ("C4", 60, 4), ("F9", 0, 9)]
    return [
        NS(
            id=uuid.uuid4(),
            grade=g,
            min_score=Decimal(m),
            interpretation=g,
            points=Decimal(p),
        )
        for g, m, p in rows
    ]


CLS, EXAM = Component.class_score, Component.exam


def run(assessments, scores, cw=30, ew=70, bands=None):
    return subject_result(
        assessments,
        scores,
        class_score_weight=cw,
        exam_weight=ew,
        bands=bands if bands is not None else _bands(),
    )


def test_marks_are_pooled_within_a_part():
    t1, t2, x = _a(CLS, 10), _a(CLS, 40), _a(EXAM, 100)
    # (5 + 30) / 50 = 70% of 30 = 21.0; 80% of 70 = 56.0
    res = run([t1, t2, x], {t1.id: _s(5), t2.id: _s(30), x.id: _s(80)})
    assert res.class_score == Decimal("21.0")
    assert res.exam_score == Decimal("56.0")
    assert res.total == Decimal("77.0")
    assert res.band.grade == "A1"
    assert res.missing == 0


def test_absent_counts_as_zero_and_exempt_is_left_out():
    t1, t2, x = _a(CLS, 20), _a(CLS, 20), _a(EXAM, 100)
    absent = run(
        [t1, t2, x], {t1.id: _s(20), t2.id: _s(status=ScoreStatus.absent), x.id: _s(50)}
    )
    assert absent.class_score == Decimal("15.0")  # 20/40 of 30
    exempt = run(
        [t1, t2, x], {t1.id: _s(20), t2.id: _s(status=ScoreStatus.exempt), x.id: _s(50)}
    )
    assert exempt.class_score == Decimal("30.0")  # 20/20 of 30


def test_not_entered_is_left_out_and_counted_as_missing():
    t1, t2, x = _a(CLS, 20), _a(CLS, 20), _a(EXAM, 100)
    res = run([t1, t2, x], {t1.id: _s(10), x.id: _s(70)})
    assert res.class_score == Decimal("15.0")
    assert res.missing == 1


def test_one_part_alone_carries_the_full_hundred():
    x = _a(EXAM, 80)
    res = run([x], {x.id: _s(60)})
    assert res.class_score is None
    assert res.exam_score == Decimal("75.0")
    assert res.total == Decimal("75.0")
    t = _a(CLS, 10)
    res = run([t, x], {t.id: _s(7), x.id: _s(status=ScoreStatus.exempt)})
    assert res.class_score == Decimal("70.0") and res.exam_score is None
    # A weight of 0 leaves that part out entirely.
    res = run([t, x], {t.id: _s(7), x.id: _s(40)}, cw=0, ew=100)
    assert res.class_score is None and res.exam_score == Decimal("50.0")


def test_nothing_counted_has_no_total_or_grade():
    t = _a(CLS, 10)
    res = run([t], {})
    assert res.total is None and res.band is None and res.missing == 1
    res = run([t], {t.id: _s(status=ScoreStatus.exempt)})
    assert res.total is None and res.missing == 0


def test_parts_round_half_up_to_one_place_and_total_is_their_sum():
    t, x = _a(CLS, 3), _a(EXAM, 3)
    # 1/3 of 30 = 10.0; 2/3 of 70 = 46.666… → 46.7; total 56.7
    res = run([t, x], {t.id: _s(1), x.id: _s(2)})
    assert res.class_score == Decimal("10.0")
    assert res.exam_score == Decimal("46.7")
    assert res.total == Decimal("56.7")
    assert q1(Decimal("0.25")) == Decimal("0.3")
    assert q2(Decimal("1.005")) == Decimal("1.01")


def test_a_decimal_total_between_integer_bands_still_has_a_grade():
    bands = _bands()
    assert band_for(bands, Decimal("74.5")).grade == "B2"
    assert band_for(bands, Decimal("75")).grade == "A1"
    assert band_for(bands, Decimal("59.99")).grade == "F9"
    assert band_for(bands, Decimal("0")).grade == "F9"
    tops = band_max(bands)
    by_grade = {b.grade: tops[b.id] for b in bands}
    assert by_grade == {
        "A1": Decimal("100"),
        "B2": Decimal("74.99"),
        "C4": Decimal("69.99"),
        "F9": Decimal("59.99"),
    }


def test_competition_ranking():
    values = {
        "a": Decimal(100),
        "b": Decimal(95),
        "c": Decimal(95),
        "d": Decimal(90),
        "e": None,
    }
    assert competition_rank(values) == {"a": 1, "b": 2, "c": 2, "d": 4, "e": None}
    three = {"a": Decimal(80), "b": Decimal(80), "c": Decimal(80), "d": Decimal(70)}
    assert competition_rank(three) == {"a": 1, "b": 1, "c": 1, "d": 4}


def _cs(name):
    sid = uuid.uuid4()
    return NS(id=uuid.uuid4(), subject_id=sid, subject=NS(name=name))


def _res(points):
    return Res(
        total=Decimal(50),
        band=NS(points=Decimal(points)) if points is not None else None,
    )


def test_aggregate_adds_fixed_subjects_and_the_best_others():
    eng, maths, sci, soc, fre, ict, art = (
        _cs(n)
        for n in ("English", "Maths", "Science", "Social", "French", "ICT", "Art")
    )
    subjects = [eng, maths, sci, soc, fre, ict, art]
    scale = NS(
        show_aggregate=True,
        aggregate_subjects=[NS(id=c.subject_id) for c in (eng, maths, sci, soc)],
        aggregate_best_of=2,
    )
    results = {
        eng.id: _res(1),
        maths.id: _res(2),
        sci.id: _res(3),
        soc.id: _res(1),
        fre.id: _res(6),
        ict.id: _res(2),
        art.id: _res(4),
    }
    assert aggregate(scale, subjects, results) == (13, None)  # 7 + 2 + 4

    del results[sci.id]
    assert aggregate(scale, subjects, results) == (None, "No result for Science.")

    results[sci.id] = _res(3)
    del results[art.id]
    del results[ict.id]
    assert aggregate(scale, subjects, results) == (None, "Needs 1 more graded subject.")

    scale.show_aggregate = False
    assert aggregate(scale, subjects, results) == (None, None)
