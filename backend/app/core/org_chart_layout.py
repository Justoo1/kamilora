"""Rule-based org chart layout, shared by HR and Consultant Management.

Both org charts render through DHTMLX Diagram's "org" mode, which always
arranges the whole tree itself. "Edit Layout" (manual mode) does not store
where a card sits — it stores a dx/dy nudge from wherever the automatic
arrangement puts it. When someone joins, leaves or changes manager, the
automatic spots shift but the stored nudges do not, so hand-moved cards land
on top of each other or in open space, and someone has to tidy the chart.

Rules mode stores no positions at all. It keeps, per manager, how their team
is drawn, plus a default for every manager without a rule of their own. The
chart is rebuilt from live data on every load and the rules are re-applied,
so every change re-flows with nothing to tidy. The price is that cards can't
be dragged anywhere a rule can't express.

What the rules map onto, checked against the bundled dhtmlxDiagram 5.0.3:
  - `dir: "vertical"` on a manager stacks their team in a column under them.
    It is the only `dir` value that changes an org layout ("verticalLeft",
    "verticalRight" and the array form draw a plain row), so a team is either
    a row or a column;
  - `open: False` collapses the branch behind a "+" the viewer can click;
  - siblings are drawn in the order of their connector records, so the
    connectors are sorted by name to keep each team's order stable.
"""

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

# Keys a manual layout leaves on a node; none of them may survive into a
# rule-based one (a stray dx/dy would put the nudge problem straight back).
_LAYOUT_KEYS = ("x", "y", "dx", "dy", "dir", "open")

MAX_TEAM_RULES = 5000


class OrgChartLayoutMode(str, Enum):
    manual = "manual"
    rules = "rules"


class TeamDirection(str, Enum):
    row = "row"
    column = "column"


class DefaultTeamDirection(str, Enum):
    # Column for a team where nobody manages anyone, row otherwise: the
    # widest part of a chart is its bottom row of individual contributors,
    # and stacking exactly those keeps it narrow without hiding structure.
    compact = "compact"
    row = "row"
    column = "column"


class TeamRule(BaseModel):
    # None follows the chart's default.
    direction: TeamDirection | None = None
    collapsed: bool = False


NodeId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class OrgChartLayoutRules(BaseModel):
    default_direction: DefaultTeamDirection = DefaultTeamDirection.compact
    # Keyed by the manager's chart node id (an employee id on HR's chart,
    # an `e-`/`c-` prefixed id on Consultant Management's).
    teams: dict[NodeId, TeamRule] = Field(
        default_factory=dict, max_length=MAX_TEAM_RULES
    )


class OrgChartSettings(BaseModel):
    layout_mode: OrgChartLayoutMode = OrgChartLayoutMode.manual
    rules: OrgChartLayoutRules = Field(default_factory=OrgChartLayoutRules)


def load_settings(
    layout_mode: str | None, layout_rules: dict | None
) -> OrgChartSettings:
    """The settings stored on a module's org chart row (or the defaults)."""
    return OrgChartSettings(
        layout_mode=layout_mode or OrgChartLayoutMode.manual,
        rules=OrgChartLayoutRules.model_validate(layout_rules or {}),
    )


def dump_rules(rules: OrgChartLayoutRules) -> dict:
    """JSON to store, without rules that only restate the default."""
    return {
        "default_direction": rules.default_direction.value,
        "teams": {
            node_id: rule.model_dump(mode="json")
            for node_id, rule in rules.teams.items()
            if rule.direction is not None or rule.collapsed
        },
    }


def apply_layout_rules(
    records: list, rules: OrgChartLayoutRules, *, names: dict[str, str]
) -> list:
    """Freshly built chart records (nodes + connectors), laid out by `rules`.

    `names` maps node id → the person's name, the order each team is drawn
    in (whatever the card shows — the Redacted view has no names on it).
    """
    nodes = [r for r in records if "from" not in r]
    edges = [r for r in records if "from" in r]

    reports: dict[str, list[str]] = {}
    for edge in edges:
        reports.setdefault(edge["from"], []).append(edge["to"])

    def direction_for(node_id: str) -> TeamDirection:
        rule = rules.teams.get(node_id)
        if rule and rule.direction:
            return rule.direction
        if rules.default_direction == DefaultTeamDirection.compact:
            team_manages_anyone = any(reports.get(r) for r in reports[node_id])
            return TeamDirection.row if team_manages_anyone else TeamDirection.column
        return TeamDirection(rules.default_direction.value)

    laid_out = []
    for node in nodes:
        node = {k: v for k, v in node.items() if k not in _LAYOUT_KEYS}
        if node["id"] in reports:
            if direction_for(node["id"]) == TeamDirection.column:
                node["dir"] = "vertical"
            rule = rules.teams.get(node["id"])
            if rule and rule.collapsed:
                node["open"] = False
        laid_out.append(node)

    edges.sort(key=lambda e: (names.get(e["to"], "").casefold(), e["to"]))
    return laid_out + edges
