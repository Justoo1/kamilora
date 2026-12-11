import io
import uuid

from PIL import Image

from core.security import generate_otp


def _png_bytes(size=(8, 8)):
    img = Image.new("RGB", size, color=(80, 120, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def _register_and_verify(client, db, email, password="TestPassword123!"):
    from api.v1.users.models import User

    client.post("/auth/register", json={"email": email, "password": password})
    user = db.query(User).filter(User.email == email).first()
    otp = generate_otp(user.secret)
    client.post("/auth/verify-email", json={"email": email, "otp": otp})
    db.refresh(user)
    return user


# ── Own profile ──────────────────────────────────────────────────────────────


class TestOwnProfileUpdate:
    def test_update_full_name(self, client, auth_headers):
        resp = client.patch(
            "/user_profiles/update",
            data={"full_name": "New Name"},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["full_name"] == "New Name"

    def test_omitted_full_name_does_not_clear_it(self, client, auth_headers):
        # Regression: a request that only touches the picture (full_name
        # field absent entirely) must not wipe out the existing name.
        set_resp = client.patch(
            "/user_profiles/update",
            data={"full_name": "Keep Me"},
            headers=auth_headers,
        )
        assert set_resp.status_code == 200, set_resp.text

        resp = client.patch(
            "/user_profiles/update",
            files={"picture": ("avatar.png", _png_bytes(), "image/png")},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["full_name"] == "Keep Me"

    def test_upload_picture_returns_server_relative_url(self, client, auth_headers):
        # Regression: previously returned an absolute on-disk path the
        # frontend could never resolve to an image.
        resp = client.patch(
            "/user_profiles/update",
            files={"picture": ("avatar.png", _png_bytes(), "image/png")},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        picture = resp.json()["picture"]
        assert picture is not None
        assert picture.startswith("/uploads/profile_pics/")


# ── Admin editing another user's profile ─────────────────────────────────────


class TestAdminEditsOtherUserProfile:
    def test_admin_can_update_another_users_name(self, client, db, admin_auth_headers):
        target = _register_and_verify(
            client, db, f"target_{uuid.uuid4().hex[:8]}@test.com"
        )
        resp = client.patch(
            f"/user_profiles/{target.id}/update",
            data={"full_name": "Admin Set This"},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["full_name"] == "Admin Set This"

    def test_admin_can_upload_picture_for_another_user(
        self, client, db, admin_auth_headers
    ):
        target = _register_and_verify(
            client, db, f"target_{uuid.uuid4().hex[:8]}@test.com"
        )
        resp = client.patch(
            f"/user_profiles/{target.id}/update",
            files={"picture": ("avatar.png", _png_bytes(), "image/png")},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["picture"].startswith("/uploads/profile_pics/")

    def test_non_admin_cannot_update_another_users_profile(
        self, client, db, auth_headers
    ):
        target = _register_and_verify(
            client, db, f"target_{uuid.uuid4().hex[:8]}@test.com"
        )
        resp = client.patch(
            f"/user_profiles/{target.id}/update",
            data={"full_name": "Nope"},
            headers=auth_headers,
        )
        assert resp.status_code == 403
