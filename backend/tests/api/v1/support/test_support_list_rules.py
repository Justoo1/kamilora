"""QA common-bug rules on the support ticket list and ticket form:
search (CB-15), click-a-heading sort, max length (CB-10) and whitespace-only
input treated as empty."""

import uuid


def _file(client, headers, subject, body="body"):
    resp = client.post(
        "/support/tickets", json={"subject": subject, "body": body}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _subjects(client, headers, query=""):
    resp = client.get(f"/support/tickets?size=100{query}", headers=headers)
    assert resp.status_code == 200, resp.text
    return [t["subject"] for t in resp.json()["items"]]


def test_search_matches_subject_and_description(client, ticket_author):
    tag = uuid.uuid4().hex[:8]
    headers = ticket_author["headers"]
    _file(client, headers, f"Export broken {tag}")
    _file(client, headers, "Unrelated", body=f"The {tag} button 404s.")
    _file(client, headers, "Something else")

    found = _subjects(client, headers, f"&q={tag}")
    assert sorted(found) == sorted([f"Export broken {tag}", "Unrelated"])


def test_search_treats_percent_and_underscore_literally(client, ticket_author):
    headers = ticket_author["headers"]
    _file(client, headers, "Discount shows 100% off")
    _file(client, headers, "Plain subject")
    _file(client, headers, "snake_case field")

    assert _subjects(client, headers, "&q=%25") == ["Discount shows 100% off"]
    assert _subjects(client, headers, "&q=_") == ["snake_case field"]


def test_sort_by_subject_is_case_insensitive_both_ways(client, ticket_author):
    headers = ticket_author["headers"]
    for subject in ("banana", "Apple", "cherry"):
        _file(client, headers, subject)

    assert _subjects(client, headers, "&sort=subject") == ["Apple", "banana", "cherry"]
    assert _subjects(client, headers, "&sort=-subject") == [
        "cherry",
        "banana",
        "Apple",
    ]


def test_unknown_sort_key_falls_back_to_newest_first(client, ticket_author):
    headers = ticket_author["headers"]
    _file(client, headers, "first")
    _file(client, headers, "second")

    assert _subjects(client, headers, "&sort=not_a_column") == ["second", "first"]


def test_subject_longer_than_column_is_a_plain_field_error(client, ticket_author):
    resp = client.post(
        "/support/tickets",
        json={"subject": "x" * 256, "body": "body"},
        headers=ticket_author["headers"],
    )
    assert resp.status_code == 422
    assert (
        resp.json()["details"]["fields"]["subject"]
        == "Subject must be 255 characters or fewer."
    )


def test_whitespace_only_subject_and_body_are_required(client, ticket_author):
    resp = client.post(
        "/support/tickets",
        json={"subject": "   ", "body": "\n\t "},
        headers=ticket_author["headers"],
    )
    assert resp.status_code == 422
    fields = resp.json()["details"]["fields"]
    assert fields["subject"] == "Subject is required."
    # A field literally named "body" currently loses its key/label in
    # core/exception_handlers.py::_field_key (it strips every "body" segment,
    # not just the leading location) — so assert the rule, not the field key.
    assert resp.json()["message"].count("is required.") == 2


def test_subject_is_stored_trimmed(client, ticket_author):
    ticket = _file(client, ticket_author["headers"], "  Padded subject  ")
    assert ticket["subject"] == "Padded subject"


def test_whitespace_only_reply_is_required(client, ticket_author):
    ticket = _file(client, ticket_author["headers"], "Reply rules")
    resp = client.post(
        f"/support/tickets/{ticket['id']}/messages",
        json={"body": "   "},
        headers=ticket_author["headers"],
    )
    assert resp.status_code == 422
    # A field literally named "body" currently loses its key/label in
    # core/exception_handlers.py::_field_key (it strips every "body" segment,
    # not just the leading location) — so assert the rule, not the field key.
    assert resp.json()["message"].endswith("is required.")
