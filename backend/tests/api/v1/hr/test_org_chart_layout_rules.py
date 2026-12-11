"""HR org chart layout settings: the manual / rules switch and what the chart
endpoint returns in rules mode (core/org_chart_layout.py)."""

from .test_org_chart import _create_employee_db

RULES = {
    "layout_mode": "rules",
    "rules": {"default_direction": "compact", "teams": {}},
}


def _nodes(records):
    return {r["id"]: r for r in records if "from" not in r}


def _cleanup(db, company_id, *employees):
    from api.v1.hr.models import HrOrgChartData

    for emp in reversed(employees):
        db.delete(emp)
    db.query(HrOrgChartData).filter(HrOrgChartData.company_id == company_id).delete()
    db.commit()


class TestOrgChartSettings:
    def test_defaults_to_manual_before_anything_is_saved(
        self, client, isolated_hr_admin_headers
    ):
        resp = client.get("/hr/org-chart/settings", headers=isolated_hr_admin_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json() == {
            "layout_mode": "manual",
            "rules": {"default_direction": "compact", "teams": {}},
        }

    def test_save_and_read_back(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        body = {
            "layout_mode": "rules",
            "rules": {
                "default_direction": "row",
                "teams": {
                    "m1": {"direction": "column", "collapsed": True},
                    # Restates the default — not kept.
                    "m2": {"direction": None, "collapsed": False},
                },
            },
        }
        try:
            put = client.put(
                "/hr/org-chart/settings", json=body, headers=isolated_hr_admin_headers
            )
            assert put.status_code == 200, put.text
            got = client.get(
                "/hr/org-chart/settings", headers=isolated_hr_admin_headers
            ).json()
            assert got["layout_mode"] == "rules"
            assert got["rules"]["default_direction"] == "row"
            assert got["rules"]["teams"] == {
                "m1": {"direction": "column", "collapsed": True}
            }
        finally:
            _cleanup(db, isolated_hr_company.id)

    def test_invalid_direction_is_a_422(self, client, isolated_hr_admin_headers):
        body = {**RULES, "rules": {"teams": {"m1": {"direction": "diagonal"}}}}
        resp = client.put(
            "/hr/org-chart/settings", json=body, headers=isolated_hr_admin_headers
        )
        assert resp.status_code == 422, resp.text

    def test_viewer_cannot_change_the_layout_mode(self, client, hr_viewer_headers):
        resp = client.put(
            "/hr/org-chart/settings", json=RULES, headers=hr_viewer_headers
        )
        assert resp.status_code == 403, resp.text

    def test_viewer_can_read_the_settings(self, client, hr_viewer_headers):
        resp = client.get("/hr/org-chart/settings", headers=hr_viewer_headers)
        assert resp.status_code == 200, resp.text


class TestRulesModeChart:
    def test_new_hire_flows_in_with_no_stored_positions(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        cid = isolated_hr_company.id
        boss = _create_employee_db(db, cid, first_name="Boss", last_name="One")
        zed = _create_employee_db(
            db, cid, first_name="Zed", last_name="Z", manager_id=boss.id
        )
        headers = isolated_hr_admin_headers
        new = None
        try:
            # A hand-arranged layout with a nudge on Zed, saved in manual mode.
            client.put(
                "/hr/org-chart?variant=standard",
                json={
                    "records": [
                        {"id": str(boss.id), "text": "Boss One", "x": 0, "y": 0},
                        {"id": str(zed.id), "text": "Zed Z", "dx": -80, "dy": 0},
                    ]
                },
                headers=headers,
            )
            client.put("/hr/org-chart/settings", json=RULES, headers=headers)

            new = _create_employee_db(
                db, cid, first_name="Amy", last_name="A", manager_id=boss.id
            )
            resp = client.get("/hr/org-chart?variant=standard", headers=headers)
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["layout_mode"] == "rules"

            nodes = _nodes(body["records"])
            assert set(nodes) == {str(boss.id), str(zed.id), str(new.id)}
            for node in nodes.values():
                assert not {"x", "y", "dx", "dy"} & node.keys()
            # Boss's team manages nobody → compact stacks it in a column, and
            # the team is drawn in name order (Amy before Zed).
            assert nodes[str(boss.id)]["dir"] == "vertical"
            edges = [r for r in body["records"] if "from" in r]
            assert [e["to"] for e in edges] == [str(new.id), str(zed.id)]

            # The rules-mode chart is never written back over the saved layout.
            from api.v1.hr.models import HrOrgChartData

            row = (
                db.query(HrOrgChartData).filter(HrOrgChartData.company_id == cid).one()
            )
            db.refresh(row)
            assert any(r.get("dx") == -80 for r in row.data)
        finally:
            _cleanup(db, cid, *(e for e in (boss, zed, new) if e))

    def test_switching_back_to_manual_restores_the_saved_layout(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        cid = isolated_hr_company.id
        boss = _create_employee_db(db, cid, first_name="Boss", last_name="Two")
        zed = _create_employee_db(
            db, cid, first_name="Zed", last_name="Y", manager_id=boss.id
        )
        headers = isolated_hr_admin_headers
        try:
            client.put(
                "/hr/org-chart?variant=standard",
                json={
                    "records": [
                        {"id": str(boss.id), "text": "Boss Two"},
                        {"id": str(zed.id), "text": "Zed Y", "dx": -80, "dy": 0},
                    ]
                },
                headers=headers,
            )
            client.put("/hr/org-chart/settings", json=RULES, headers=headers)
            client.put(
                "/hr/org-chart/settings",
                json={**RULES, "layout_mode": "manual"},
                headers=headers,
            )
            body = client.get("/hr/org-chart?variant=standard", headers=headers).json()
            assert body["layout_mode"] == "manual"
            assert _nodes(body["records"])[str(zed.id)]["dx"] == -80
        finally:
            _cleanup(db, cid, boss, zed)

    def test_rules_apply_to_the_job_function_view_too(
        self, client, db, isolated_hr_admin_headers, isolated_hr_company
    ):
        cid = isolated_hr_company.id
        boss = _create_employee_db(db, cid, first_name="Boss", last_name="Three")
        headers = isolated_hr_admin_headers
        try:
            client.put("/hr/org-chart/settings", json=RULES, headers=headers)
            body = client.get(
                "/hr/org-chart?variant=job_function", headers=headers
            ).json()
            assert body["layout_mode"] == "rules"
            assert str(boss.id) in _nodes(body["records"])
        finally:
            _cleanup(db, cid, boss)
