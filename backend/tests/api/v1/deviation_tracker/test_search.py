"""``q`` text search on the deviation and CAPA list routes — what lets a user
(and the AI Assistant's generic search) find a record by the number they
quote, e.g. DEV-2026-0027, without paging through every record.

Shared-tenant test DB: each test searches for text unique to its own rows.
"""

from __future__ import annotations

import uuid

from .conftest import auth_only


def _create(client, headers, description: str) -> dict:
    resp = client.post(
        "/deviation_tracker/deviations",
        headers=auth_only(headers),
        json={
            "record_type": "deviation",
            "description": description,
            "date_of_occurrence": "2026-01-01",
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _search(client, headers, path: str, q: str) -> list[dict]:
    resp = client.get(
        f"/deviation_tracker/{path}",
        headers=auth_only(headers),
        params={"q": q, "size": 100},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


def test_search_by_number_and_description(client, seeded_config, dvt_reporter_headers):
    marker = f"needle-{uuid.uuid4().hex[:8]}"
    created = _create(client, dvt_reporter_headers, f"Freezer alarm {marker}")
    other = _create(client, dvt_reporter_headers, f"Unrelated {uuid.uuid4().hex}")

    by_text = _search(client, dvt_reporter_headers, "deviations", marker.upper())
    assert [r["id"] for r in by_text] == [created["id"]]  # case-insensitive

    by_number = _search(
        client, dvt_reporter_headers, "deviations", created["deviation_number"]
    )
    ids = {r["id"] for r in by_number}
    assert created["id"] in ids and other["id"] not in ids


def test_search_treats_wildcards_literally(client, seeded_config, dvt_reporter_headers):
    marker = uuid.uuid4().hex[:8]
    literal = _create(client, dvt_reporter_headers, f"rate 50%_{marker}")
    _create(client, dvt_reporter_headers, f"rate 50Xy{marker}")

    hits = _search(client, dvt_reporter_headers, "deviations", f"50%_{marker}")
    assert [r["id"] for r in hits] == [literal["id"]]


def test_capa_search_by_number(
    client, db, seeded_company, seeded_config, dvt_reporter_headers
):
    from api.v1.deviation_tracker.services import capa as capa_service

    deviation = _create(client, dvt_reporter_headers, f"CAPA source {uuid.uuid4().hex}")
    capa = capa_service.spawn_capa_from_deviation(
        db, uuid.UUID(deviation["id"]), company_id=seeded_company.id, actor_id=None
    )
    db.commit()

    hits = _search(client, dvt_reporter_headers, "capas", capa.capa_number)
    assert str(capa.id) in {r["id"] for r in hits}
