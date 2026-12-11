"""Tests for SEC-019: Admin bypass audit trail."""

import uuid


class TestAdminBypassAudit:
    def test_admin_write_creates_audit_event(self, client, db, admin_auth_headers):
        """Admin POST /users/ creates an admin_bypass audit event."""
        from api.v1.auth.audit import AuthEvent

        email = f"audit_test_{uuid.uuid4().hex[:6]}@test.com"
        resp = client.post(
            "/users/",
            json={"email": email, "full_name": "Audit Test"},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 201

        event = (
            db.query(AuthEvent)
            .filter(AuthEvent.event_type == "admin_bypass")
            .order_by(AuthEvent.created_at.desc())
            .first()
        )
        assert event is not None
        assert event.detail["path"] == "/users/"
        assert event.detail["method"] == "POST"

    def test_admin_patch_creates_audit_event(
        self, client, db, admin_auth_headers, verified_user
    ):
        """Admin PATCH /users/{id} creates an admin_bypass audit event."""
        from api.v1.auth.audit import AuthEvent
        from api.v1.users.models import User

        user = db.query(User).filter(User.email == verified_user["email"]).first()

        resp = client.patch(
            f"/users/{user.id}",
            json={"active": True},
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200

        event = (
            db.query(AuthEvent)
            .filter(
                AuthEvent.event_type == "admin_bypass",
                AuthEvent.detail["path"].as_string() == f"/users/{user.id}",
            )
            .first()
        )
        assert event is not None
        assert event.detail["method"] == "PATCH"

    def test_admin_get_does_not_create_audit_event(
        self, client, db, admin_auth_headers
    ):
        """Admin GET operations should NOT create admin_bypass audit events."""
        from api.v1.auth.audit import AuthEvent

        # Count existing admin_bypass events
        before_count = (
            db.query(AuthEvent).filter(AuthEvent.event_type == "admin_bypass").count()
        )

        resp = client.get("/users/all", headers=admin_auth_headers)
        assert resp.status_code == 200

        after_count = (
            db.query(AuthEvent).filter(AuthEvent.event_type == "admin_bypass").count()
        )
        assert after_count == before_count

    def test_admin_audit_event_visible_in_events_endpoint(
        self, client, db, admin_user, admin_auth_headers
    ):
        """Admin bypass events should appear in the events endpoint."""
        from api.v1.users.models import User

        email = f"visible_test_{uuid.uuid4().hex[:6]}@test.com"
        client.post(
            "/users/",
            json={"email": email, "full_name": "Visible Test"},
            headers=admin_auth_headers,
        )

        admin = db.query(User).filter(User.email == admin_user["email"]).first()

        resp = client.get(
            f"/auth/events/{admin.id}",
            headers=admin_auth_headers,
        )
        assert resp.status_code == 200
        events = resp.json()
        admin_bypass_events = [e for e in events if e["event_type"] == "admin_bypass"]
        assert len(admin_bypass_events) >= 1
