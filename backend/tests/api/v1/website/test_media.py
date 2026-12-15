"""The media library."""

from .conftest import (
    block,
    delete,
    get,
    message,
    pages_by_slug,
    patch,
    png,
    post,
    put,
    upload,
)


def test_upload_picture_makes_smaller_copies(client, manager, site):
    h = manager["headers"]
    item = upload(
        client, h, png(2000, 1000), name="Sports Day.png", alt_text="  Pupils   racing "
    )
    assert item["kind"] == "image" and item["mime_type"] == "image/png"
    assert (item["width"], item["height"]) == (2000, 1000)
    assert sorted(item["sizes"], key=int) == ["400", "800", "1600"]
    assert item["alt_text"] == "Pupils racing" and item["file_name"] == "Sports Day.png"
    assert item["used_in"] == []

    small = upload(client, h, png(300, 200))
    assert small["sizes"] == {}


def test_upload_pdf_and_refuse_other_types(client, manager, site):
    h = manager["headers"]
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    r = client.post(
        "/website/media",
        headers=h,
        files={"file": ("Prospectus.pdf", pdf, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "document" and r.json()["sizes"] == {}

    # A script named like a picture is refused: the type is read from the bytes.
    r = client.post(
        "/website/media",
        headers=h,
        files={"file": ("x.png", b"<html><script>1</script></html>", "image/png")},
    )
    assert r.status_code in (400, 422)
    r = client.post(
        "/website/media",
        headers=h,
        files={"file": ("x.png", b"\x89PNG\r\n\x1a\n" + b"0" * 64, "image/png")},
    )
    assert r.status_code in (400, 422)


def test_list_search_kind_and_rename(client, manager, site):
    h = manager["headers"]
    a = upload(client, h, name="alpha.png")
    upload(client, h, name="beta.png")
    assert [m["file_name"] for m in get(client, h, "/media", q="ALPH")["items"]] == [
        "alpha.png"
    ]
    assert get(client, h, "/media", kind="document")["total"] == 0
    assert [
        m["file_name"] for m in get(client, h, "/media", sort="file_name")["items"]
    ] == ["alpha.png", "beta.png"]
    out = patch(
        client,
        h,
        f"/media/{a['id']}",
        {"file_name": "Front gate.jpg", "alt_text": "The front gate"},
    )
    # The type stays the file's own.
    assert out["file_name"] == "Front gate.png" and out["alt_text"] == "The front gate"


def test_file_in_use_cannot_be_deleted(client, manager, site):
    h = manager["headers"]
    used = upload(client, h, name="used.png")
    free = upload(client, h, name="free.png")
    home = pages_by_slug(client, h)["home"]
    put(
        client,
        h,
        f"/pages/{home['id']}/content",
        {"content": [block("image", media_id=used["id"])]},
    )
    assert get(client, h, f"/media/{used['id']}")["used_in"] == ["Page: Home"]

    r = client.delete(f"/website/media/{used['id']}", headers=h)
    assert r.status_code == 409 and "Page: Home" in message(r.json())
    result = post(client, h, "/media/bulk-delete", {"ids": [used["id"], free["id"]]})
    assert result["deleted"] == 1 and [f["label"] for f in result["failed"]] == [
        "used.png"
    ]

    patch(client, h, "/site", {"logo_media_id": used["id"]})
    put(
        client,
        h,
        f"/pages/{home['id']}/content",
        {"content": [block("hero", heading="Hi")]},
    )
    assert get(client, h, f"/media/{used['id']}")["used_in"] == ["Site logo"]
    patch(client, h, "/site", {"logo_media_id": None})
    delete(client, h, f"/media/{used['id']}")


def test_a_document_is_not_a_picture(client, manager, site):
    h = manager["headers"]
    pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    doc = client.post(
        "/website/media", headers=h, files={"file": ("a.pdf", pdf, "application/pdf")}
    ).json()
    r = client.patch("/website/site", headers=h, json={"logo_media_id": doc["id"]})
    assert r.status_code == 422 and "Choose a picture" in message(r.json())
