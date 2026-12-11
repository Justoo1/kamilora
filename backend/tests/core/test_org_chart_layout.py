"""Rule-based org chart layout (core/org_chart_layout.py) — what the rules turn
into on the DHTMLX records both org charts draw."""

import pytest
from pydantic import ValidationError

from core.org_chart_layout import (
    MAX_TEAM_RULES,
    DefaultTeamDirection,
    OrgChartLayoutRules,
    OrgChartSettings,
    TeamDirection,
    TeamRule,
    apply_layout_rules,
    dump_rules,
    load_settings,
)


def _edge(manager, report):
    return {"id": f"{manager}-{report}", "from": manager, "to": report, "type": "line"}


# boss → (lead, solo); lead → (amy, zed). `solo` manages nobody.
RECORDS = [
    {"id": "boss", "text": "Boss"},
    {"id": "lead", "text": "Lead"},
    {"id": "solo", "text": "Solo"},
    {"id": "zed", "text": "Zed"},
    {"id": "amy", "text": "Amy"},
    _edge("boss", "solo"),
    _edge("boss", "lead"),
    _edge("lead", "zed"),
    _edge("lead", "amy"),
]
NAMES = {"boss": "Boss", "lead": "Lead", "solo": "Solo", "zed": "Zed", "amy": "amy"}


def _nodes(records):
    return {r["id"]: r for r in records if "from" not in r}


def _apply(rules: OrgChartLayoutRules, records=RECORDS):
    return apply_layout_rules(records, rules, names=NAMES)


class TestDefaultDirection:
    def test_compact_stacks_only_teams_where_nobody_manages_anyone(self):
        nodes = _nodes(_apply(OrgChartLayoutRules()))
        # lead's team (amy, zed) manages nobody → column.
        assert nodes["lead"]["dir"] == "vertical"
        # boss's team holds lead, who manages people → row.
        assert "dir" not in nodes["boss"]

    def test_row_default_leaves_every_team_in_a_row(self):
        rules = OrgChartLayoutRules(default_direction=DefaultTeamDirection.row)
        assert all("dir" not in n for n in _nodes(_apply(rules)).values())

    def test_column_default_stacks_every_team(self):
        rules = OrgChartLayoutRules(default_direction=DefaultTeamDirection.column)
        nodes = _nodes(_apply(rules))
        assert nodes["boss"]["dir"] == "vertical"
        assert nodes["lead"]["dir"] == "vertical"

    def test_people_without_a_team_get_no_direction(self):
        nodes = _nodes(
            _apply(OrgChartLayoutRules(default_direction=DefaultTeamDirection.column))
        )
        assert "dir" not in nodes["solo"]
        assert "dir" not in nodes["amy"]


class TestTeamRules:
    def test_a_managers_rule_beats_the_default(self):
        rules = OrgChartLayoutRules(
            teams={
                "boss": TeamRule(direction=TeamDirection.column),
                "lead": TeamRule(direction=TeamDirection.row),
            }
        )
        nodes = _nodes(_apply(rules))
        assert nodes["boss"]["dir"] == "vertical"
        assert "dir" not in nodes["lead"]

    def test_rule_without_a_direction_follows_the_default(self):
        rules = OrgChartLayoutRules(teams={"lead": TeamRule(collapsed=True)})
        nodes = _nodes(_apply(rules))
        assert nodes["lead"]["dir"] == "vertical"  # compact default
        assert nodes["lead"]["open"] is False

    def test_collapse_only_applies_to_someone_with_a_team(self):
        rules = OrgChartLayoutRules(teams={"solo": TeamRule(collapsed=True)})
        assert "open" not in _nodes(_apply(rules))["solo"]

    def test_rule_for_someone_no_longer_on_the_chart_is_ignored(self):
        rules = OrgChartLayoutRules(
            teams={"gone": TeamRule(direction=TeamDirection.column)}
        )
        assert set(_nodes(_apply(rules))) == {"boss", "lead", "solo", "zed", "amy"}


class TestNoStoredPositions:
    def test_manual_nudges_and_positions_are_dropped(self):
        records = [
            {"id": "boss", "text": "Boss", "x": 5, "y": 6, "dx": -80, "dy": 130},
            {"id": "amy", "text": "Amy", "x": 1, "y": 2, "dir": "vertical"},
            _edge("boss", "amy"),
        ]
        rules = OrgChartLayoutRules(default_direction=DefaultTeamDirection.row)
        for node in _nodes(apply_layout_rules(records, rules, names={})).values():
            assert not {"x", "y", "dx", "dy", "dir", "open"} & node.keys()

    def test_card_content_is_kept(self):
        records = [{"id": "boss", "text": "Boss", "title": "B", "img": "/a.png"}]
        node = apply_layout_rules(records, OrgChartLayoutRules(), names={})[0]
        assert node == {"id": "boss", "text": "Boss", "title": "B", "img": "/a.png"}


class TestTeamOrder:
    def test_each_team_is_drawn_in_name_order_ignoring_case(self):
        # DHTMLX draws siblings in the order of their connectors.
        edges = [r for r in _apply(OrgChartLayoutRules()) if "from" in r]
        assert [e["to"] for e in edges if e["from"] == "lead"] == ["amy", "zed"]
        assert [e["to"] for e in edges if e["from"] == "boss"] == ["lead", "solo"]

    def test_every_connector_is_kept(self):
        edges = [r for r in _apply(OrgChartLayoutRules()) if "from" in r]
        assert len(edges) == 4


class TestStoredSettings:
    def test_nothing_stored_means_manual_with_compact_rules(self):
        settings = load_settings(None, None)
        assert settings == OrgChartSettings()
        assert settings.layout_mode.value == "manual"
        assert settings.rules.default_direction == DefaultTeamDirection.compact

    def test_rules_that_restate_the_default_are_not_stored(self):
        rules = OrgChartLayoutRules(
            teams={
                "a": TeamRule(),
                "b": TeamRule(direction=TeamDirection.row),
                "c": TeamRule(collapsed=True),
            }
        )
        assert set(dump_rules(rules)["teams"]) == {"b", "c"}

    def test_round_trip(self):
        rules = OrgChartLayoutRules(
            default_direction=DefaultTeamDirection.column,
            teams={"b": TeamRule(direction=TeamDirection.row, collapsed=True)},
        )
        assert load_settings("rules", dump_rules(rules)).rules == rules

    def test_unknown_direction_is_refused(self):
        with pytest.raises(ValidationError):
            OrgChartLayoutRules.model_validate({"teams": {"a": {"direction": "left"}}})

    def test_unknown_mode_is_refused(self):
        with pytest.raises(ValidationError):
            OrgChartSettings.model_validate({"layout_mode": "freeform"})

    def test_oversized_node_id_is_refused(self):
        with pytest.raises(ValidationError):
            OrgChartLayoutRules.model_validate({"teams": {"x" * 65: {}}})

    def test_rule_count_is_capped(self):
        teams = {f"m{i}": {"collapsed": True} for i in range(MAX_TEAM_RULES + 1)}
        with pytest.raises(ValidationError):
            OrgChartLayoutRules.model_validate({"teams": teams})
