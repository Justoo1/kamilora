import { format } from "date-fns";
import type { SharedOrgChartVariant, SignatureFooterData } from "./OrgChartDiagram";
import { resolveUploadUrl } from "@/lib/uploads";

// DHTMLX's "img-card" node shape only ever renders a real <img>, with no
// concept of an initials fallback — so a node with no photo just shows as a
// blank circle. We generate a data-URI SVG (colored disc + initials) to use
// in that case, matching the initials-avatar look used elsewhere in the app.

const AVATAR_HEX_PALETTE = [
  "#f43f5e", "#a855f7", "#6366f1", "#0ea5e9",
  "#14b8a6", "#84cc16", "#f59e0b", "#8b5cf6",
];

function colorForName(name: string): string {
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) % AVATAR_HEX_PALETTE.length;
  return AVATAR_HEX_PALETTE[Math.abs(h)];
}

function initialsFromName(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

function initialsAvatarDataUri(name: string): string {
  const initials = initialsFromName(name);
  const bg = colorForName(name);
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">` +
    `<rect width="96" height="96" rx="48" fill="${bg}"/>` +
    `<text x="48" y="48" text-anchor="middle" dominant-baseline="central" ` +
    `font-family="Arial, sans-serif" font-size="36" font-weight="700" fill="#ffffff">${initials}</text>` +
    `</svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

// An upload path the browser can load, or an initials fallback when there is
// no photo at all. The prefixing itself lives in `resolveUploadUrl` — this had
// its own copy, and the two callers that never wrote one rendered broken
// images for as long as it stayed private.
function resolveAvatarUrl(raw: string | null | undefined, name: string): string {
  return resolveUploadUrl(raw) ?? initialsAvatarDataUri(name);
}

// Re-resolves the `img` field on already-built diagram nodes (e.g. a layout
// loaded from the saved chart) so photos/initials render the same way
// regardless of whether records came from a fresh rebuild or a save.
export function resolveNodeImages(records: unknown[]): unknown[] {
  return records.map((r) => {
    const rec = r as Record<string, unknown>;
    if (!("img" in rec)) return rec;
    const title = typeof rec.title === "string" ? rec.title : "";
    return { ...rec, img: resolveAvatarUrl(rec.img as string | null, title) };
  });
}

/** The common node shape shared by HR's OrgChartEmployee and Consultant Management's
 * ConsultantOrgChartNode — both are `{id, name, job_title, avatar, manager_id}`. */
export interface OrgChartNodeLike {
  id: string;
  name: string;
  job_title: string | null;
  avatar: string | null;
  manager_id: string | null;
}

/** Shape shared by HR's and Consultant Management's org-chart signature
 * status responses — kept as a structural type so this helper isn't coupled
 * to either module's generated response type. */
export interface OrgChartSignatureStatusLike {
  signed: boolean;
  signed_by_name: string | null;
  signed_by_title: string | null;
  signed_at: string | null;
  signature: string | null;
}

/** Builds the PDF-export-only signature footer from a signature status
 * response — null when unsigned (nothing to show on export). */
export function toSignatureFooterData(
  status: OrgChartSignatureStatusLike | undefined,
): SignatureFooterData | null {
  if (!status?.signed || !status.signature || !status.signed_at) return null;
  return {
    name: status.signed_by_name ?? "Unknown",
    title: status.signed_by_title,
    date: format(new Date(status.signed_at), "dd-MMM-yyyy"),
    image: status.signature,
  };
}

export function nodesToDhtmlx(nodes: OrgChartNodeLike[], variant: SharedOrgChartVariant): unknown[] {
  // A manager_id can reference a node that isn't in this set (e.g. an inactive
  // employee, or a consultant whose manager chain was filtered out upstream).
  // An edge pointing at a nonexistent node crashes DHTMLX's connector-routing
  // math (mirrors the same guard the backend applies to saved layouts). Drop
  // the edge instead; the node still renders, just as a root node.
  const nodeIds = new Set(nodes.map((n) => n.id));
  const edges: { id: string; from: string; to: string; type: string }[] = nodes
    .filter((n) => n.manager_id && nodeIds.has(n.manager_id))
    .map((n) => ({ id: `${n.manager_id}-${n.id}`, from: n.manager_id!, to: n.id, type: "line" }));

  // DHTMLX's org-layout auto-arrange assumes a single-rooted tree and throws
  // (blanking the ENTIRE diagram, not just the offending node) when the data
  // forms a forest of more than one disconnected root. That happens whenever
  // more than one person has no manager_id — the org's real top-of-chart
  // executive (who legitimately has no manager) plus anyone who simply
  // hasn't been assigned a manager yet. Rather than inventing a placeholder
  // node for the latter, leave them off the board entirely: keep only the
  // root with the most descendants (the real org root) and its whole
  // reporting tree; everyone else not yet connected into it — and, since a
  // forest is disjoint, anyone hanging off them too — simply doesn't render
  // until someone sets their manager.
  const hasIncomingEdge = new Set(edges.map((e) => e.to));
  const roots = nodes.filter((n) => !hasIncomingEdge.has(n.id));

  let visibleIds: Set<string>;
  if (roots.length <= 1) {
    visibleIds = nodeIds;
  } else {
    const childrenByParent = new Map<string, string[]>();
    for (const e of edges) {
      const list = childrenByParent.get(e.from) ?? [];
      list.push(e.to);
      childrenByParent.set(e.from, list);
    }
    const reachableFrom = (rootId: string): Set<string> => {
      const seen = new Set([rootId]);
      const stack = [rootId];
      while (stack.length) {
        const current = stack.pop()!;
        for (const child of childrenByParent.get(current) ?? []) {
          if (!seen.has(child)) {
            seen.add(child);
            stack.push(child);
          }
        }
      }
      return seen;
    };

    let primaryReachable = reachableFrom(roots[0].id);
    for (const r of roots.slice(1)) {
      const reachable = reachableFrom(r.id);
      if (reachable.size > primaryReachable.size) primaryReachable = reachable;
    }
    visibleIds = primaryReachable;
  }

  const dhtmlxNodes: Record<string, unknown>[] = nodes
    .filter((n) => visibleIds.has(n.id))
    .map((n) => {
      if (variant === "with_images") {
        return { id: n.id, text: n.job_title ?? "", title: n.name, img: resolveAvatarUrl(n.avatar, n.name) };
      }
      if (variant === "redacted") {
        return { id: n.id, text: n.job_title ?? "", title: "" };
      }
      return { id: n.id, text: `${n.name}\n${n.job_title ?? ""}` };
    });
  const visibleEdges = edges.filter((e) => visibleIds.has(e.from) && visibleIds.has(e.to));

  return [...dhtmlxNodes, ...visibleEdges];
}
