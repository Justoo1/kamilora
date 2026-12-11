class TestOrgChartSignaturePermissions:
    def test_manager_cannot_sign(self, client, hr_manager_headers):
        # Employee Manager can read/create/update employees but signing the
        # org chart is deliberately Admin-only.
        response = client.post(
            "/hr/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=hr_manager_headers,
        )
        assert response.status_code == 403

    def test_viewer_cannot_sign(self, client, hr_viewer_headers):
        response = client.post(
            "/hr/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=hr_viewer_headers,
        )
        assert response.status_code == 403

    def test_admin_can_reach_sign_endpoint(self, client, hr_admin_headers):
        # Gets past the permission check (may still fail later for other
        # reasons, e.g. no PIN set — that's a different guard, not this one).
        response = client.post(
            "/hr/org-chart/signature",
            json={"signature": "data:image/png;base64,aGVsbG8=", "pin": "123456"},
            headers=hr_admin_headers,
        )
        assert response.status_code != 403
