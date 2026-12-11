# TODO: A threaded/concurrent stress test of the SELECT FOR UPDATE row lock
# introduced in SOP-102b belongs here, but thread-based concurrency tests are
# flaky in CI against a shared DB session. The lock is exercised under load in
# staging instead. This file only proves the happy-path increment is contiguous
# and unique under sequential inserts.

import uuid


def _new_type_payload() -> dict:
    suffix = uuid.uuid4().hex[:6]
    return {
        "name": f"Doc Type {suffix}",
        "code_prefix": f"DT-{suffix}",
    }


def test_sequential_creates_produce_unique_contiguous_type_counts(
    client, sop_admin_headers
):
    type_resp = client.post(
        "/sop_tracker/document_types/",
        json=_new_type_payload(),
        headers=sop_admin_headers,
    )
    assert type_resp.status_code == 201, type_resp.text
    type_id = type_resp.json()["id"]

    counts = []
    for i in range(10):
        response = client.post(
            "/sop_tracker/documents/",
            json={"name": f"Doc {i}", "type_id": type_id},
            headers=sop_admin_headers,
        )
        assert response.status_code == 201, response.text
        counts.append(response.json()["type_count"])

    assert counts == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
