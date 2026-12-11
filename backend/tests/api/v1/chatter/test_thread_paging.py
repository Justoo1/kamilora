"""The thread is paged: the latest page first, older ones on demand through
``before``, and a count so the header can say how much history there is
(CRM QA round 1, Q9)."""


def test_thread_pages_back_with_before_and_the_count_covers_it_all(
    client, hr_admin, seeded_employee
):
    emp_id = seeded_employee["id"]
    headers = hr_admin["headers"]
    for i in range(1, 4):
        r = client.post(
            f"/chatter/employees/{emp_id}/messages",
            json={"body": f"page note {i}"},
            headers=headers,
        )
        assert r.status_code == 201, r.text

    r = client.get(f"/chatter/employees/{emp_id}/messages/count", headers=headers)
    assert r.status_code == 200, r.text
    total = r.json()["total"]
    assert total >= 3

    # The latest page: the newest two, oldest first, as the timeline reads.
    r = client.get(f"/chatter/employees/{emp_id}/messages?limit=2", headers=headers)
    assert r.status_code == 200, r.text
    latest = r.json()
    assert [m["body"] for m in latest] == ["page note 2", "page note 3"]

    # Everything before that page — and nothing from it — makes up the rest.
    r = client.get(
        f"/chatter/employees/{emp_id}/messages",
        params={"limit": 200, "before": latest[0]["created_at"]},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    older = [m["body"] for m in r.json()]
    assert "page note 1" in older
    assert "page note 2" not in older and "page note 3" not in older
    assert len(older) + len(latest) == total
