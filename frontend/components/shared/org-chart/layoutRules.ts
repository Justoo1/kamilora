/**
 * Org chart layout settings — mirrors backend core/org_chart_layout.py, shared
 * by HR's and Consultant Management's org charts.
 *
 * "manual": the chart draws the layout someone arranged in Edit Layout. The
 * library stores each drag as a nudge from its automatic spot, so when someone
 * joins, leaves or changes manager the nudges go stale and cards overlap.
 * "rules": nothing is dragged or stored per card; each manager's team is drawn
 * in a row or a column (and optionally collapsed), and the chart re-arranges
 * itself on every change.
 */

export type OrgChartLayoutMode = "manual" | "rules";
export type TeamDirection = "row" | "column";
export type DefaultTeamDirection = "compact" | "row" | "column";

export interface TeamRule {
  /** null follows the chart's default. */
  direction: TeamDirection | null;
  collapsed: boolean;
}

export interface OrgChartLayoutRules {
  default_direction: DefaultTeamDirection;
  /** Keyed by the manager's chart node id. */
  teams: Record<string, TeamRule>;
}

export interface OrgChartSettings {
  layout_mode: OrgChartLayoutMode;
  rules: OrgChartLayoutRules;
}

export const LAYOUT_MODE_LABELS: Record<OrgChartLayoutMode, string> = {
  manual: "Manual — arrange by dragging",
  rules: "Automatic — arrange by rules",
};

export const TEAM_DIRECTION_LABELS: Record<TeamDirection, string> = {
  row: "Row",
  column: "Column",
};

export const DEFAULT_TEAM_DIRECTION_LABELS: Record<DefaultTeamDirection, string> = {
  compact: "Compact",
  row: "Row",
  column: "Column",
};

export const DEFAULT_TEAM_DIRECTION_HINTS: Record<DefaultTeamDirection, string> = {
  compact:
    "A team where nobody manages anyone is stacked in a column; a team with managers in it is spread in a row. Keeps the chart narrow.",
  row: "Every team is spread side by side under its manager.",
  column: "Every team is stacked in a column under its manager.",
};
