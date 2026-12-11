import type { OrgChartEmployee, OrgTreeResponse } from "@/lib/hr";

// The generic node-shape helpers (nodesToDhtmlx, resolveNodeImages) moved to
// components/shared/org-chart/orgChartUtils.ts so Consultant Management's org
// chart can reuse them. orgTreeToDhtmlx stays here — it's specific to HR's
// "Focused View" tab (OrgTreeResponse), which no other app has.

export function orgTreeToDhtmlx(tree: OrgTreeResponse): unknown[] {
  const allNodes = [...tree.manager_chain, tree.employee, ...tree.direct_reports];

  const nodes = allNodes.map((n) => ({
    id: n.id,
    text: `${n.name}\n${n.job_title ?? ""}`,
  }));

  const edges: unknown[] = [];

  // Manager chain connections (oldest ancestor first in manager_chain[0])
  const chain = [...tree.manager_chain].reverse(); // top→bottom order
  for (let i = 0; i < chain.length - 1; i++) {
    edges.push({ id: `${chain[i].id}-${chain[i + 1].id}`, from: chain[i].id, to: chain[i + 1].id, type: "line" });
  }
  // Last manager → selected employee
  if (chain.length > 0) {
    edges.push({ id: `${chain[chain.length - 1].id}-${tree.employee.id}`, from: chain[chain.length - 1].id, to: tree.employee.id, type: "line" });
  }
  // Selected employee → direct reports
  for (const report of tree.direct_reports) {
    edges.push({ id: `${tree.employee.id}-${report.id}`, from: tree.employee.id, to: report.id, type: "line" });
  }

  return [...nodes, ...edges];
}

/**
 * The Job Function view (ported from the Odoo organizational chart
 * addon): everyone with a job function, each under their Job Function
 * Manager — or under the top of the organisation (the head of the regular
 * org chart) when that is unset or has no job function, as Odoo hung them
 * under its CEO. The top always appears, so the result is one tree.
 * Mirrors services._job_function_lines, which reconciles saved layouts.
 */
export function jobFunctionToDhtmlx(employees: OrgChartEmployee[]): unknown[] {
  const byId = new Map(employees.map((e) => [e.id, e]));
  const reports = new Map<string, string[]>();
  for (const e of employees) {
    if (e.manager_id && byId.has(e.manager_id)) {
      reports.set(e.manager_id, [...(reports.get(e.manager_id) ?? []), e.id]);
    }
  }
  const headcount = (rootId: string): number => {
    const seen = new Set([rootId]);
    const stack = [rootId];
    while (stack.length) {
      for (const child of reports.get(stack.pop()!) ?? []) {
        if (!seen.has(child)) {
          seen.add(child);
          stack.push(child);
        }
      }
    }
    return seen.size;
  };
  const tops = employees.filter((e) => !(e.manager_id && byId.has(e.manager_id)));
  const top = tops.reduce<OrgChartEmployee | null>(
    (best, e) => (best === null || headcount(e.id) > headcount(best.id) ? e : best),
    null,
  );

  const members = employees.filter((e) => e.job_function || e.id === top?.id);
  const memberIds = new Set(members.map((e) => e.id));
  const nodes = members.map((e) => ({
    id: e.id,
    // Function first, then name — as the Odoo Job Function chart read.
    text: `${e.job_function ?? e.job_title ?? ""}\n${e.name}`,
  }));
  const edges = members
    .filter((e) => e.id !== top?.id)
    .map((e) => {
      const manager = e.job_function_manager_id;
      const hasFunction =
        !!manager && memberIds.has(manager) && !!byId.get(manager)?.job_function;
      const from = hasFunction ? manager! : top?.id;
      return from ? { id: `${from}-${e.id}`, from, to: e.id, type: "line" } : null;
    })
    .filter((edge) => edge !== null);
  return [...nodes, ...edges];
}
