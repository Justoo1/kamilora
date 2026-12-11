"""A consultant's photo: the linked user's / employee's photo, else one
uploaded on the consultant (only allowed when no link supplies one)."""

import uuid

import pytest

BASE = "/consultant_management"


def _png_bytes() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2, 2), "red").save(buf, format="PNG")
    return buf.getvalue()


def _create(client, headers, **extra):
    resp = client.post(
        f"{BASE}/",
        json={"name": f"Photo {uuid.uuid4().hex[:6]}", **extra},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _upload(client, headers, consultant_id):
    return client.post(
        f"{BASE}/{consultant_id}/photo",
        files={"picture": ("me.png", _png_bytes(), "image/png")},
        headers=headers,
    )


@pytest.fixture
def linked_user(db, seeded_company):
    """A user in the company whose profile has a picture."""
    from api.v1.user_profiles.models import UserProfile
    from tests.helpers.users import create_verified_user

    user = create_verified_user(
        db,
        email=f"linked_{uuid.uuid4().hex[:8]}@example.com",
        company_id=seeded_company.id,
    )
    profile = user.profile or UserProfile(user_id=user.id)
    profile.full_name = "Linda Linked"
    profile.picture = "/uploads/profile_pics/linda.png"
    db.add(profile)
    db.commit()
    db.refresh(user)
    return user


class TestUploadedPhoto:
    def test_upload_and_remove(self, client, consultant_admin_headers):
        c = _create(client, consultant_admin_headers)
        assert c["photo"] is None and c["photo_source"] is None

        resp = _upload(client, consultant_admin_headers, c["id"])
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["photo"] and body["photo_source"] == "upload"

        listed = client.get(
            f"{BASE}/?q={c['name']}", headers=consultant_admin_headers
        ).json()["items"]
        assert listed[0]["photo"] == body["photo"]

        removed = client.delete(
            f"{BASE}/{c['id']}/photo", headers=consultant_admin_headers
        )
        assert removed.status_code == 200
        assert removed.json()["photo"] is None

    def test_viewer_cannot_upload(
        self, client, consultant_admin_headers, consultant_viewer_headers
    ):
        c = _create(client, consultant_admin_headers)
        assert _upload(client, consultant_viewer_headers, c["id"]).status_code == 403

    def test_not_an_image_refused(self, client, consultant_admin_headers):
        c = _create(client, consultant_admin_headers)
        resp = client.post(
            f"{BASE}/{c['id']}/photo",
            files={"picture": ("x.png", b"not an image", "image/png")},
            headers=consultant_admin_headers,
        )
        assert resp.status_code in (400, 415, 422)


class TestLinkedPhoto:
    def test_linked_user_photo_is_used(
        self, client, consultant_admin_headers, linked_user
    ):
        c = _create(client, consultant_admin_headers, user_id=str(linked_user.id))
        assert c["linked_user"]["name"] == "Linda Linked"
        assert c["photo"] == "/uploads/profile_pics/linda.png"
        assert c["photo_source"] == "user"
        # The linked photo wins — nothing to upload over it.
        assert _upload(client, consultant_admin_headers, c["id"]).status_code == 409

    def test_linked_employee_photo_is_used(
        self, client, db, consultant_admin_headers, seeded_employee
    ):
        seeded_employee.avatar = "/uploads/profile_pics/emp.png"
        db.commit()
        c = _create(
            client, consultant_admin_headers, employee_id=str(seeded_employee.id)
        )
        assert c["linked_employee"]["name"] == "Manager One"
        assert c["photo"] == "/uploads/profile_pics/emp.png"
        assert c["photo_source"] == "employee"

    def test_link_without_a_photo_still_allows_upload(
        self, client, consultant_admin_headers, seeded_employee
    ):
        c = _create(
            client, consultant_admin_headers, employee_id=str(seeded_employee.id)
        )
        assert c["photo"] is None
        resp = _upload(client, consultant_admin_headers, c["id"])
        assert resp.status_code == 200, resp.text
        assert resp.json()["photo_source"] == "upload"

    def test_one_consultant_per_user(
        self, client, consultant_admin_headers, linked_user
    ):
        first = _create(client, consultant_admin_headers, user_id=str(linked_user.id))
        resp = client.post(
            f"{BASE}/",
            json={"name": "Second", "user_id": str(linked_user.id)},
            headers=consultant_admin_headers,
        )
        assert resp.status_code == 422
        assert first["name"] in resp.text

    def test_unknown_employee_refused(self, client, consultant_admin_headers):
        resp = client.post(
            f"{BASE}/",
            json={"name": "X", "employee_id": str(uuid.uuid4())},
            headers=consultant_admin_headers,
        )
        assert resp.status_code == 422

    def test_link_change_is_audited_and_unlink_clears(
        self, client, consultant_admin_headers, linked_user
    ):
        c = _create(client, consultant_admin_headers)
        resp = client.put(
            f"{BASE}/{c['id']}",
            json={"user_id": str(linked_user.id)},
            headers=consultant_admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["photo_source"] == "user"
        resp = client.put(
            f"{BASE}/{c['id']}",
            json={"user_id": None},
            headers=consultant_admin_headers,
        )
        assert resp.json()["linked_user"] is None
        assert resp.json()["photo"] is None

    def test_linkable_users_lists_company_accounts(
        self, client, consultant_admin_headers, linked_user
    ):
        resp = client.get(f"{BASE}/linkable-users", headers=consultant_admin_headers)
        assert resp.status_code == 200, resp.text
        assert any(u["id"] == str(linked_user.id) for u in resp.json())
