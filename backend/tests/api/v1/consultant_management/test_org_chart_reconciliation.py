"""Regression tests for Consultant Management's org-chart reconciliation —
mirrors api/v1/hr/services.py::_reconcile_saved_layout so both modules behave
the same way: a saved layout is merged against the live consultant/employee
roster on every read (new consultant/employee shows up, departed ones drop
off, edges are always recomputed fresh from live manager_id data) instead of
being wiped and rebuilt from scratch on every change."""

from api.v1.consultant_management.schemas import (
    ConsultantOrgChartNode,
    ConsultantOrgChartVariant,
)
from api.v1.consultant_management.services import _reconcile_saved_layout


def _node(id_, name, job_title=None, manager_id=None):
    return ConsultantOrgChartNode(
        id=id_, name=name, job_title=job_title, avatar=None, manager_id=manager_id
    )


class TestReconcileMergesInMissingNodes:
    def test_consultant_missing_entirely_from_saved_records_is_merged_in(self):
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-newcomer", "New Consultant", manager_id="e-ceo"),
        ]
        records = [{"id": "e-ceo", "text": "The CEO"}]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        node_ids = {r["id"] for r in result if "from" not in r}
        edges = [r for r in result if "from" in r]

        assert node_ids == {"e-ceo", "c-newcomer"}
        assert any(e["from"] == "e-ceo" and e["to"] == "c-newcomer" for e in edges)

    def test_existing_saved_node_positions_are_preserved_untouched(self):
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-existing", "Existing Consultant", manager_id="e-ceo"),
            _node("c-newcomer", "New Consultant", manager_id="e-ceo"),
        ]
        existing_positioned_node = {
            "id": "c-existing",
            "text": "stale text from an older save",
            "type": "card",
            "x": 250,
            "y": 130,
        }
        records = [
            {"id": "e-ceo", "text": "The CEO", "x": 630, "y": 0},
            existing_positioned_node,
        ]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        # Position and any other saved layout fields survive untouched...
        existing = nodes_by_id["c-existing"]
        assert existing["type"] == "card"
        assert existing["x"] == 250
        assert existing["y"] == 130
        # ...but the display text is refreshed from the live record rather
        # than trusting the stale copy baked in at the last save.
        assert existing["text"] == "Existing Consultant\n"
        assert "c-newcomer" in nodes_by_id

    def test_existing_node_text_refreshes_on_rename(self):
        # A consultant renamed after their org-chart node was saved must show
        # the new name on the very next read — not the name frozen at save
        # time — while their manually-dragged position is untouched.
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-renamed", "New Name", job_title="New Title", manager_id="e-ceo"),
        ]
        records = [
            {"id": "e-ceo", "text": "The CEO", "x": 630, "y": 0},
            {"id": "c-renamed", "text": "Old Name\nOld Title", "x": 250, "y": 130},
        ]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        renamed = nodes_by_id["c-renamed"]
        assert renamed["text"] == "New Name\nNew Title"
        assert renamed["x"] == 250
        assert renamed["y"] == 130

    def test_consultant_no_longer_active_is_dropped(self):
        # Simulates a consultant who was deleted, or whose manager was
        # cleared (get_consultant_org_chart_nodes only returns consultants
        # with a manager set) — they must not linger in the saved layout.
        live_nodes = [_node("e-ceo", "The CEO")]
        records = [
            {"id": "e-ceo", "text": "The CEO"},
            {"id": "c-gone", "text": "Departed Consultant"},
            {"id": "e-ceo-c-gone", "from": "e-ceo", "to": "c-gone", "type": "line"},
        ]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        node_ids = {r["id"] for r in result if "from" not in r}

        assert node_ids == {"e-ceo"}

    def test_edges_are_recomputed_fresh_not_carried_over_stale(self):
        live_nodes = [
            _node("e-old-manager", "Old Manager"),
            _node("e-new-manager", "New Manager", manager_id="e-old-manager"),
            _node("c-consultant", "A Consultant", manager_id="e-new-manager"),
        ]
        records = [
            {"id": "e-old-manager", "text": "Old Manager"},
            {"id": "e-new-manager", "text": "New Manager"},
            {"id": "c-consultant", "text": "A Consultant"},
            {
                "id": "e-old-manager-c-consultant",
                "from": "e-old-manager",
                "to": "c-consultant",
                "type": "line",
            },
        ]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        edges = [r for r in result if "from" in r]

        assert any(
            e["from"] == "e-new-manager" and e["to"] == "c-consultant" for e in edges
        )
        assert not any(
            e["from"] == "e-old-manager" and e["to"] == "c-consultant" for e in edges
        )


class TestReconcileMergedNodePosition:
    """Mirrors api/v1/hr/services.py's TestReconcileMergedNodePosition — a
    node merged in with no saved position anchors near the nearest positioned
    neighbor instead of being left for DHTMLX's own placement, which could
    strand it far outside a manually-arranged layout."""

    def test_anchors_on_rightmost_positioned_sibling(self):
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-report1", "Report One", manager_id="e-ceo"),
            _node("c-report2", "Report Two", manager_id="e-ceo"),
            _node("c-newcomer", "New Consultant", manager_id="e-ceo"),
        ]
        records = [
            {"id": "e-ceo", "text": "The CEO", "x": 90, "y": 0, "height": 90},
            {"id": "c-report1", "text": "Report One", "x": 0, "y": 130, "height": 90},
            {"id": "c-report2", "text": "Report Two", "x": 180, "y": 130, "height": 90},
        ]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        newcomer = nodes_by_id["c-newcomer"]
        assert newcomer["x"] == 180 + 40
        assert newcomer["y"] == 130 + 90 + 40

    def test_anchors_on_parent_when_no_sibling_is_positioned_yet(self):
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-newcomer", "New Consultant", manager_id="e-ceo"),
        ]
        records = [{"id": "e-ceo", "text": "The CEO", "x": 90, "y": 0, "height": 90}]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        newcomer = nodes_by_id["c-newcomer"]
        assert newcomer["x"] == 90
        assert newcomer["y"] == 0 + 90 + 40

    def test_left_coordinate_less_when_nothing_nearby_is_positioned(self):
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-newcomer", "New Consultant", manager_id="e-ceo"),
        ]
        records = [{"id": "e-ceo", "text": "The CEO"}]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        assert "x" not in nodes_by_id["c-newcomer"]

    def test_multiple_unpositioned_siblings_stack_without_overlapping(self):
        live_nodes = [
            _node("e-ceo", "The CEO"),
            _node("c-report", "A Report", manager_id="e-ceo"),
            _node("c-newcomer1", "New Consultant One", manager_id="e-ceo"),
            _node("c-newcomer2", "New Consultant Two", manager_id="e-ceo"),
        ]
        records = [
            {"id": "e-ceo", "text": "The CEO", "x": 90, "y": 0, "height": 90},
            {"id": "c-report", "text": "A Report", "x": 0, "y": 130, "height": 90},
        ]
        result = _reconcile_saved_layout(
            records, live_nodes, ConsultantOrgChartVariant.standard
        )
        nodes_by_id = {r["id"]: r for r in result if "from" not in r}

        n1, n2 = nodes_by_id["c-newcomer1"], nodes_by_id["c-newcomer2"]
        assert (n1["x"], n1["y"]) != (n2["x"], n2["y"])
        assert n2["y"] > n1["y"]
