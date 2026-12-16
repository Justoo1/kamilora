"""Ready-made school days: which one fits the school, populating, replacing,
and refusing to replace periods the timetable uses."""

import pytest

from api.v1.school.services.period_presets import PRESETS, detect, levels_in

from .conftest import S, post


@pytest.mark.parametrize(
    ("text", "levels"),
    [
        ("Primary and JHS", {"primary", "jhs"}),
        ("Basic School", {"primary", "jhs"}),
        ("Nursery & Primary", {"primary"}),
        ("KG 2", {"primary"}),
        ("Basic 6", {"primary"}),
        ("Basic 7", {"jhs"}),
        ("Junior Secondary School", {"jhs"}),
        ("Senior High School", {"shs"}),
        ("Secondary Technical", {"shs"}),
        ("SHTS", {"shs"}),
        ("Grade 10", {"shs"}),
        ("International School", set()),
        ("", set()),
    ],
)
def test_levels_are_read_from_a_name(text, levels):
    assert levels_in(text) == levels


def test_the_highest_level_is_offered_and_grade_levels_fill_the_gap():
    found = detect("Primary and JHS", [])
    assert found.levels == ("primary", "jhs") and found.recommended == "jhs"
    assert found.reason == "From the school type 'Primary and JHS'."
    found = detect("Private school", ["Primary 3", "SHS 1"])
    assert found.recommended == "shs"
    assert found.reason == "From the grade levels Primary 3, SHS 1."
    assert detect(None, ["Year 1"]).recommended is None


def test_presets_lay_out_a_day_with_no_gaps():
    for preset in PRESETS.values():
        days = preset.periods
        assert all(a.end == b.start for a, b in zip(days, days[1:], strict=False)), (
            preset.key
        )
        assert any(p.is_break for p in days)
    lessons = {k: [p for p in v.periods if not p.is_break] for k, v in PRESETS.items()}
    assert (len(lessons["primary"]), lessons["primary"][0].end) == (10, "08:30")
    assert (len(lessons["jhs"]), lessons["jhs"][0].end) == (8, "08:20")
    assert (len(lessons["shs"]), lessons["shs"][0].end) == (10, "07:40")


def test_presets_follow_the_school_and_only_configure_sees_them(
    client, manager, viewer, setup
):
    h = manager["headers"]
    r = client.put(f"{S}/profile", headers=h, json={"school_type": "Senior High"})
    assert r.status_code == 200, r.text
    body = client.get(f"{S}/periods/presets", headers=h).json()
    assert [p["key"] for p in body["presets"]] == ["primary", "jhs", "shs"]
    # The setup's grade levels are Primary 3 and 4; the type adds SHS.
    assert body["detected_levels"] == ["primary", "shs"]
    assert body["recommended"] == "shs"
    assert (body["existing"], body["in_use"]) == (0, 0)
    shs = next(p for p in body["presets"] if p["key"] == "shs")
    assert shs["periods"][0] == {
        "name": "Period 1",
        "sequence": 1,
        "start_time": "07:00:00",
        "end_time": "07:40:00",
        "is_break": False,
    }
    assert (
        client.get(f"{S}/periods/presets", headers=viewer["headers"]).status_code == 403
    )
    r = client.post(
        f"{S}/periods/populate", headers=viewer["headers"], json={"preset": "shs"}
    )
    assert r.status_code == 403


def test_populate_writes_editable_periods_and_can_shift_the_day(client, manager):
    h = manager["headers"]
    r = client.post(
        f"{S}/periods/populate",
        headers=h,
        json={"preset": "jhs", "start_time": "08:00"},
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [(p["sequence"], p["name"], p["start_time"][:5]) for p in rows[:4]] == [
        (1, "Period 1", "08:00"),
        (2, "Period 2", "08:50"),
        (3, "Period 3", "09:40"),
        (4, "Break", "10:30"),
    ]
    assert rows[3]["is_break"] and rows[-1]["end_time"] == "15:40:00"
    # They are ordinary periods: edited like any other.
    r = client.patch(
        f"{S}/periods/{rows[0]['id']}", headers=h, json={"name": "Assembly period"}
    )
    assert r.status_code == 200, r.text

    r = client.post(
        f"{S}/periods/populate",
        headers=h,
        json={"preset": "jhs", "start_time": "18:00"},
    )
    assert r.status_code == 422
    assert "run past midnight" in r.json()["details"]["fields"]["start_time"]


def test_existing_periods_are_replaced_only_when_asked_and_unused(
    client, manager, setup
):
    h = manager["headers"]
    post(client, h, "/periods/populate", {"preset": "primary"}, status=200)

    r = client.post(f"{S}/periods/populate", headers=h, json={"preset": "shs"})
    assert r.status_code == 409
    assert "already has 12 periods" in r.text

    rows = post(
        client, h, "/periods/populate", {"preset": "shs", "replace": True}, status=200
    )
    assert len(rows) == 12 and rows[0]["end_time"] == "07:40:00"

    # A lesson in Period 1 keeps the periods.
    term = next(t for t in setup["this_year"]["terms"] if t["name"] == "Term 2")
    p3a = setup["p3a"]["id"]
    subject = post(client, h, "/subjects", {"name": "English", "code": "ENG"})
    r = client.put(
        f"{S}/classes/{p3a}/subjects", headers=h, json=[{"subject_id": subject["id"]}]
    )
    assert r.status_code == 200, r.text
    cs_id = r.json()["subjects"][0]["id"]
    r = client.put(
        f"{S}/classes/{p3a}/timetable",
        headers=h,
        params={"term_id": term["id"]},
        json=[{"weekday": 0, "period_id": rows[0]["id"], "class_subject_id": cs_id}],
    )
    assert r.status_code == 200, r.text
    body = client.get(f"{S}/periods/presets", headers=h).json()
    assert (body["existing"], body["in_use"]) == (12, 1)
    r = client.post(
        f"{S}/periods/populate", headers=h, json={"preset": "jhs", "replace": True}
    )
    assert r.status_code == 409
    assert "Period 1 has lessons on the timetable" in r.text
    assert len(client.get(f"{S}/periods", headers=h).json()) == 12
