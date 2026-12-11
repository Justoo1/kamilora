"""Study planner, phase 5: protocols and amendments compared with the study
model, and the housing-room finder and weekly workload views
(docs/FACILITY_STUDY_PLANNER_DESIGN.md)."""

from datetime import date, timedelta
from pathlib import Path

import pytest

from ..conftest import (
    _make_partner,
    _make_reservation,
    _make_reservation_line,
    _make_room,
)
from .test_apply import _apply, _approved, _safe_first_dose

SYN = Path(__file__).parent / "engine" / "synthetic"
P1_DESIGN = (SYN / "p1_design.html").read_bytes()
P1_PROTOCOL = (SYN / "p1_protocol.html").read_bytes()


def _url(reservation, tail=""):
    return f"/facility/reservations/{reservation.id}/plan{tail}"


@pytest.fixture
def p1_reservation(db, seeded_company, client, facility_coordinator_headers):
    res = _make_reservation(db, seeded_company, _make_partner(db, seeded_company))
    resp = client.post(
        _url(res, "/design/upload"),
        files={"file": ("design.html", P1_DESIGN, "text/html")},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    return res


def _upload_protocol(
    client,
    reservation,
    headers,
    kind="protocol",
    data=P1_PROTOCOL,
    name="protocol.html",
):
    return client.post(
        _url(reservation, "/protocols"),
        files={"file": (name, data, "text/html")},
        data={"kind": kind},
        headers=headers,
    )


# ── Protocols ───────────────────────────────────────────────────────────────


def test_a_protocol_is_read_and_compared(
    client, db, p1_reservation, facility_coordinator_headers
):
    from api.v1.chatter.models import Message

    resp = _upload_protocol(client, p1_reservation, facility_coordinator_headers)
    assert resp.status_code == 200, resp.text
    latest = resp.json()["latest"]
    assert latest["number"] == 1 and latest["kind"] == "protocol"
    assert latest["differences"], "the invented protocol differs from its design"
    assert all(
        {"id", "title", "design", "protocol", "kind"} <= set(d)
        for d in latest["differences"]
    )
    notes = [
        m.body or ""
        for m in db.query(Message).filter(Message.res_id == p1_reservation.id)
    ]
    assert any("Protocol 1 uploaded" in n for n in notes)

    file_ = client.get(
        _url(p1_reservation, f"/protocols/{latest['id']}/file"),
        headers=facility_coordinator_headers,
    )
    assert file_.status_code == 200 and file_.content == P1_PROTOCOL


def test_taking_the_protocols_version_makes_a_new_model_version(
    client, p1_reservation, facility_coordinator_headers
):
    latest = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers
    ).json()["latest"]
    before = client.get(
        _url(p1_reservation), headers=facility_coordinator_headers
    ).json()["analysis"]["version"]
    diff = next(d for d in latest["differences"] if d["kind"] != "info")
    resp = client.post(
        _url(p1_reservation, f"/protocols/{latest['id']}/apply"),
        json={"choices": {diff["id"]: "protocol"}, "version": before},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["plan"]["analysis"]["version"] == before + 1
    assert body["plan"]["analysis"]["status"] == "review"
    assert body["protocols"]["latest"]["status"] == "applied"
    hist = client.get(
        _url(p1_reservation, "/history"), headers=facility_coordinator_headers
    ).json()
    assert hist[0]["reason"] == "edit" and "Protocol 1" in hist[0]["note"]


def test_keeping_the_design_changes_nothing_but_is_recorded(
    client, p1_reservation, facility_coordinator_headers
):
    latest = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers
    ).json()["latest"]
    before = client.get(
        _url(p1_reservation), headers=facility_coordinator_headers
    ).json()["analysis"]["version"]
    diff = next(d for d in latest["differences"] if d["kind"] != "info")
    resp = client.post(
        _url(p1_reservation, f"/protocols/{latest['id']}/apply"),
        json={"choices": {diff["id"]: "design"}},
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["plan"]["analysis"]["version"] == before
    assert resp.json()["protocols"]["latest"]["status"] == "reviewed"
    assert resp.json()["protocols"]["latest"]["choices"][diff["id"]] == "design"


def test_protocol_refusals(
    client, p1_reservation, facility_coordinator_headers, facility_user_headers
):
    bad_kind = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers, kind="memo"
    )
    assert (
        bad_kind.status_code == 422 and "kind" in bad_kind.json()["details"]["fields"]
    )
    bad_type = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers, name="protocol.exe"
    )
    assert bad_type.status_code == 422
    nothing = _upload_protocol(
        client,
        p1_reservation,
        facility_coordinator_headers,
        data=b"<p>Hello</p>",
        name="memo.html",
    )
    assert (
        nothing.status_code == 422
        and "Nothing to plan" in nothing.json()["details"]["fields"]["file"]
    )
    assert (
        _upload_protocol(client, p1_reservation, facility_user_headers).status_code
        == 403
    )

    latest = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers
    ).json()["latest"]
    wrong = client.post(
        _url(p1_reservation, f"/protocols/{latest['id']}/apply"),
        json={"choices": {"no-such-difference": "protocol"}},
        headers=facility_coordinator_headers,
    )
    assert wrong.status_code == 422
    stale = client.post(
        _url(p1_reservation, f"/protocols/{latest['id']}/apply"),
        json={"choices": {latest["differences"][0]["id"]: "protocol"}, "version": 999},
        headers=facility_coordinator_headers,
    )
    assert stale.status_code == 409


def test_an_amendment_lists_no_missing_items(
    client, p1_reservation, facility_coordinator_headers
):
    protocol = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers
    ).json()["latest"]
    amendment = _upload_protocol(
        client, p1_reservation, facility_coordinator_headers, kind="amendment"
    ).json()
    assert amendment["latest"]["number"] == 2 and len(amendment["history"]) == 2
    assert not [d for d in amendment["latest"]["differences"] if d["kind"] == "missing"]
    missing = [d for d in protocol["differences"] if d["kind"] == "missing"]
    assert len(amendment["latest"]["differences"]) == len(
        protocol["differences"]
    ) - len(missing)


def test_another_company_cannot_see_protocols(
    client, p1_reservation, facility_coordinator_headers, other_tenant_headers
):
    _upload_protocol(client, p1_reservation, facility_coordinator_headers)
    assert (
        client.get(
            _url(p1_reservation, "/protocols"), headers=other_tenant_headers
        ).status_code
        == 404
    )


# ── Find a housing room ─────────────────────────────────────────────────────


def test_the_housing_finder_counts_bookings_and_turnaround(
    client, db, seeded_company, facility_coordinator_headers, facility_manager_headers
):
    from api.v1.facility.models import ReservationState

    tag = date.today().isoformat()
    busy = _make_room(db, seeded_company, name=f"Finder busy {tag}", capacity=40)
    free = _make_room(db, seeded_company, name=f"Finder free {tag}", capacity=40)
    small = _make_room(db, seeded_company, name=f"Finder small {tag}", capacity=2)
    start = date(2031, 3, 3)
    res = _make_reservation(
        db,
        seeded_company,
        _make_partner(db, seeded_company),
        checkin_date=start,
        checkout_date=start + timedelta(days=10),
        state=ReservationState.confirm,
    )
    _make_reservation_line(db, seeded_company, res, busy)

    resp = client.get(
        f"/facility/planner/housing-finder?start={start.isoformat()}&days=5&animals=10",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = {r["room_id"]: r for r in body["rooms"]}
    turnaround = body["turnaround_days"]
    assert (
        rows[str(free.id)]["free_from"] == start.isoformat()
        and rows[str(free.id)]["wait_days"] == 0
    )
    assert (
        rows[str(busy.id)]["free_from"]
        == (start + timedelta(days=10 + turnaround + 1)).isoformat()
    )
    assert str(small.id) not in rows, "too small for 10 animals"

    bad = client.get(
        f"/facility/planner/housing-finder?start={start.isoformat()}&days=0",
        headers=facility_coordinator_headers,
    )
    assert bad.status_code == 422


# ── Workload by week ────────────────────────────────────────────────────────


@pytest.mark.usefixtures("configured")
def test_workload_counts_booked_hours_per_person(
    client,
    db,
    reservation,
    trained_people,
    facility_coordinator_headers,
    approver_headers,
):
    _approved(client, reservation, facility_coordinator_headers, approver_headers)
    safe, _ = _safe_first_dose(client, reservation, facility_coordinator_headers)
    assert (
        _apply(client, reservation, facility_coordinator_headers, safe).status_code
        == 200
    )
    resp = client.get(
        f"/facility/planner/workload?start={(date.fromisoformat(safe) - timedelta(days=10)).isoformat()}&weeks=6",
        headers=facility_coordinator_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["weeks"]) == 6
    ours = [
        p for p in body["people"] if p["user_id"] in {str(u.id) for u in trained_people}
    ]
    assert ours and any(sum(p["booked"]) > 0 for p in ours)
    assert all(len(p["available"]) == 6 and p["available"][0] <= 40 for p in ours)
    too_long = client.get(
        f"/facility/planner/workload?start={safe}&weeks=99",
        headers=facility_coordinator_headers,
    )
    assert too_long.status_code == 422
