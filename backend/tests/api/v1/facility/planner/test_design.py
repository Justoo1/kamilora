"""Study planner, phase 1: a reservation's design → study model → questions →
approval (docs/FACILITY_STUDY_PLANNER_DESIGN.md). Designs are the invented
ones in engine/synthetic/."""

import uuid
from datetime import date
from pathlib import Path

import pytest

from ..conftest import _login, _make_partner, _make_reservation, _make_role_user

SYN = Path(__file__).parent / "engine" / "synthetic"
DESIGN = (SYN / "s4_rat_pk_per_timepoint.html").read_bytes()  # 4 decisions
OTHER_DESIGN = (SYN / "s1_dog_escalation_infusion.html").read_bytes()


@pytest.fixture
def reservation(db, seeded_company):
    return _make_reservation(db, seeded_company, _make_partner(db, seeded_company))


@pytest.fixture
def approver_headers(client, db, seeded_company):
    creds = _make_role_user(
        client,
        db,
        seeded_company,
        groups=[("facility", "Facility Plan Approver")],
    )
    return _login(client, creds)


def _url(reservation, tail=""):
    return f"/facility/reservations/{reservation.id}/plan{tail}"


def _upload(client, reservation, headers, data=DESIGN, name="design.html"):
    return client.post(
        _url(reservation, "/design/upload"),
        files={"file": (name, data, "text/html")},
        headers=headers,
    )


def _open_questions(plan):
    return [
        q
        for q in plan["analysis"]["view"]["questions"]
        if q["severity"] in ("error", "decision") and not q["answer"]
    ]


def _answer_all(client, reservation, headers):
    plan = client.get(_url(reservation), headers=headers).json()
    for q in _open_questions(plan):
        answer = q.get("default") or (q.get("options") or ["Confirmed"])[0]
        resp = client.post(
            _url(reservation, "/answers"),
            json={"question_id": q["id"], "answer": answer},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
    return client.get(_url(reservation), headers=headers).json()


def _chatter_bodies(db, reservation):
    from api.v1.chatter.models import Message as ChatterMessage

    return [
        m.body
        for m in db.query(ChatterMessage)
        .filter(ChatterMessage.res_id == reservation.id)
        .order_by(ChatterMessage.created_at)
        .all()
    ]


# ── Upload and read ─────────────────────────────────────────────────────────


def test_empty_plan_before_a_design(client, reservation, facility_user_headers):
    resp = client.get(_url(reservation), headers=facility_user_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["design"] is None and body["analysis"] is None
    assert body["editable"] is True


def test_upload_reads_the_design_into_a_model(
    client, db, reservation, facility_coordinator_headers
):
    resp = _upload(client, reservation, facility_coordinator_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["design"]["source_kind"] == "file"
    assert body["design"]["filename"] == "design.html"
    a = body["analysis"]
    assert a["status"] == "review" and a["version"] == 1
    assert a["view"]["groups"], "the group table is read"
    assert a["design_html"]
    assert any("Study design uploaded" in b for b in _chatter_bodies(db, reservation))

    hist = client.get(
        _url(reservation, "/history"), headers=facility_coordinator_headers
    )
    assert [h["reason"] for h in hist.json()] == ["read"]


def test_download_returns_the_file_as_uploaded(
    client, reservation, facility_coordinator_headers, facility_user_headers
):
    _upload(client, reservation, facility_coordinator_headers)
    resp = client.get(_url(reservation, "/design/file"), headers=facility_user_headers)
    assert resp.status_code == 200
    assert resp.content == DESIGN
    assert resp.headers["content-disposition"].startswith("attachment;")


@pytest.mark.parametrize(
    "name,data,message",
    [
        ("design.exe", b"MZ", "Upload the design as"),
        ("design.html", b"", "empty"),
        ("design.docx", b"not a zip at all", "Word document"),
    ],
)
def test_upload_refuses_what_it_cannot_read(
    client, reservation, facility_coordinator_headers, name, data, message
):
    resp = _upload(client, reservation, facility_coordinator_headers, data, name)
    assert resp.status_code == 422, resp.text
    assert message in resp.json()["details"]["fields"]["file"]
    plan = client.get(_url(reservation), headers=facility_coordinator_headers).json()
    assert plan["design"] is None, "a refused file changes nothing"


def test_same_design_twice_is_refused_and_a_new_one_supersedes(
    client, db, reservation, facility_coordinator_headers
):
    from api.v1.facility.planner.models import FacilityStudyDesign

    _upload(client, reservation, facility_coordinator_headers)
    again = _upload(client, reservation, facility_coordinator_headers)
    assert again.status_code == 422
    assert "already in use" in again.json()["details"]["fields"]["file"]

    resp = _upload(
        client, reservation, facility_coordinator_headers, OTHER_DESIGN, "v2.html"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["analysis"]["version"] == 2
    rows = (
        db.query(FacilityStudyDesign)
        .filter(FacilityStudyDesign.reservation_id == reservation.id)
        .all()
    )
    assert len(rows) == 2, "the first design is kept, superseded"
    assert sum(1 for r in rows if r.superseded_at is None) == 1


# ── Questions, edits, approval ──────────────────────────────────────────────


def test_answering_a_question_is_versioned_and_noted(
    client, db, reservation, facility_coordinator_headers
):
    plan = _upload(client, reservation, facility_coordinator_headers).json()
    q = _open_questions(plan)[0]
    resp = client.post(
        _url(reservation, "/answers"),
        json={"question_id": q["id"], "answer": "Half each", "version": 1},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    a = resp.json()["analysis"]
    assert a["version"] == 2
    answered = next(x for x in a["view"]["questions"] if x["id"] == q["id"])
    assert answered["answer"]["answer"] == "Half each"
    assert answered["answer"]["by"]
    assert any("Question answered" in b for b in _chatter_bodies(db, reservation))


def test_answer_validation(client, reservation, facility_coordinator_headers):
    plan = _upload(client, reservation, facility_coordinator_headers).json()
    q = _open_questions(plan)[0]
    blank = client.post(
        _url(reservation, "/answers"),
        json={"question_id": q["id"], "answer": "   "},
        headers=facility_coordinator_headers,
    )
    assert blank.status_code == 422
    assert blank.json()["details"]["fields"]["answer"] == "Answer is required."

    unknown = client.post(
        _url(reservation, "/answers"),
        json={"question_id": "no_such_question", "answer": "Yes"},
        headers=facility_coordinator_headers,
    )
    assert unknown.status_code == 404

    stale = client.post(
        _url(reservation, "/answers"),
        json={"question_id": q["id"], "answer": "Yes", "version": 99},
        headers=facility_coordinator_headers,
    )
    assert stale.status_code == 409
    assert "Reload" in stale.json()["message"]


def test_accept_defaults_answers_every_decision_with_a_default(
    client, reservation, facility_coordinator_headers
):
    plan = _upload(client, reservation, facility_coordinator_headers).json()
    with_default = [
        q
        for q in _open_questions(plan)
        if q["severity"] == "decision" and q.get("default")
    ]
    if not with_default:
        pytest.skip("this design asks no decision with a default")
    resp = client.post(
        _url(reservation, "/accept-defaults"), headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    after = resp.json()
    assert all(
        q["answer"] and q["answer"]["default"]
        for q in after["analysis"]["view"]["questions"]
        if q["id"] in {x["id"] for x in with_default}
    )
    again = client.post(
        _url(reservation, "/accept-defaults"), headers=facility_coordinator_headers
    )
    assert again.status_code == 409


def test_approval_needs_every_question_answered_and_the_approver_right(
    client, db, reservation, facility_coordinator_headers, approver_headers
):
    plan = _upload(client, reservation, facility_coordinator_headers).json()
    if _open_questions(plan):
        early = client.post(
            _url(reservation, "/approve"), json={}, headers=approver_headers
        )
        assert early.status_code == 409
        assert "still need an answer" in early.json()["message"]

    plan = _answer_all(client, reservation, facility_coordinator_headers)
    assert plan["analysis"]["can_approve"] is True

    # Planning is not approving.
    denied = client.post(
        _url(reservation, "/approve"), json={}, headers=facility_coordinator_headers
    )
    assert denied.status_code == 403

    resp = client.post(
        _url(reservation, "/approve"),
        json={"version": plan["analysis"]["version"]},
        headers=approver_headers,
    )
    assert resp.status_code == 200, resp.text
    a = resp.json()["analysis"]
    assert a["status"] == "approved" and a["approved_by"]
    assert any("Study model approved" in b for b in _chatter_bodies(db, reservation))

    twice = client.post(
        _url(reservation, "/approve"), json={}, headers=approver_headers
    )
    assert twice.status_code == 409


def test_editing_an_approved_model_withdraws_approval(
    client, reservation, facility_coordinator_headers, approver_headers
):
    _upload(client, reservation, facility_coordinator_headers)
    plan = _answer_all(client, reservation, facility_coordinator_headers)
    client.post(_url(reservation, "/approve"), json={}, headers=approver_headers)
    plan = client.get(_url(reservation), headers=facility_coordinator_headers).json()
    model = plan["analysis"]["model"]
    model["title"] = "Edited title"
    resp = client.put(
        _url(reservation, "/model"),
        json={
            "model": model,
            "version": plan["analysis"]["version"],
            "note": "Title fixed",
        },
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    a = resp.json()["analysis"]
    assert a["status"] == "review" and a["model"]["title"] == "Edited title"
    hist = client.get(
        _url(reservation, "/history"), headers=facility_coordinator_headers
    )
    assert hist.json()[0]["reason"] == "edit"
    assert hist.json()[0]["note"] == "Title fixed"


def test_a_broken_model_is_refused(client, reservation, facility_coordinator_headers):
    _upload(client, reservation, facility_coordinator_headers)
    resp = client.put(
        _url(reservation, "/model"),
        json={"model": {"groups": "not a list"}},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422


def test_reread_keeps_answers_to_questions_that_remain(
    client, reservation, facility_coordinator_headers
):
    plan = _upload(client, reservation, facility_coordinator_headers).json()
    q = _open_questions(plan)[0]
    client.post(
        _url(reservation, "/answers"),
        json={"question_id": q["id"], "answer": "Kept"},
        headers=facility_coordinator_headers,
    )
    resp = client.post(
        _url(reservation, "/reread"), headers=facility_coordinator_headers
    )
    assert resp.status_code == 200, resp.text
    a = resp.json()["analysis"]
    assert a["version"] == 3
    kept = next(x for x in a["view"]["questions"] if x["id"] == q["id"])
    assert kept["answer"]["answer"] == "Kept"


# ── Rights, lifecycle, tenants ──────────────────────────────────────────────


def test_read_only_user_can_look_but_not_plan(
    client, reservation, facility_user_headers, facility_coordinator_headers
):
    assert _upload(client, reservation, facility_user_headers).status_code == 403
    _upload(client, reservation, facility_coordinator_headers)
    assert (
        client.get(_url(reservation), headers=facility_user_headers).status_code == 200
    )
    assert (
        client.post(
            _url(reservation, "/reread"), headers=facility_user_headers
        ).status_code
        == 403
    )


def test_a_cancelled_reservation_is_read_only(
    client, db, reservation, facility_coordinator_headers
):
    from api.v1.facility.models import ReservationState

    _upload(client, reservation, facility_coordinator_headers)
    reservation.state = ReservationState.cancel
    db.commit()
    resp = client.post(
        _url(reservation, "/reread"), headers=facility_coordinator_headers
    )
    assert resp.status_code == 409
    assert "cancelled" in resp.json()["message"]
    plan = client.get(_url(reservation), headers=facility_coordinator_headers).json()
    assert plan["editable"] is False


def test_another_company_cannot_see_the_plan(
    client, reservation, facility_coordinator_headers, other_tenant_headers
):
    _upload(client, reservation, facility_coordinator_headers)
    assert (
        client.get(_url(reservation), headers=other_tenant_headers).status_code == 404
    )
    assert (
        client.get(
            _url(reservation, "/design/file"), headers=other_tenant_headers
        ).status_code
        == 404
    )
    assert (
        _upload(client, reservation, other_tenant_headers, OTHER_DESIGN).status_code
        == 404
    )


def test_deleting_the_reservation_removes_its_plan(
    client, db, reservation, facility_coordinator_headers
):
    from api.v1.facility.planner.models import FacilityDesignAnalysis

    _upload(client, reservation, facility_coordinator_headers)
    db.delete(reservation)
    db.commit()
    assert (
        db.query(FacilityDesignAnalysis)
        .filter(FacilityDesignAnalysis.reservation_id == reservation.id)
        .count()
        == 0
    )


# ── From the study's sales order ────────────────────────────────────────────


def _study_with_order(db, company, reservation, *, state="sale"):
    from api.v1.sales.models import SaleOrder, SaleOrderLine, SaleOrderState
    from api.v1.study_radar.models import Study

    order = SaleOrder(
        company_id=company.id,
        name=f"S{uuid.uuid4().hex[:5]}",
        partner_id=reservation.partner_id,
        date_order=date(2026, 11, 1),
        state=SaleOrderState(state),
        additional_info=DESIGN.decode(),
        note="Terms and conditions: never read",
    )
    db.add(order)
    db.flush()
    line = SaleOrderLine(
        company_id=company.id, order_id=order.id, sequence=1, description="Line one"
    )
    db.add(line)
    study = Study(company_id=company.id, title="Planner study", sale_order_id=order.id)
    db.add(study)
    db.flush()
    reservation.study_reference_id = study.id
    db.commit()
    return order, line


def test_design_from_the_studys_confirmed_sales_order(
    client, db, seeded_company, reservation, facility_coordinator_headers
):
    order, line = _study_with_order(db, seeded_company, reservation)
    source = client.get(
        _url(reservation, "/sale-order"), headers=facility_coordinator_headers
    )
    assert source.status_code == 200, source.text
    assert source.json()["order_name"] == order.name
    assert [ln["description"] for ln in source.json()["lines"]] == ["Line one"]

    resp = client.post(
        _url(reservation, "/design/sale-order"),
        json={"additional_info": True, "line_ids": []},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["design"]["source_kind"] == "sale_order"
    assert body["design"]["sale_order_name"] == order.name
    assert body["design"]["source_choice"] == {"additional_info": True, "line_ids": []}
    assert "Terms and conditions" not in body["analysis"]["design_html"]


def test_sales_order_must_be_confirmed_and_linked(
    client, db, seeded_company, reservation, facility_coordinator_headers
):
    unlinked = client.get(
        _url(reservation, "/sale-order"), headers=facility_coordinator_headers
    )
    assert unlinked.status_code == 409
    assert "study in Projects" in unlinked.json()["message"]

    _study_with_order(db, seeded_company, reservation, state="draft")
    draft = client.get(
        _url(reservation, "/sale-order"), headers=facility_coordinator_headers
    )
    assert draft.status_code == 409
    assert "isn't confirmed" in draft.json()["message"]


def test_sales_order_lines_must_belong_to_the_order(
    client, db, seeded_company, reservation, facility_coordinator_headers
):
    _study_with_order(db, seeded_company, reservation)
    resp = client.post(
        _url(reservation, "/design/sale-order"),
        json={"additional_info": False, "line_ids": [str(uuid.uuid4())]},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 422
    assert "line_ids" in resp.json()["details"]["fields"]


# ── Procedure library ───────────────────────────────────────────────────────


def test_procedure_library_override_and_reset(
    client, facility_manager_headers, facility_coordinator_headers
):
    lib = client.get("/facility/planner/library", headers=facility_coordinator_headers)
    assert lib.status_code == 200
    entry = next(e for e in lib.json() if e["built_in"])
    key = entry["key"]
    changed = {k: v for k, v in entry.items() if k not in ("customised", "built_in")}
    changed["name"] = "Renamed procedure"

    assert (
        client.put(
            f"/facility/planner/library/{key}",
            json={"entry": changed},
            headers=facility_coordinator_headers,
        ).status_code
        == 403
    ), "the library is configuration"

    resp = client.put(
        f"/facility/planner/library/{key}",
        json={"entry": changed},
        headers=facility_manager_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "Renamed procedure" and resp.json()["customised"]

    assert (
        client.delete(
            f"/facility/planner/library/{key}", headers=facility_manager_headers
        ).status_code
        == 204
    )
    lib = client.get(
        "/facility/planner/library", headers=facility_manager_headers
    ).json()
    assert next(e for e in lib if e["key"] == key)["name"] == entry["name"]


def test_procedure_library_refuses_a_bad_key_or_pattern(
    client, facility_manager_headers
):
    bad_key = client.put(
        "/facility/planner/library/Bad Key",
        json={"entry": {"name": "x", "category": "observation"}},
        headers=facility_manager_headers,
    )
    assert bad_key.status_code == 422
    bad_regex = client.put(
        "/facility/planner/library/my_proc",
        json={"entry": {"name": "x", "category": "observation", "headings": ["("]}},
        headers=facility_manager_headers,
    )
    assert bad_regex.status_code == 422
