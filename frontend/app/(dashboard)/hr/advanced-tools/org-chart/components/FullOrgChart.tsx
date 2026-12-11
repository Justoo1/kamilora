"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, AlertCircle, RefreshCw } from "lucide-react";
import {
  getOrgChartData,
  getOrgChartEmployees,
  getOrgChartSignature,
  saveOrgChartData,
  type OrgChartVariant,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { Modal } from "@/components/shared/Modal";
import { OrgChartDiagram } from "@/components/shared/org-chart/OrgChartDiagram";
import {
  nodesToDhtmlx,
  resolveNodeImages,
  toSignatureFooterData,
} from "@/components/shared/org-chart/orgChartUtils";
import type { OrgChartLayoutMode } from "@/components/shared/org-chart/layoutRules";
import { jobFunctionToDhtmlx } from "./orgChartUtils";

interface Props {
  variant: OrgChartVariant;
  canEdit?: boolean;
}

export function FullOrgChart({ variant, canEdit = false }: Props) {
  const queryClient = useQueryClient();
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  // When true, skip the DB cache and always build from live employees.
  const [forceRebuild, setForceRebuild] = useState(false);
  const [showNoLayoutInfo, setShowNoLayoutInfo] = useState(false);
  const hasShownNoLayoutInfo = useRef(false);

  const {
    data,
    isLoading: loading,
    error: queryError,
  } = useQuery({
    queryKey: [...queryKeys.hr.orgChart.full(variant), forceRebuild] as const,
    queryFn: async () => {
      // Always asked first, even on "Rebuild from live data": in rules mode
      // the server's records are the live chart already laid out, and the
      // rebuild below (which knows nothing of rules) must not replace them.
      let res: Awaited<ReturnType<typeof getOrgChartData>> | null = null;
      try {
        res = await getOrgChartData(variant);
      } catch {
        // DB load failed (e.g. 401, network error) — fall through to employees
      }
      const layoutMode: OrgChartLayoutMode = res?.layout_mode ?? "manual";
      let records: unknown[] | undefined =
        layoutMode === "rules" || (!forceRebuild && res?.records?.length)
          ? (res?.records ?? [])
          : undefined;
      const isFreshBuild = !records;
      if (!records) {
        // Rebuild path (or DB returned empty): build from live employees.
        const employees = await getOrgChartEmployees();
        records =
          variant === "job_function"
            ? jobFunctionToDhtmlx(employees)
            : nodesToDhtmlx(employees, variant);
      }
      // Saved layouts store raw (possibly relative/empty) img values, so
      // re-resolve them the same way as freshly-built records — a saved node
      // with no photo at save-time still renders initials, not a blank circle.
      return {
        records: variant === "with_images" ? resolveNodeImages(records) : records,
        isFreshBuild,
        layoutMode,
      };
    },
    staleTime: 60_000,
  });

  // Shares the same query key as OrgChartSignaturePanel, so this is a cache
  // hit (no extra request) whenever that panel is already mounted above.
  const { data: signatureStatus } = useQuery({
    queryKey: queryKeys.hr.orgChart.signature(),
    queryFn: getOrgChartSignature,
  });
  const signatureFooter = toSignatureFooterData(signatureStatus);

  const records = data?.records;
  const layoutMode = data?.layoutMode ?? "manual";
  const error = queryError instanceof Error ? queryError.message : queryError ? "Failed to load org chart." : null;

  // Let the user know this view has no saved layout yet — it's being generated
  // fresh from live employee data every time, rather than a custom arrangement.
  // Only surface it once per mount, not on every background refetch.
  useEffect(() => {
    if (data?.isFreshBuild && !hasShownNoLayoutInfo.current) {
      hasShownNoLayoutInfo.current = true;
      setShowNoLayoutInfo(true);
    }
  }, [data]);

  async function handleSave(newRecords: unknown[]) {
    setSaving(true);
    setSaveMsg(null);
    try {
      await saveOrgChartData(variant, newRecords);
      setSaveMsg("Layout saved.");
      // The saved layout is now the source of truth for this variant — refetch
      // it instead of leaving the pre-save `isFreshBuild` flag (and its "No Saved
      // Layout Yet" modal) stuck until the user manually refreshes the page.
      // Also drop forceRebuild: the queryFn skips the DB read entirely while it's
      // true, so a save made right after "Rebuild from live data" would otherwise
      // never be read back.
      hasShownNoLayoutInfo.current = false;
      setForceRebuild(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.hr.orgChart.full(variant) });
    } catch (err) {
      console.error("Org chart save failed:", err);
      setSaveMsg("Save failed.");
    } finally {
      setSaving(false);
      setTimeout(() => setSaveMsg(null), 3000);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 max-w-md mx-auto text-sm text-destructive">
        <AlertCircle className="size-4 shrink-0" />
        {error}
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between px-1">
        <p className="text-xs text-muted-foreground">
          {variant === "with_images" && "Employee photos shown where available."}
          {variant === "standard" && "Names and job titles."}
          {variant === "redacted" && "Job titles only — names hidden."}
          {variant === "job_function" &&
            "Job functions, linked by each employee's Job Function Manager. Set both on an employee's Job & Position tab."}
        </p>
        {/* In rules mode the chart is rebuilt from live data on every load. */}
        {layoutMode === "manual" && (
          <button
            onClick={() => setForceRebuild(true)}
            className="flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors"
          >
            <RefreshCw className="size-3" />
            Rebuild from live data
          </button>
        )}
      </div>

      {saveMsg && (
        <p className="text-xs text-muted-foreground px-1">{saving ? "Saving…" : saveMsg}</p>
      )}

      {records && (
        <OrgChartDiagram
          records={records}
          // The Job Function view draws the plain name/title card.
          variant={variant === "job_function" ? "standard" : variant}
          height="680px"
          onSave={handleSave}
          canEdit={canEdit}
          signatureFooter={signatureFooter}
          layoutMode={layoutMode}
        />
      )}

      <Modal
        open={showNoLayoutInfo}
        onClose={() => setShowNoLayoutInfo(false)}
        title="No Saved Layout Yet"
      >
        <p className="text-sm text-muted-foreground">
          This chart has no saved layout, so it&apos;s being generated fresh from
          current employee data. If you are an Employee Admin, you will need to
          edit the layout to suit your needs.
        </p>
        <div className="mt-5 flex justify-end">
          <button
            onClick={() => setShowNoLayoutInfo(false)}
            className="rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            Got it
          </button>
        </div>
      </Modal>
    </div>
  );
}
