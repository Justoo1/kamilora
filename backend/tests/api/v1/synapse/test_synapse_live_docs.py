"""Word and Excel attachments in the live editor (synapse/live_docs.py)."""

import io
import zipfile

import httpx
import pytest

from api.v1.synapse import live_docs
from api.v1.synapse.models import AttachmentEvent, AttachmentVersion, MessageAttachment
from core.config import config
from core.middlewares import _CSRF_EXEMPT_PREFIXES
from core.storage import open_stored

from .test_synapse_doc_diff import sheet, word

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 64


def _docx(text: str = "first draft") -> bytes:
    """A file that is a zip named .docx, which is all the upload check needs."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", f"<w:document>{text}</w:document>")
    return out.getvalue()


@pytest.fixture
def editor_on(monkeypatch):
    monkeypatch.setattr(config, "COLLABORA_URL", "http://editor.test")
    monkeypatch.setattr(config, "COLLABORA_INTERNAL_URL", "http://editor.test")
    monkeypatch.setattr(config, "WOPI_BASE_URL", "http://kamilora.test")
    monkeypatch.setattr(
        live_docs, "_editor_page_path", lambda ext: "/browser/abc/cool.html?"
    )


@pytest.fixture
def editor_off(monkeypatch):
    """No editor, whatever the machine running the tests has configured."""
    monkeypatch.setattr(config, "COLLABORA_URL", "")
    monkeypatch.setattr(config, "COLLABORA_INTERNAL_URL", "")
    monkeypatch.setattr(config, "WOPI_BASE_URL", "")


def _channel(client, user, name="live docs", **extra):
    return client.post(
        "/synapse/channels", json={"name": name, **extra}, headers=user["headers"]
    ).json()["id"]


def _share(client, user, cid, name="report.docx", data=None, ctype=DOCX_TYPE):
    data = data if data is not None else _docx()
    up = client.post(
        f"/synapse/channels/{cid}/attachments",
        files={"file": (name, data, ctype)},
        headers=user["headers"],
    )
    assert up.status_code == 201, up.text
    att = up.json()
    msg = client.post(
        f"/synapse/channels/{cid}/messages",
        json={"body": "", "attachment_ids": [att["id"]]},
        headers=user["headers"],
    )
    assert msg.status_code == 201, msg.text
    return msg.json()


def _session(client, user, attachment_id):
    return client.post(
        f"/synapse/attachments/{attachment_id}/editor-session",
        json={},
        headers=user["headers"],
    )


def _wopi(attachment_id, token, contents=False):
    tail = "/contents" if contents else ""
    return f"/synapse/wopi/files/{attachment_id}{tail}?access_token={token}"


def _save(client, attachment_id, token, data, last=False):
    headers = {"Content-Type": "application/octet-stream"}
    if last:
        headers["X-COOL-WOPI-IsExitSave"] = "true"
    # No Authorization header: the editor's server has only the pass.
    return client.post(
        _wopi(attachment_id, token, contents=True), content=data, headers=headers
    )


def test_off_until_an_editor_is_configured(client, user_a, editor_off):
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid)["attachments"][0]
    assert att["editable"] is False
    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_a["headers"])
    assert dl.status_code == 200
    assert _session(client, user_a, att["id"]).status_code == 404


def test_word_file_opens_in_the_editor_and_never_downloads(
    client, db, user_a, editor_on
):
    original = _docx("first draft")
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid, data=original)["attachments"][0]
    assert att["editable"] is True

    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_a["headers"])
    assert dl.status_code == 403

    opened = _session(client, user_a, att["id"])
    assert opened.status_code == 200, opened.text
    session = opened.json()
    assert session["can_edit"] is True
    assert session["url"].startswith(
        "http://editor.test/browser/abc/cool.html?WOPISrc="
    )
    assert f"wopi%2Ffiles%2F{att['id']}" in session["url"]
    token = session["access_token"]

    info = client.get(_wopi(att["id"], token))
    assert info.status_code == 200, info.text
    body = info.json()
    assert body["BaseFileName"] == "report.docx"
    assert body["UserFriendlyName"] == "Alice Tester"
    assert body["UserCanWrite"] is True
    assert body["DisableExport"] is True
    assert body["DisablePrint"] is True
    assert body["UserCanNotWriteRelative"] is True

    assert client.get(_wopi(att["id"], token, contents=True)).content == original

    edited = _docx("second draft, longer")
    saved = _save(client, att["id"], token, edited)
    assert saved.status_code == 200, saved.text
    assert "LastModifiedTime" in saved.json()

    # The editor now gets the saved copy; the upload itself is untouched.
    assert client.get(_wopi(att["id"], token, contents=True)).content == edited
    row = db.get(MessageAttachment, att["id"])
    assert open_stored(row.storage_backend, row.storage_key).read() == original
    assert client.get(_wopi(att["id"], token)).json()["Size"] == len(edited)

    files = client.get(f"/synapse/channels/{cid}/files", headers=user_a["headers"])
    assert files.json()["items"][0]["size_bytes"] == len(edited)

    actions = [
        e.action
        for e in db.query(AttachmentEvent)
        .filter_by(attachment_id=att["id"])
        .order_by(AttachmentEvent.created_at)
    ]
    assert actions == ["open", "save"]


def test_one_version_per_editing_session(client, db, user_a, user_b, editor_on):
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    att = _share(client, user_a, cid)["attachments"][0]
    token_a = _session(client, user_a, att["id"]).json()["access_token"]
    token_b = _session(client, user_b, att["id"]).json()["access_token"]

    assert _save(client, att["id"], token_a, _docx("one")).status_code == 200
    assert _save(client, att["id"], token_b, _docx("two"), last=True).status_code == 200

    def versions():
        db.expire_all()
        return (
            db.query(AttachmentVersion)
            .filter_by(attachment_id=att["id"])
            .order_by(AttachmentVersion.version_no)
            .all()
        )

    (first,) = versions()
    assert first.version_no == 1
    assert first.closed_at is not None
    assert first.saved_by == user_b["id"]
    assert set(first.editor_ids) == {str(user_a["id"]), str(user_b["id"])}
    assert open_stored(first.storage_backend, first.storage_key).read() == _docx("two")

    # The session ended, so the next save starts version 2.
    assert _save(client, att["id"], token_a, _docx("three")).status_code == 200
    assert [v.version_no for v in versions()] == [1, 2]
    assert versions()[1].closed_at is None


def test_a_pass_is_for_one_file_and_cannot_be_forged(client, user_a, editor_on):
    cid = _channel(client, user_a)
    one = _share(client, user_a, cid, name="one.docx")["attachments"][0]
    two = _share(client, user_a, cid, name="two.docx")["attachments"][0]
    token_one = _session(client, user_a, one["id"]).json()["access_token"]

    assert client.get(_wopi(two["id"], token_one)).status_code == 401
    assert client.get(_wopi(one["id"], token_one + "x")).status_code == 401
    assert client.get(f"/synapse/wopi/files/{one['id']}").status_code == 422
    assert _save(client, two["id"], token_one, _docx("x")).status_code == 401


def test_an_expired_pass_is_refused(client, user_a, editor_on, monkeypatch):
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid)["attachments"][0]
    token = _session(client, user_a, att["id"]).json()["access_token"]
    monkeypatch.setattr(live_docs, "_PASS_SECONDS", -1)
    assert client.get(_wopi(att["id"], token)).status_code == 401


def test_someone_who_only_sees_a_public_channel_reads(
    client, user_a, user_b, editor_on
):
    cid = _channel(client, user_a, name="notices")
    att = _share(client, user_a, cid)["attachments"][0]

    session = _session(client, user_b, att["id"]).json()
    assert session["can_edit"] is False
    info = client.get(_wopi(att["id"], session["access_token"])).json()
    assert info["UserCanWrite"] is False
    assert (
        _save(client, att["id"], session["access_token"], _docx("x")).status_code == 401
    )


def test_a_private_channel_file_is_hidden_from_outsiders(
    client, user_a, user_b, editor_on
):
    cid = _channel(client, user_a, name="private", is_private=True)
    att = _share(client, user_a, cid)["attachments"][0]
    assert _session(client, user_b, att["id"]).status_code == 404


def test_the_pass_stops_working_when_the_message_is_deleted(client, user_a, editor_on):
    cid = _channel(client, user_a)
    msg = _share(client, user_a, cid)
    att = msg["attachments"][0]
    token = _session(client, user_a, att["id"]).json()["access_token"]
    deleted = client.delete(
        f"/synapse/channels/{cid}/messages/{msg['id']}", headers=user_a["headers"]
    )
    assert deleted.status_code in (200, 204), deleted.text
    assert client.get(_wopi(att["id"], token)).status_code == 404
    assert _save(client, att["id"], token, _docx("x")).status_code == 404


def test_other_files_are_not_editable_and_still_download(client, user_a, editor_on):
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid, name="photo.png", data=PNG, ctype="image/png")[
        "attachments"
    ][0]
    assert att["editable"] is False
    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_a["headers"])
    assert dl.status_code == 200
    assert _session(client, user_a, att["id"]).status_code == 404


def test_the_editor_saves_without_a_csrf_token():
    assert "/synapse/wopi/files/abc/contents".startswith(_CSRF_EXEMPT_PREFIXES)
    assert not "/synapse/channels/abc/messages".startswith(_CSRF_EXEMPT_PREFIXES)


# ── The versions screen ───────────────────────────────────────────────────────


def _versions(client, user, attachment_id):
    return client.get(
        f"/synapse/attachments/{attachment_id}/versions", headers=user["headers"]
    )


def _changes(client, user, attachment_id, version_no):
    return client.get(
        f"/synapse/attachments/{attachment_id}/versions/{version_no}/changes",
        headers=user["headers"],
    )


def _restore(client, user, attachment_id, version_no):
    return client.post(
        f"/synapse/attachments/{attachment_id}/versions/{version_no}/restore",
        json={},
        headers=user["headers"],
    )


def test_versions_show_what_changed_and_an_earlier_one_can_be_restored(
    client, db, user_a, user_b, editor_on
):
    uploaded = word("Protocol 12", "Dose is 5 mg per animal.", "Signed by QA.")
    edited = word(
        "Protocol 12", "Dose is 10 mg per animal.", "Signed by QA.", "Reviewed."
    )
    wiped = word("Protocol 12")
    cid = _channel(client, user_a)
    client.post(f"/synapse/channels/{cid}/join", headers=user_b["headers"])
    att = _share(client, user_a, cid, data=uploaded)["attachments"][0]
    token_a = _session(client, user_a, att["id"]).json()["access_token"]
    assert _save(client, att["id"], token_a, edited, last=True).status_code == 200
    token_b = _session(client, user_b, att["id"]).json()["access_token"]
    assert _save(client, att["id"], token_b, wiped, last=True).status_code == 200

    history = _versions(client, user_b, att["id"]).json()
    assert history["can_restore"] is True
    assert [v["version_no"] for v in history["versions"]] == [2, 1, 0]
    assert [v["is_current"] for v in history["versions"]] == [True, False, False]
    assert [e["full_name"] for e in history["versions"][0]["editors"]] == ["Bob Tester"]
    assert [e["full_name"] for e in history["versions"][2]["editors"]] == [
        "Alice Tester"
    ]

    changes = _changes(client, user_b, att["id"], 1).json()
    assert (changes["compared_with"], changes["total"]) == (0, 2)
    assert {"op": "removed", "text": "5"} in changes["blocks"][0]["parts"]
    assert {"op": "added", "text": "10"} in changes["blocks"][0]["parts"]
    assert changes["blocks"][1]["parts"] == [{"op": "added", "text": "Reviewed."}]
    assert _changes(client, user_b, att["id"], 2).json()["total"] == 3
    assert _changes(client, user_b, att["id"], 0).status_code == 404
    assert _changes(client, user_b, att["id"], 9).status_code == 404

    # Bob emptied the file in version 2; Alice brings version 1 back.
    restored = _restore(client, user_a, att["id"], 1)
    assert restored.status_code == 200, restored.text
    newest = restored.json()["versions"][0]
    assert (newest["version_no"], newest["restored_from"]) == (3, 1)
    assert newest["is_current"] is True
    assert [e["full_name"] for e in newest["editors"]] == ["Alice Tester"]
    assert client.get(_wopi(att["id"], token_a, contents=True)).content == edited

    # Nothing was removed to do it, and it is on the record.
    rows = db.query(AttachmentVersion).filter_by(attachment_id=att["id"])
    assert sorted(v.version_no for v in rows) == [1, 2, 3]
    last = (
        db.query(AttachmentEvent)
        .filter_by(attachment_id=att["id"])
        .order_by(AttachmentEvent.created_at.desc())
        .first()
    )
    assert (last.action, last.version_no, last.user_id) == ("restore", 3, user_a["id"])

    assert _restore(client, user_a, att["id"], 3).status_code == 400
    assert _restore(client, user_a, att["id"], 9).status_code == 404
    # The upload itself can be brought back too.
    assert _restore(client, user_a, att["id"], 0).status_code == 200
    assert client.get(_wopi(att["id"], token_a, contents=True)).content == uploaded
    # The next save in the editor is a new version on top of the restored one.
    assert _save(client, att["id"], token_a, edited).status_code == 200
    history = _versions(client, user_a, att["id"]).json()
    assert [v["version_no"] for v in history["versions"]] == [5, 4, 3, 2, 1, 0]


def test_an_excel_file_shows_changed_cells(client, user_a, editor_on):
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    cid = _channel(client, user_a)
    att = _share(
        client,
        user_a,
        cid,
        name="weights.xlsx",
        data=sheet([["Animal", "Weight"], ["A1", 250]]),
        ctype=xlsx,
    )["attachments"][0]
    token = _session(client, user_a, att["id"]).json()["access_token"]
    after = sheet([["Animal", "Weight"], ["A1", 255], ["A2", 262]])
    assert _save(client, att["id"], token, after, last=True).status_code == 200

    blocks = _changes(client, user_a, att["id"], 1).json()["blocks"]
    assert [b["label"] for b in blocks] == ["Weights · B2", "Weights · row 3 added"]
    assert blocks[0]["parts"] == [
        {"op": "removed", "text": "250"},
        {"op": "added", "text": "255"},
    ]


def test_a_long_list_of_changes_is_cut_short(client, user_a, editor_on, monkeypatch):
    monkeypatch.setattr(live_docs, "MAX_CHANGE_BLOCKS", 2)
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid, data=word("a"))["attachments"][0]
    token = _session(client, user_a, att["id"]).json()["access_token"]
    assert _save(client, att["id"], token, word("a", "b", "c", "d")).status_code == 200
    changes = _changes(client, user_a, att["id"], 1).json()
    assert (len(changes["blocks"]), changes["total"]) == (2, 3)


def test_versions_that_cannot_be_read_say_so(client, user_a, editor_on):
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid)["attachments"][0]
    token = _session(client, user_a, att["id"]).json()["access_token"]
    assert _save(client, att["id"], token, _docx("not Word XML")).status_code == 200
    assert _changes(client, user_a, att["id"], 1).status_code == 422


def test_someone_who_only_sees_a_public_channel_cannot_restore(
    client, user_a, user_b, editor_on
):
    cid = _channel(client, user_a, name="notices")
    att = _share(client, user_a, cid, data=word("One"))["attachments"][0]
    token = _session(client, user_a, att["id"]).json()["access_token"]
    assert _save(client, att["id"], token, word("Two"), last=True).status_code == 200

    history = _versions(client, user_b, att["id"])
    assert history.status_code == 200
    assert history.json()["can_restore"] is False
    assert _changes(client, user_b, att["id"], 1).status_code == 200
    assert _restore(client, user_b, att["id"], 0).status_code == 403


def test_versions_are_hidden_from_outsiders_and_when_the_editor_is_off(
    client, user_a, user_b, editor_on, monkeypatch
):
    cid = _channel(client, user_a, name="private", is_private=True)
    att = _share(client, user_a, cid, data=word("One"))["attachments"][0]
    assert _versions(client, user_b, att["id"]).status_code == 404
    assert _changes(client, user_b, att["id"], 1).status_code == 404
    assert _restore(client, user_b, att["id"], 0).status_code == 404

    monkeypatch.setattr(config, "COLLABORA_URL", "")
    assert _versions(client, user_a, att["id"]).status_code == 404
    assert _restore(client, user_a, att["id"], 0).status_code == 404


# ── Production: on only once the web server routes to the editor ──────────────


class _Cache:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value


@pytest.fixture
def route_checked(monkeypatch, editor_on):
    """A deployment that checks the public address before switching on."""
    monkeypatch.setattr(config, "COLLABORA_CHECK_ROUTE", True)
    monkeypatch.setattr(
        config, "COLLABORA_INTERNAL_URL", "http://collabora:9980/editor"
    )
    monkeypatch.setattr(live_docs, "_route_ok", False)
    monkeypatch.setattr(live_docs, "_route_checked", None)
    cache = _Cache()
    monkeypatch.setattr(live_docs, "get_redis", lambda: cache)
    return cache


def test_off_until_the_web_server_routes_to_the_editor(
    client, user_a, route_checked, monkeypatch
):
    asked = []
    answer = {"status": 404, "text": "<html>Page not found</html>"}

    def fake_get(url, **kwargs):
        asked.append(url)
        if answer["status"] is None:
            raise httpx.ConnectError("no route to host")
        return httpx.Response(answer["status"], text=answer["text"])

    monkeypatch.setattr(live_docs.httpx, "get", fake_get)

    # No route yet: the file behaves as it did before the feature.
    cid = _channel(client, user_a)
    att = _share(client, user_a, cid)["attachments"][0]
    assert att["editable"] is False
    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_a["headers"])
    assert dl.status_code == 200
    assert _session(client, user_a, att["id"]).status_code == 404
    # Asked once, at the address a browser would use.
    assert asked == ["http://editor.test/editor/"]

    # A minute later the address does not answer at all: still off.
    answer["status"] = None
    monkeypatch.setattr(live_docs, "_route_checked", None)
    assert live_docs.enabled() is False

    # The route is added: on from the next check, with no restart.
    answer.update(status=200, text="OK")
    monkeypatch.setattr(live_docs, "_route_checked", None)
    assert live_docs.enabled() is True
    assert _session(client, user_a, att["id"]).status_code == 200
    dl = client.get(f"/synapse/attachments/{att['id']}", headers=user_a["headers"])
    assert dl.status_code == 403

    # Remembered: never asked again, here or in another worker.
    count = len(asked)
    answer.update(status=502, text="")
    assert live_docs.enabled() is True
    monkeypatch.setattr(live_docs, "_route_ok", False)
    monkeypatch.setattr(live_docs, "_route_checked", None)
    assert live_docs.enabled() is True
    assert len(asked) == count


def test_the_route_is_not_checked_unless_asked_for(
    client, user_a, editor_on, monkeypatch
):
    def fail(*args, **kwargs):
        raise AssertionError("the public address should not be asked")

    monkeypatch.setattr(live_docs.httpx, "get", fail)
    cid = _channel(client, user_a)
    assert _share(client, user_a, cid)["attachments"][0]["editable"] is True
