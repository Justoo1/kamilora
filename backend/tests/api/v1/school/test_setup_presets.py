"""Ready-made grade levels, programmes and closures: what fits the school,
adding only what is missing, reusing the school's own subjects, and closures
that respect the year's terms and the closures already there."""

from datetime import date

from api.v1.school.services.ghana_presets import (
    GRADE_SEQUENCE,
    PROGRAMMES,
    S,
    easter_sunday,
    public_holidays,
)

from .conftest import S as PATH
from .conftest import post


def catalog(client, headers, path, **params):
    r = client.get(f"{PATH}/{path}/presets", headers=headers, params=params)
    assert r.status_code == 200, r.text
    body = r.json()
    items = {i["key"]: i for g in body["groups"] for i in g["items"]}
    return body, items


def populate(client, headers, path, body, status=200):
    r = client.post(f"{PATH}/{path}/populate", headers=headers, json=body)
    assert r.status_code == status, r.text
    return r.json()


# ── The data ──────────────────────────────────────────────────────────────────


def test_holidays_follow_easter_and_move_off_weekends():
    assert easter_sunday(2026) == date(2026, 4, 5)
    assert easter_sunday(2027) == date(2027, 3, 28)
    days = {h.name: h for h in public_holidays(date(2027, 1, 1), date(2027, 12, 31))}
    assert days["Good Friday"].observed == date(2027, 3, 26)
    assert days["Farmers' Day"].observed == date(2027, 12, 3)
    # Christmas 2027 is a Saturday and Boxing Day a Sunday: Monday and Tuesday.
    assert days["Christmas Day"].observed == date(2027, 12, 27)
    assert days["Boxing Day"].observed == date(2027, 12, 28)
    assert days["Eid al-Fitr"].note and "Check it" in days["Eid al-Fitr"].note
    assert "Founders' Day" not in days  # a commemorative day since 2025


def test_every_programme_subject_exists_and_codes_fit():
    for p in PROGRAMMES:
        assert len(p.code) <= 20 and all(c in S for c in p.subjects), p.code
    assert all(len(s.code) <= 20 and len(s.name) <= 128 for s in S.values())
    assert (
        GRADE_SEQUENCE["KG 1"] < GRADE_SEQUENCE["Primary 1"] < GRADE_SEQUENCE["SHS 3"]
    )


# ── Grade levels ──────────────────────────────────────────────────────────────


def test_grade_levels_fit_the_school_and_only_missing_ones_are_added(
    client, manager, viewer, setup
):
    h = manager["headers"]
    client.put(
        f"{PATH}/profile", headers=h, json={"school_type": "Nursery and Primary"}
    )
    body, items = catalog(client, h, "grade-levels")
    assert body["detected_levels"] == ["primary"]
    assert [g["key"] for g in body["groups"]] == [
        "nursery",
        "kg",
        "primary",
        "jhs",
        "shs",
    ]
    assert items["Creche"]["suggested"] and items["KG 1"]["suggested"]
    assert (
        items["Primary 3"]["status"] == "exists" and not items["Primary 3"]["suggested"]
    )
    assert not items["JHS 1"]["suggested"] and not items["SHS 1"]["suggested"]

    out = populate(client, h, "grade-levels", {"items": ["KG 1", "Primary 3", "JHS 1"]})
    assert out["created"] == ["KG 1", "JHS 1"]
    assert out["skipped"] == [{"label": "Primary 3", "reason": "Already in the list."}]
    levels = {
        g["name"]: g["sequence"]
        for g in client.get(f"{PATH}/grade-levels", headers=h).json()
    }
    # Placed around the school's own numbering (Primary 3 = 30, Primary 4 =
    # 40), not from the fixed table, where KG 1 would be 40 like Primary 4.
    assert levels["KG 1"] < 30 and levels["JHS 1"] > 40
    assert len(set(levels.values())) == len(levels)

    # No free number between two levels: left out, with what to do.
    post(client, h, "/grade-levels", {"name": "Primary 6", "sequence": 41})
    out = populate(client, h, "grade-levels", {"items": ["Primary 5"]})
    assert out["created"] == []
    assert out["skipped"][0]["reason"].startswith(
        "No free order number between Primary 4 and Primary 6"
    )

    err = populate(client, h, "grade-levels", {"items": ["Form 7"]}, status=422)
    assert "Not in the ready-made list: Form 7" in err["details"]["fields"]["items"]
    assert (
        client.get(
            f"{PATH}/grade-levels/presets", headers=viewer["headers"]
        ).status_code
        == 403
    )
    r = client.post(
        f"{PATH}/grade-levels/populate",
        headers=viewer["headers"],
        json={"items": ["KG 1"]},
    )
    assert r.status_code == 403


# ── Programmes ────────────────────────────────────────────────────────────────


def test_programmes_reuse_the_schools_subjects_and_never_clash(client, manager):
    h = manager["headers"]
    client.put(f"{PATH}/profile", headers=h, json={"school_type": "Senior High School"})
    # The school's own English (another code) is reused; MATH is held by
    # "Maths", so Mathematics is added as MATH2.
    eng = post(client, h, "/subjects", {"name": "english language", "code": "ENGL"})
    post(client, h, "/subjects", {"name": "Maths", "code": "MATH"})
    post(client, h, "/programmes", {"name": "Old Business", "code": "BUS"})

    body, items = catalog(client, h, "programmes")
    assert [g["key"] for g in body["groups"]] == ["basic", "shs"]
    assert items["GSC"]["suggested"] and not items["LP"]["suggested"]
    assert items["BUS"]["status"] == "blocked"
    assert items["BUS"]["reason"] == "Code BUS is already used by Old Business."
    assert (
        "8 subjects: English Language, Mathematics, General Science"
        in items["GSC"]["detail"]
    )

    out = populate(client, h, "programmes", {"items": ["GSC", "BUS"]})
    assert out["created"] == ["General Science"]
    assert out["skipped"][0]["label"] == "Business"
    prog = next(
        p
        for p in client.get(f"{PATH}/programmes", headers=h).json()
        if p["code"] == "GSC"
    )
    detail = client.get(f"{PATH}/programmes/{prog['id']}", headers=h).json()
    by_name = {s["name"]: s for s in detail["subjects"]}
    assert by_name["english language"]["id"] == eng["id"]
    subjects = {
        s["name"]: s for s in client.get(f"{PATH}/subjects", headers=h).json()["items"]
    }
    assert subjects["Mathematics"]["code"] == "MATH2"
    assert subjects["Physics"]["code"] == "PHY" and subjects["Physics"]["is_core"]

    _, items = catalog(client, h, "programmes")
    assert items["GSC"]["status"] == "exists"
    # Physics now exists, so Technical only adds what it still lacks.
    assert "Adds" in items["TEC"]["detail"] and "Physics" in items["TEC"]["detail"]


# ── Closures ──────────────────────────────────────────────────────────────────


def test_closures_come_from_the_year_and_respect_terms_and_overlaps(
    client, manager, setup
):
    h = manager["headers"]
    client.put(f"{PATH}/profile", headers=h, json={"school_type": "Basic School"})
    post(
        client,
        h,
        "/closures",
        {"name": "Sports day", "start_date": "2026-03-06", "end_date": "2026-03-06"},
    )
    body, items = catalog(client, h, "closures")
    assert body["academic_year"]["name"] == "2025/26"
    assert [g["key"] for g in body["groups"]] == ["holidays"]  # no GES break this year
    # 21 Sep 2025 is a Sunday: observed on Monday 22nd.
    kn = items["Kwame Nkrumah Memorial Day|2025-09-22"]
    assert kn["suggested"] and "observed the next weekday" in kn["note"]
    # Said once, in the note; the dates go out as dates for the company format.
    assert "observed" not in kn["detail"]
    assert kn["start"] == kn["end"] == "2025-09-22" and not kn["outside_terms"]
    assert items["Independence Day|2026-03-06"]["status"] == "blocked"
    assert "Overlaps Sports day" in items["Independence Day|2026-03-06"]["reason"]
    # Easter Monday falls between Term 2 and Term 3: listed, not ticked.
    em = items["Easter Monday|2026-04-06"]
    assert em["status"] == "new" and not em["suggested"]
    assert "outside the terms" in em["detail"] and em["outside_terms"]

    keys = ["Kwame Nkrumah Memorial Day|2025-09-22", "Independence Day|2026-03-06"]
    out = populate(client, h, "closures", {"items": keys})
    assert out["created"] == ["Kwame Nkrumah Memorial Day"]
    assert out["skipped"][0]["label"] == "Independence Day"
    _, items = catalog(client, h, "closures")
    assert items["Kwame Nkrumah Memorial Day|2025-09-22"]["status"] == "exists"

    # The next year has the GES mid-term break, which fits a basic school.
    body, items = catalog(
        client, h, "closures", academic_year_id=setup["next_year"]["id"]
    )
    brk = items["Mid-term break (Term 1)|2026-11-05"]
    assert brk["suggested"] and brk["detail"].endswith("6 Nov 2026")
    assert (brk["start"], brk["end"]) == ("2026-11-05", "2026-11-06")
    out = populate(
        client,
        h,
        "closures",
        {"items": [brk["key"]], "academic_year_id": setup["next_year"]["id"]},
    )
    assert out["created"] == ["Mid-term break (Term 1)"]
    rows = client.get(f"{PATH}/closures", headers=h, params={"q": "Mid-term"}).json()[
        "items"
    ]
    assert [(r["start_date"], r["end_date"]) for r in rows] == [
        ("2026-11-05", "2026-11-06")
    ]


def test_closures_need_an_academic_year(client, manager):
    h = manager["headers"]
    body, _ = catalog(client, h, "closures")
    assert body["groups"] == [] and body["academic_year"] is None
    err = populate(client, h, "closures", {"items": ["x"]}, status=422)
    assert "Add an academic year first" in err["details"]["fields"]["academic_year_id"]
