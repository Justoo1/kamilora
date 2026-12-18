"""Student photos and ID cards: upload, what is kept, who may do what, where
the photo shows (lists, registers, the offline bundle) and the card PDFs."""

import io
import os

import pytest
from PIL import Image

from .conftest import S, new_student, post, thread


@pytest.fixture(autouse=True)
def local_storage(monkeypatch, tmp_path):
    from core import storage

    monkeypatch.setattr(storage, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "_r2_configured", lambda: False)
    return tmp_path


def jpeg(size=(1200, 900), color=(200, 30, 30), exif_orientation=None) -> bytes:
    img = Image.new("RGB", size, color)
    out = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(out, format="JPEG", exif=exif.tobytes())
    else:
        img.save(out, format="JPEG")
    return out.getvalue()


def png_with_alpha() -> bytes:
    img = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def upload(client, headers, student_id, data, name="photo.jpg", status=200):
    r = client.put(
        f"{S}/students/{student_id}/photo",
        headers=headers,
        files={"file": (name, data, "image/jpeg")},
    )
    assert r.status_code == status, r.text
    return r.json()


def test_upload_replace_and_remove(client, db, manager, viewer, local_storage):
    h = manager["headers"]
    kid = new_student(client, h, first_name="Kofi", last_name="Mensah")
    assert kid["photo_version"] is None
    r = client.get(f"{S}/students/{kid['id']}/photo", headers=h)
    assert r.status_code == 404

    out = upload(client, h, kid["id"], jpeg(exif_orientation=6))
    first_version = out["photo_version"]
    assert first_version

    # The stored photo is upright (EXIF 6 = rotated a quarter turn), at most
    # 800 px, and carries no EXIF; the thumbnail is a 200 px square.
    r = client.get(f"{S}/students/{kid['id']}/photo", headers=viewer["headers"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert "private" in r.headers["cache-control"]
    full = Image.open(io.BytesIO(r.content))
    assert full.size == (600, 800)
    assert not full.getexif()
    r = client.get(
        f"{S}/students/{kid['id']}/photo", headers=h, params={"size": "thumb"}
    )
    assert Image.open(io.BytesIO(r.content)).size == (200, 200)

    from api.v1.school.models import SchStudent

    row = db.get(SchStudent, __import__("uuid").UUID(kid["id"]))
    db.refresh(row)
    first_file = os.path.join(local_storage, row.photo_key)
    assert os.path.exists(first_file)

    # Replacing writes a new file and removes the old one.
    out = upload(client, h, kid["id"], png_with_alpha(), name="kofi.png")
    assert out["photo_version"] != first_version
    assert not os.path.exists(first_file)

    r = client.delete(f"{S}/students/{kid['id']}/photo", headers=h)
    assert r.status_code == 200 and r.json()["photo_version"] is None
    assert client.get(f"{S}/students/{kid['id']}/photo", headers=h).status_code == 404
    db.refresh(row)
    assert row.photo_key is None and row.photo_thumb is None

    trail = thread(client, h, "sch_students", kid["id"])
    assert "Photo added." in trail
    assert "Photo replaced." in trail
    assert "Photo removed." in trail


def test_refused_files(client, manager):
    h = manager["headers"]
    kid = new_student(client, h)
    r = upload(client, h, kid["id"], b"not an image at all", name="x.jpg", status=422)
    assert "isn't a photo we can read" in r["message"]
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic" + b"\x00" * 64
    r = upload(client, h, kid["id"], heic, name="IMG_0001.HEIC", status=422)
    assert "HEIC" in r["message"] and "JPEG" in r["message"]
    gif = io.BytesIO()
    Image.new("RGB", (10, 10)).save(gif, format="GIF")
    upload(client, h, kid["id"], gif.getvalue(), name="x.gif", status=422)
    big = jpeg() + b"\x00" * (10 * 1024 * 1024)
    r = upload(client, h, kid["id"], big, status=422)
    assert "the most is 10 MB" in r["message"]
    upload(client, h, kid["id"], b"", status=422)


def test_who_may(client, manager, registrar, viewer, outsider):
    kid = new_student(client, manager["headers"])
    upload(client, viewer["headers"], kid["id"], jpeg(), status=403)
    upload(client, registrar["headers"], kid["id"], jpeg())
    r = client.delete(f"{S}/students/{kid['id']}/photo", headers=viewer["headers"])
    assert r.status_code == 403
    r = client.get(f"{S}/students/{kid['id']}/photo", headers=outsider["headers"])
    assert r.status_code == 403
    r = client.get(f"{S}/students/{kid['id']}/id-card", headers=outsider["headers"])
    assert r.status_code == 403


def test_other_company_cannot_reach(client, db, manager):
    from .conftest import make_user

    kid = new_student(client, manager["headers"])
    upload(client, manager["headers"], kid["id"], jpeg())

    from api.v1.company.models import Company

    other = Company(company_name="Elsewhere", timezone="Africa/Accra")
    db.add(other)
    db.commit()
    stranger = make_user(db, other, "School Manager")
    r = client.get(f"{S}/students/{kid['id']}/photo", headers=stranger["headers"])
    assert r.status_code == 404
    upload(client, stranger["headers"], kid["id"], jpeg(), status=404)


def test_photo_shows_in_lists_and_register(client, manager, setup):
    h = manager["headers"]
    p3a = setup["p3a"]["id"]
    kid = new_student(client, h, first_name="Esi", class_id=p3a)
    version = upload(client, h, kid["id"], jpeg())["photo_version"]

    listed = client.get(f"{S}/students", headers=h, params={"q": "Esi"}).json()
    assert listed["items"][0]["photo_version"] == version
    r = client.get(f"{S}/classes/{p3a}/students", headers=h)
    assert r.json()[0]["photo_version"] == version


def test_register_and_offline_bundle_carry_the_photo(client, db, school, setup):
    from .conftest import make_user

    boss = make_user(db, school, "School Manager")
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    group = (
        db.query(SecurityGroup)
        .filter(
            SecurityGroup.app_name == "attendance",
            SecurityGroup.name == "Attendance Manager",
        )
        .first()
    )
    db.add(
        UserGroup(
            user_id=__import__("uuid").UUID(boss["id"]),
            group_id=group.id,
            company_id=school.id,
        )
    )
    db.commit()
    h = boss["headers"]
    p3a = setup["p3a"]["id"]
    kid = new_student(
        client, h, first_name="Yaw", admission_date="2025-09-01", class_id=p3a
    )
    version = upload(client, h, kid["id"], jpeg())["photo_version"]

    r = client.get(
        "/attendance/sheet",
        headers=h,
        params={"class_id": p3a, "date": "2026-01-15"},
    )
    assert r.status_code == 200, r.text
    lines = {ln["student_id"]: ln for ln in r.json()["lines"]}
    assert lines[kid["id"]]["photo_version"] == version

    r = client.get(f"{S}/offline/bundle", headers=h, params={"scope": "all"})
    assert r.status_code == 200, r.text
    student = next(s for s in r.json()["students"] if s["id"] == kid["id"])
    assert student["photo"].startswith("data:image/jpeg;base64,")


def test_photo_matches(client, manager, registrar, viewer):
    h = manager["headers"]
    a = new_student(client, h, student_number="STU0042")
    b = new_student(client, h, student_number="STU0043")
    upload(client, h, b["id"], jpeg())
    r = client.post(
        f"{S}/students/photo-matches",
        headers=registrar["headers"],
        json={"names": ["stu0042.JPG", "class/STU 0043.png", "nobody.jpg", "README"]},
    )
    assert r.status_code == 200, r.text
    got = {m["name"]: m for m in r.json()}
    assert got["stu0042.JPG"]["student_id"] == a["id"]
    assert got["stu0042.JPG"]["has_photo"] is False
    assert got["class/STU 0043.png"]["student_id"] == b["id"]
    assert got["class/STU 0043.png"]["has_photo"] is True
    assert got["nobody.jpg"]["student_id"] is None
    assert got["README"]["student_id"] is None
    r = client.post(
        f"{S}/students/photo-matches", headers=viewer["headers"], json={"names": []}
    )
    assert r.status_code == 403


def test_deleting_a_student_deletes_the_photo(client, db, manager, local_storage):
    h = manager["headers"]
    kid = new_student(client, h)
    upload(client, h, kid["id"], jpeg())
    from api.v1.school.models import SchStudent

    row = db.get(SchStudent, __import__("uuid").UUID(kid["id"]))
    db.refresh(row)
    path = os.path.join(local_storage, row.photo_key)
    assert os.path.exists(path)
    r = client.delete(f"{S}/students/{kid['id']}", headers=h)
    assert r.status_code == 204, r.text
    assert not os.path.exists(path)


def test_id_cards(client, manager, viewer, setup):
    h = manager["headers"]
    p3a = setup["p3a"]["id"]
    kid = new_student(client, h, first_name="Abena", class_id=p3a)
    upload(client, h, kid["id"], jpeg())
    new_student(client, h, first_name="Kojo", class_id=p3a)

    r = client.get(f"{S}/students/{kid['id']}/id-card", headers=viewer["headers"])
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    r = client.get(f"{S}/classes/{p3a}/id-cards", headers=viewer["headers"])
    assert r.status_code == 200 and r.content.startswith(b"%PDF")

    empty = post(
        client,
        h,
        "/classes",
        {
            "name": "Primary 3Z",
            "academic_year_id": setup["this_year"]["id"],
            "grade_level_id": setup["p3"]["id"],
        },
    )
    r = client.get(f"{S}/classes/{empty['id']}/id-cards", headers=h)
    assert r.status_code == 422
    assert "has no students" in r.text


def test_id_card_content(db, school, manager, client, setup):
    """The card carries the name, number, class, year and a QR code."""
    from api.v1.school.services import id_cards

    captured = {}

    def fake_render(template, ctx):
        captured.update(ctx)
        return b"%PDF-fake"

    import api.v1.school.services.id_cards as mod

    original = mod.render_pdf
    mod.render_pdf = fake_render
    try:
        kid = new_student(
            client,
            manager["headers"],
            first_name="Akua",
            last_name="Darko",
            student_number="STU0777",
            class_id=setup["p3a"]["id"],
        )
        id_cards.student_card_pdf(
            db, __import__("uuid").UUID(kid["id"]), company_id=school.id
        )
    finally:
        mod.render_pdf = original
    card = captured["cards"][0]
    assert card["name"] == "Akua Darko"
    assert card["number"] == "STU0777"
    assert card["class_name"] == "Primary 3A"
    assert card["year"] == "2025/26"
    assert str(card["valid_until"]) == "2026-07-31"
    assert card["photo"] is None and card["initials"] == "AD"
    assert card["qr"].startswith("data:image/svg+xml;base64,")
    assert captured["sheet"] is False
