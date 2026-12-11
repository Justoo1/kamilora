"""Regression tests for _reconcile_saved_layout's handling of a forest of
manager-less employees (multiple "roots"). The real top-of-org executive
(who legitimately has no manager) must stay the visual root of the diagram.
Anyone else who simply hasn't been assigned a manager yet — and, since a
forest is disjoint, anyone hanging off them too — is left off the board
entirely rather than shown as a floating placeholder; they appear the moment
someone sets their manager."""

from api.v1.hr.schemas import OrgChartEmployee, OrgChartVariant
from api.v1.hr.services import _reconcile_saved_layout


def _emp(id_, name, job_title=None, manager_id=None):
    return OrgChartEmployee(
        id=id_,
        name=name,
        job_title=job_title,
        avatar=None,
        manager_id=manager_id,
        department_name=None,
    )


class TestReconcileSingleRoot:
    def test_single_root_is_untouched(self):
        employees = [
            _emp("ceo", "The CEO"),
            _emp("report", "A Report", manager_id="ceo"),
        ]
        records = [
            {"id": "ceo", "text": "The CEO"},
            {"id": "report", "text": "A Report"},
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        ids = {r["id"] for r in result if "from" not in r}
        assert ids == {"ceo", "report"}


class TestReconcileMultipleRoots:
    def test_stray_unassigned_employee_is_dropped_from_the_board(self):
        # ceo has two direct reports; stray has none and no manager set yet.
        # The chart must keep ceo's whole tree and simply omit stray — not
        # show them as a floating "Unassigned" entity.
        employees = [
            _emp("ceo", "The CEO", job_title="President & CEO"),
            _emp("report1", "Report One", manager_id="ceo"),
            _emp("report2", "Report Two", manager_id="ceo"),
            _emp("stray", "Kennedy Amankrah"),  # no manager_id — not yet assigned
        ]
        records = [
            {"id": "ceo", "text": "The CEO"},
            {"id": "report1", "text": "Report One"},
            {"id": "report2", "text": "Report Two"},
            {"id": "stray", "text": "Kennedy Amankrah"},
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)

        node_ids = {r["id"] for r in result if "from" not in r}
        edges = [r for r in result if "from" in r]

        assert node_ids == {"ceo", "report1", "report2"}
        assert "stray" not in node_ids
        assert not any(e["to"] == "stray" or e["from"] == "stray" for e in edges)
        # ceo's real reports are untouched
        assert any(e["from"] == "ceo" and e["to"] == "report1" for e in edges)
        assert any(e["from"] == "ceo" and e["to"] == "report2" for e in edges)

    def test_stray_employee_with_their_own_reports_is_also_dropped(self):
        # A second, disconnected manager ("stray_lead") with their own report
        # ("stray_report") — neither belongs to the true org tree yet, so
        # both must be omitted, not just the leaf.
        employees = [
            _emp("ceo", "The CEO"),
            _emp("report1", "Report One", manager_id="ceo"),
            _emp("report2", "Report Two", manager_id="ceo"),
            _emp("stray_lead", "Stray Lead"),
            _emp("stray_report", "Stray Report", manager_id="stray_lead"),
        ]
        records = [
            {"id": "ceo", "text": "The CEO"},
            {"id": "report1", "text": "Report One"},
            {"id": "report2", "text": "Report Two"},
            {"id": "stray_lead", "text": "Stray Lead"},
            {"id": "stray_report", "text": "Stray Report"},
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        node_ids = {r["id"] for r in result if "from" not in r}

        assert node_ids == {"ceo", "report1", "report2"}

    def test_tie_breaks_deterministically_on_first_root(self):
        # Two roots with zero descendants each — pick the first one
        # encountered (stable, not arbitrary-per-call) as the visible root.
        employees = [_emp("a", "Alpha"), _emp("b", "Bravo")]
        records = [{"id": "a", "text": "Alpha"}, {"id": "b", "text": "Bravo"}]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        node_ids = {r["id"] for r in result if "from" not in r}

        assert node_ids == {"a"}


class TestReconcileMergesInMissingEmployees:
    """Regression coverage for the bug where an employee could be completely
    absent from the saved layout — no node, no edge at all — with no way to
    self-correct short of "Rebuild from live data" wiping the custom saved
    arrangement. Reconciliation must merge them in on the very next read,
    without disturbing anyone already present."""

    def test_employee_missing_entirely_from_saved_records_is_merged_in(self):
        # "newcomer" isn't in records at all yet — not even a bare node (this
        # is the exact shape the bug produced: some write-time patch path
        # missed them completely, e.g. because that variant hadn't been
        # explicitly saved yet at the moment they were created/reassigned).
        employees = [
            _emp("ceo", "The CEO"),
            _emp("newcomer", "New Hire", job_title="Analyst", manager_id="ceo"),
        ]
        records = [{"id": "ceo", "text": "The CEO"}]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)

        node_ids = {r["id"] for r in result if "from" not in r}
        edges = [r for r in result if "from" in r]

        assert node_ids == {"ceo", "newcomer"}
        assert any(e["from"] == "ceo" and e["to"] == "newcomer" for e in edges)

    def test_existing_saved_node_positions_are_preserved_untouched(self):
        # A manually-dragged position ("Edit Layout" -> "Save Layout") on an
        # existing node must survive reconciliation — merging in a newcomer
        # must never reset anyone else's custom arrangement.
        employees = [
            _emp("ceo", "The CEO"),
            _emp("report", "A Report", manager_id="ceo"),
            _emp("newcomer", "New Hire", manager_id="ceo"),
        ]
        existing_report_node = {
            "id": "report",
            "text": "stale text from an older save",
            "type": "card",
            "x": 250,
            "y": 130,
            "width": 210,
            "height": 90,
        }
        records = [
            {"id": "ceo", "text": "The CEO", "x": 630, "y": 0},
            existing_report_node,
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        # Position and any other saved layout fields survive untouched...
        report = nodes_by_id["report"]
        assert report["type"] == "card"
        assert report["x"] == 250
        assert report["y"] == 130
        assert report["width"] == 210
        assert report["height"] == 90
        # ...but the display text is refreshed from the live record rather
        # than trusting the stale copy baked in at the last save.
        assert report["text"] == "A Report\n"
        assert "newcomer" in nodes_by_id

    def test_existing_node_text_refreshes_on_rename(self):
        # An employee renamed after their org-chart node was saved must show
        # the new name on the very next read — not the name frozen at save
        # time — while their manually-dragged position is untouched.
        employees = [
            _emp("ceo", "The CEO"),
            _emp("renamed", "New Name", job_title="New Title", manager_id="ceo"),
        ]
        records = [
            {"id": "ceo", "text": "The CEO", "x": 630, "y": 0},
            {"id": "renamed", "text": "Old Name\nOld Title", "x": 250, "y": 130},
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        renamed = nodes_by_id["renamed"]
        assert renamed["text"] == "New Name\nNew Title"
        assert renamed["x"] == 250
        assert renamed["y"] == 130

    def test_edges_are_recomputed_fresh_not_carried_over_stale(self):
        # A stale saved edge pointing at the WRONG manager (simulating any
        # write-time patch that failed to update it) must be corrected on the
        # very next read, since edges are always derived from the live
        # manager_id rather than trusted from the saved blob.
        employees = [
            _emp("old_manager", "Old Manager"),
            _emp("new_manager", "New Manager", manager_id="old_manager"),
            _emp("emp", "An Employee", manager_id="new_manager"),
        ]
        records = [
            {"id": "old_manager", "text": "Old Manager"},
            {"id": "new_manager", "text": "New Manager"},
            {"id": "emp", "text": "An Employee"},
            {
                "id": "old_manager-emp",
                "from": "old_manager",
                "to": "emp",
                "type": "line",
            },
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        edges = [r for r in result if "from" in r]

        assert any(e["from"] == "new_manager" and e["to"] == "emp" for e in edges)
        assert not any(e["from"] == "old_manager" and e["to"] == "emp" for e in edges)


class TestReconcileMergedNodePosition:
    """A node merged in with no saved position must not be left for DHTMLX's
    own placement once neighbors nearby already have manual coordinates —
    that's what stretched a newly-added employee off to the side of the
    viewport, forcing a scroll to find them. Instead it's anchored near the
    nearest positioned neighbor (rightmost sibling, or the parent)."""

    def test_anchors_on_rightmost_positioned_sibling(self):
        employees = [
            _emp("ceo", "The CEO"),
            _emp("report1", "Report One", manager_id="ceo"),
            _emp("report2", "Report Two", manager_id="ceo"),
            _emp("newcomer", "New Hire", manager_id="ceo"),
        ]
        records = [
            {"id": "ceo", "text": "The CEO", "x": 90, "y": 0, "height": 90},
            {"id": "report1", "text": "Report One", "x": 0, "y": 130, "height": 90},
            {"id": "report2", "text": "Report Two", "x": 180, "y": 130, "height": 90},
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        newcomer = nodes_by_id["newcomer"]
        assert newcomer["x"] == 180 + 40
        assert newcomer["y"] == 130 + 90 + 40

    def test_anchors_on_parent_when_no_sibling_is_positioned_yet(self):
        employees = [
            _emp("ceo", "The CEO"),
            _emp("newcomer", "New Hire", manager_id="ceo"),
        ]
        records = [{"id": "ceo", "text": "The CEO", "x": 90, "y": 0, "height": 90}]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        newcomer = nodes_by_id["newcomer"]
        assert newcomer["x"] == 90
        assert newcomer["y"] == 0 + 90 + 40

    def test_left_coordinate_less_when_nothing_nearby_is_positioned(self):
        # Nobody in this subtree has ever been through "Edit Layout" — leave
        # it for DHTMLX's own auto-arrange rather than inventing coordinates.
        employees = [
            _emp("ceo", "The CEO"),
            _emp("newcomer", "New Hire", manager_id="ceo"),
        ]
        records = [{"id": "ceo", "text": "The CEO"}]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        assert "x" not in nodes_by_id["newcomer"]

    def test_multiple_unpositioned_siblings_stack_without_overlapping(self):
        employees = [
            _emp("ceo", "The CEO"),
            _emp("report", "A Report", manager_id="ceo"),
            _emp("newcomer1", "New Hire One", manager_id="ceo"),
            _emp("newcomer2", "New Hire Two", manager_id="ceo"),
        ]
        records = [
            {"id": "ceo", "text": "The CEO", "x": 90, "y": 0, "height": 90},
            {"id": "report", "text": "A Report", "x": 0, "y": 130, "height": 90},
        ]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        n1, n2 = nodes_by_id["newcomer1"], nodes_by_id["newcomer2"]
        # Each successive unpositioned sibling anchors on the previous one,
        # so they stack diagonally instead of landing on the same spot.
        assert (n1["x"], n1["y"]) != (n2["x"], n2["y"])
        assert n2["y"] > n1["y"]

    def test_existing_positioned_node_is_never_moved(self):
        employees = [
            _emp("ceo", "The CEO"),
            _emp("report", "A Report", manager_id="ceo"),
        ]
        report_node = {"id": "report", "text": "A Report\n", "x": 250, "y": 130}
        records = [{"id": "ceo", "text": "The CEO", "x": 90, "y": 0}, report_node]
        result = _reconcile_saved_layout(records, employees, OrgChartVariant.standard)
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        assert nodes_by_id["report"] == report_node
