"""Protocols uploaded after the design (owner, 2026-11-23): a synthetic protocol for a synthetic
design (tests/synthetic/p1_*.html, invented study; no real protocol is kept in the repository),
read as HTML and as a PDF drawn like a real one, compared, and the differences applied."""

from __future__ import annotations

import copy
import importlib.util
import io
from datetime import date
from pathlib import Path

import pytest

from api.v1.facility.planner.engine import compare, serialize
from api.v1.facility.planner.engine.expand import schedule
from api.v1.facility.planner.engine.protocol import read_protocol
from api.v1.facility.planner.engine.reader import read

HERE = Path(__file__).parent / "synthetic"


def protocol_pdf() -> bytes:
    """The synthetic protocol drawn as a PDF (protocol_pdf.py next to this file)."""
    spec = importlib.util.spec_from_file_location(
        "protocol_pdf_fixture", Path(__file__).parent / "protocol_pdf.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.protocol_pdf()


def design() -> dict:
    return serialize.model_to_dict(
        read((HERE / "p1_design.html").read_text(), "p1_design.html")[1]
    )


def protocol_html():
    _, design_html, m, facts = read_protocol(
        (HERE / "p1_protocol.html").read_text(), "p1_protocol.html"
    )
    return design_html, serialize.model_to_dict(m), facts.__dict__


def diffs_by_id(d=None, p=None, f=None):
    if p is None:
        _, p, f = protocol_html()
    return {x["id"]: x for x in compare.compare(d or design(), p, f)}


def test_protocol_is_rewritten_into_design_sections():
    html, _, _ = protocol_html()
    # Scheduled sections are kept, in design wording; administration and analyte lists are not.
    for heading in (
        "CAGESIDE OBSERVATIONS",
        "DETAILED CLINICAL OBSERVATIONS",
        "BODY WEIGHTS",
        "TOXICOKINETICS",
        "NECROPSY",
    ):
        assert f"<strong>{heading}:</strong>" in html
    for gone in (
        "Study Director",
        "Hematology",
        "hemoglobin",
        "Jugular",
        "Carbon dioxide",
        "draft report",
    ):
        assert gone not in html
    assert "Exceptions include" not in html
    assert "Groups 2-4: 1 h, 2 h, 4 h, 8 h and 24 h post-dose" in html
    # Only "Dose Level" is the dose: volume and concentration columns are renamed out of its way.
    assert "Volume (mL/kg)" in html and "Conc. (mg/mL)" in html


def test_dates_the_protocol_states():
    _, _, facts = protocol_html()
    assert facts["dates"] == {
        "arrival": {"all": "2027-01-05"},
        "dose_start": {"M": "2027-01-18", "F": "2027-01-19"},
        "necropsy": {"M": "2027-02-01", "F": "2027-02-02"},
    }


def test_differences():
    d = diffs_by_id()
    assert {k: v["kind"] for k, v in d.items()} == {
        "group:3": "changed",
        "proc:blood_pk": "changed",
        "proc:body_weight": "changed",
        "proc:clinical_obs": "changed",
        "proc:detailed_obs": "added",
        "proc:formulation_prep": "missing",
        "date:arrival": "info",
        "date:dose_start": "info",
        "date:necropsy": "info",
    }
    assert d["group:3"]["detail"] == "dose TBD → 30"
    assert d["proc:blood_pk"]["added"] == [
        "Group 1: Day 1 at 2 h post-dose",
        "Groups 2-4: Day 1 at 8 h post-dose",
    ]
    assert (
        d["proc:body_weight"]["protocol"]
        == "Day 1; Day 8; Day 14; day of necropsy (Day 15); pretest"
    )
    assert d["proc:body_weight"]["removed"] == ["weekly"]
    # Something only the design has is kept unless the reviewer says otherwise.
    assert d["proc:formulation_prep"]["default"] == "design"
    assert all(
        v["default"] == "protocol" for k, v in d.items() if k != "proc:formulation_prep"
    )


def test_applying_the_defaults_leaves_no_differences_and_keeps_task_ids():
    dm = design()
    _, pm, f = protocol_html()
    choices = {
        k: v["default"]
        for k, v in diffs_by_id(dm, pm, f).items()
        if v["kind"] != "info"
    }
    new, taken = compare.apply(dm, pm, choices)
    assert sorted(taken) == sorted(k for k, v in choices.items() if v == "protocol")
    left = [x for x in compare.compare(new, pm, f) if x["kind"] != "info"]
    assert [x["id"] for x in left] == [
        "proc:formulation_prep"
    ]  # kept from the design, as chosen
    # Procedures keep the design's ids, so tasks that don't move keep their calendar entries.
    assert {p["id"] for p in dm["procedures"]} <= {p["id"] for p in new["procedures"]}
    # Animal sets named by the protocol point at the design's own sets.
    keys = {c["key"] for c in new["cohorts"]} | {c["kind"] for c in new["cohorts"]}
    assert all(
        set((p.get("who") or {}).get("cohorts") or []) <= keys
        for p in new["procedures"]
    )
    old_tasks = schedule(serialize.model_from_dict(dm), date(2027, 1, 18))
    new_tasks = schedule(serialize.model_from_dict(new), date(2027, 1, 18))
    assert len(new_tasks) > len(old_tasks)
    old_bw = {t.uid for t in old_tasks if t.key == "body_weight"}
    new_bw = {t.uid for t in new_tasks if t.key == "body_weight"}
    assert old_bw & new_bw  # the pretest weighing is the same task as before


def test_keeping_the_design_changes_nothing():
    dm = design()
    _, pm, f = protocol_html()
    choices = {
        k: "design" for k, v in diffs_by_id(dm, pm, f).items() if v["kind"] != "info"
    }
    new, taken = compare.apply(dm, pm, choices)
    assert new == dm and taken == []


def test_protocol_set_names_are_mapped_to_the_design_sets():
    dm = design()
    _, pm, f = protocol_html()
    pkey = pm["cohorts"][0]["key"]
    assert pkey != dm["cohorts"][0]["key"]
    for p in pm["procedures"]:
        if p["key"] == "detailed_obs":
            p["who"]["cohorts"] = [pkey]
    new, _ = compare.apply(dm, pm, {"proc:detailed_obs": "protocol"})
    got = [p for p in new["procedures"] if p["key"] == "detailed_obs"][0]
    assert got["who"]["cohorts"] == [dm["cohorts"][0]["key"]]


def test_pdf_protocol_reads_like_the_html():
    """Needs pdfplumber, which Kamilora's requirements.txt pins: this fails if it isn't installed."""
    import pdfplumber  # noqa: F401

    pytest.importorskip("reportlab")
    pdf = protocol_pdf()
    _, html, m, facts = read_protocol(pdf, "p1_protocol.pdf")
    dm = design()
    from_pdf = compare.compare(dm, serialize.model_to_dict(m), facts.__dict__)
    _, pm, f = protocol_html()
    assert from_pdf == compare.compare(dm, pm, f)
    assert "Page 2" not in html and "EX-0001" not in html  # running header dropped


def test_short_pdf_starting_on_page_one_is_read_in_full():
    """An amendment of one or two pages has no cover page: page 1 is content."""
    pytest.importorskip("reportlab")
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    from api.v1.facility.planner.engine.pdfdoc import pdf_to_html

    out = io.BytesIO()
    c = canvas.Canvas(out, pagesize=letter)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(72, 700, "Protocol Amendment 1")
    c.drawString(72, 670, "Individual Body Weights")
    c.setFont("Helvetica", 10)
    c.drawString(72, 655, "Study Days 1, 8 and 14")
    c.save()
    html = pdf_to_html(out.getvalue())
    assert "Individual Body Weights" in html and "Study Days 1, 8 and 14" in html


def test_occasions_are_in_day_order_and_condensed():
    d = diffs_by_id()
    assert d["proc:body_weight"]["added"] == [
        "Day 1",
        "Day 8",
        "Day 14",
        "day of necropsy (Day 15)",
    ]
    assert d["proc:blood_pk"]["protocol"] == (
        "Group 1: Day 1 at 2 h post-dose; "
        "Groups 2-4: Day 1 at 1 h, 2 h, 4 h, 8 h, 24 h post-dose"
    )
    assert (
        compare._condense(
            [
                "Day -4",
                "Day -1",
                "Day 1 at 5 min post-dose",
                "Day 1 at 45 min post-dose",
                "Day 1 at 2 h post-dose",
            ]
        )
        == "Day -4; Day -1; Day 1 at 5 min, 45 min, 2 h post-dose"
    )
    assert sorted(["Day 1", "Day -1", "Day -4"], key=compare._tp_key) == [
        "Day -4",
        "Day -1",
        "Day 1",
    ]


def test_pdf_design_reads_like_the_html():
    """Designs uploaded as PDF are read the same way (before 2026-11-23 they weren't read at all)."""
    import pdfplumber  # noqa: F401

    pytest.importorskip("reportlab")
    spec = importlib.util.spec_from_file_location(
        "protocol_pdf_fixture", Path(__file__).parent / "protocol_pdf.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pdf = mod.protocol_pdf(
        HERE / "p1_design.html", cover=False
    )  # one page, page number in the header
    assert serialize.model_to_dict(read(pdf, "p1_design.pdf")[1]) == design()


def _escalation_design() -> dict:
    name = "s3_rat_oral_escalation.html"
    return serialize.model_to_dict(read((HERE / name).read_text(), name)[1])


def test_dosing_compares_every_group_and_its_escalation_steps():
    dm = _escalation_design()
    pm = copy.deepcopy(dm)
    g2 = next(r for r in pm["regimens"] if r["groups"] == [2])
    g2["steps"][-1]["dose"]["text"] = "750 mg/kg/day"  # the protocol stops lower
    for r in pm["regimens"]:
        r["method"] = ""  # protocols seldom repeat the method in the dosing section
    d = {x["id"]: x for x in compare.compare(dm, pm, {})}["dosing"]
    # Only Group 2 differs; escalation is kept from the design unless the reviewer says otherwise.
    assert d["design"].startswith(
        "Group 2: Days 1-12, 1× a day; escalating 50 mg/kg/day"
    )
    assert d["protocol"].endswith("→ 750 mg/kg/day") and "Group 1" not in d["protocol"]
    assert d["default"] == "design" and "Dose escalation" in d["detail"]
    new, taken = compare.apply(dm, pm, {"dosing": "protocol"})
    assert taken == ["dosing"]
    got = next(r for r in new["regimens"] if r["groups"] == [2])
    assert got["steps"][-1]["dose"]["text"] == "750 mg/kg/day"
    assert all(r["method"] == "gavage" for r in new["regimens"])  # kept from the design
    assert not [x for x in compare.compare(new, pm, {}) if x["id"] == "dosing"]


def test_dosing_change_for_one_regimen_study():
    dm = design()
    pm = copy.deepcopy(dm)
    pm["regimens"][0]["days"] = list(range(1, 29))
    pm["regimens"][0]["method"] = ""
    d = {x["id"]: x for x in compare.compare(dm, pm, {})}["dosing"]
    assert (
        d["design"] == "Days 1-14, 1× a day" and d["protocol"] == "Days 1-28, 1× a day"
    )
    assert d["default"] == "protocol" and d["detail"] is None
    new, _ = compare.apply(dm, pm, {"dosing": "protocol"})
    assert (
        new["regimens"][0]["days"] == list(range(1, 29))
        and new["regimens"][0]["method"] == "gavage"
    )


def _docs():
    spec = importlib.util.spec_from_file_location(
        "protocol_docs_fixture", Path(__file__).parent / "protocol_docs.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_word_protocol_headings_tables_and_phases():
    """Word protocols: headings are styles, details sit in label/value tables, footnote marks are
    superscript, and a study in two phases has a group table per phase."""
    pytest.importorskip("docx")
    _, html, m, facts = read_protocol(_docs().word_protocol(), "draft.docx")
    m = serialize.model_to_dict(m)
    assert [(g["number"], g["article"], g["dose"]["text"]) for g in m["groups"]] == [
        (1, "EX-77", "1"),
        (2, "EX-77", "10"),
        (3, "Vehicle", "0"),
        (4, "EX-77", "30"),
    ]
    assert compare._totals(m["cohorts"][0]) == (
        10,
        0,
    )  # 2 + 2 + 3 + 3 males, the "a" mark dropped
    assert m["species"]["name"] == "dog" and m["species"]["strain"] == "Beagle"
    keys = {p["key"] for p in m["procedures"]}
    assert {
        "mortality",
        "food_consumption",
        "blood_pk",
    } <= keys  # "(Phase II Only)" and a table's interval
    assert "Table of Contents" not in html and "Cephalic" not in html
    assert facts.dates["arrival"] == {"all": "2027-01-04"}
    assert any("2 study phases" in n for n in facts.notes)


def test_pdf_memo_protocol_cohorts_collection_times_and_amended_text():
    """A short PK protocol: a cohort table whose other cells span both cohorts, a table of
    collection times per cohort, an amended dose (old value struck through), a footnote mark."""
    pytest.importorskip("reportlab")
    import pdfplumber  # noqa: F401

    _, html, m, _ = read_protocol(_docs().memo_pdf(), "memo.pdf")
    m = serialize.model_to_dict(m)
    assert [(g["number"], g["article"], g["dose"]["text"]) for g in m["groups"]] == [
        (1, "EX-12", "2.5"),
        (2, "EX-12", "2.5"),
    ]
    assert compare._totals(m["cohorts"][0]) == (4, 4)
    pk = [
        o
        for p in m["procedures"]
        if p["key"] == "blood_pk"
        for o in compare.occasions(p, m)
    ]
    assert (
        "Group 1: Day 1 at 5 min post-dose" in pk
        and "Group 2: Day 1 at 15 min post-dose" in pk
    )
    obs = [
        o
        for p in m["procedures"]
        if p["key"] == "clinical_obs"
        for o in compare.occasions(p, m)
    ]
    assert "at each blood collection" in obs
    bw = [
        o
        for p in m["procedures"]
        if p["key"] == "body_weight"
        for o in compare.occasions(p, m)
    ]
    assert bw == ["each dosing day"]  # "weighed on the morning of dose administration"
    assert "5.0" not in html and "SD rats" in html and "ratsa" not in html


def test_same_strain_written_two_ways_and_one_set_of_animals_each():
    dm = design()
    pm = copy.deepcopy(dm)
    pm["species"]["strain"] = "SD"
    dm["species"]["strain"] = "Sprague Dawley"
    pm["cohorts"][0]["key"], pm["cohorts"][0]["kind"] = "study_animals", "tk"
    pm["cohorts"][0]["counts"] = {
        k: {"M": 4, "F": 4} for k in pm["cohorts"][0]["counts"]
    }
    diffs = {x["id"]: x for x in compare.compare(dm, pm, {})}
    assert "species" not in diffs
    assert (
        diffs[f"cohort:{dm['cohorts'][0]['key']}"]["kind"] == "changed"
    )  # not "added" + "missing"
    new, _ = compare.apply(dm, pm, {f"cohort:{dm['cohorts'][0]['key']}": "protocol"})
    assert (
        compare._totals(new["cohorts"][0]) == (16, 16)
        and new["cohorts"][0]["key"] == dm["cohorts"][0]["key"]
    )
