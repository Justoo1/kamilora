"""QA common-bug rules on the assistant's own screens: conversation search
(CB-15), trimmed/whitespace-only input, title max length (CB-10) and the usage
report's date range (CB-01)."""

import uuid


def _create(client, headers, title=None):
    payload = {} if title is None else {"title": title}
    resp = client.post("/ai_assistant/conversations", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _titles(client, headers, q):
    resp = client.get(
        "/ai_assistant/conversations", params={"q": q, "size": 100}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return [c["title"] for c in resp.json()["items"]]


def test_conversation_search_matches_title(client, ai_user):
    tag = uuid.uuid4().hex[:8]
    headers = ai_user["headers"]
    _create(client, headers, f"Q3 numbers {tag}")
    _create(client, headers, "Something else")

    assert _titles(client, headers, tag) == [f"Q3 numbers {tag}"]


def test_conversation_search_treats_percent_literally(client, ai_user_b):
    headers = ai_user_b["headers"]
    _create(client, headers, "Margin at 40% target")
    _create(client, headers, "No symbols here")

    assert _titles(client, headers, "%") == ["Margin at 40% target"]


def test_whitespace_only_title_is_no_title(client, ai_user):
    created = _create(client, ai_user["headers"], "   ")
    assert created["title"] is None

    renamed = client.patch(
        f"/ai_assistant/conversations/{created['id']}",
        json={"title": "  Trimmed  "},
        headers=ai_user["headers"],
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Trimmed"


def test_title_longer_than_column_is_a_plain_field_error(client, ai_user):
    resp = client.post(
        "/ai_assistant/conversations",
        json={"title": "t" * 256},
        headers=ai_user["headers"],
    )
    assert resp.status_code == 422
    assert (
        resp.json()["details"]["fields"]["title"]
        == "Title must be 255 characters or fewer."
    )


def test_whitespace_only_message_is_required(client, ai_user):
    created = _create(client, ai_user["headers"])
    resp = client.post(
        f"/ai_assistant/conversations/{created['id']}/messages",
        json={"content": "   "},
        headers=ai_user["headers"],
    )
    assert resp.status_code == 422
    assert resp.json()["details"]["fields"]["content"] == "Content is required."


def test_usage_report_rejects_inverted_date_range(client, ai_admin_user):
    resp = client.get(
        "/ai_assistant/usage",
        params={"date_from": "2026-10-10", "date_to": "2026-10-01"},
        headers=ai_admin_user["headers"],
    )
    assert resp.status_code == 422
    assert (
        resp.json()["details"]["fields"]["date_to"]
        == "To date must be on or after From date."
    )

    same_day = client.get(
        "/ai_assistant/usage",
        params={"date_from": "2026-10-10", "date_to": "2026-10-10"},
        headers=ai_admin_user["headers"],
    )
    assert same_day.status_code == 200
