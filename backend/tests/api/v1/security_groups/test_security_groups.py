class TestSecurityGroups:
    def test_list_groups_authenticated(self, client, auth_headers):
        response = client.get("/security_groups/groups", headers=auth_headers)
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert "total" in data
        # Groups are seeded at startup from APP_PERMISSIONS configs
        assert data["total"] >= 0

    def test_list_groups_contains_expected_roles(self, client, auth_headers):
        # Walk every page. The endpoint paginates at 50 by default, and the
        # registry now holds >100 groups across all modules, so asserting
        # against page one alone would fail whenever a module is added -- as it
        # did when study_radar registered its seventeen roles.
        group_names = []
        page = 1
        while True:
            response = client.get(
                f"/security_groups/groups?page={page}&size=100", headers=auth_headers
            )
            assert response.status_code == 200
            body = response.json()
            group_names.extend(g["name"] for g in body["items"])
            if page >= body["pages"]:
                break
            page += 1

        # These roles are defined in users/permissions.py
        assert "Administrator" in group_names
        assert "Internal User" in group_names
        assert "External User" in group_names

    def test_list_groups_unauthenticated(self, client):
        response = client.get("/security_groups/groups")
        assert response.status_code == 401
