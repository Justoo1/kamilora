"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, AlertCircle, RefreshCw } from "lucide-react";
import {
  getConsultantOrgChartData,
  getConsultantOrgChartNodes,
  getConsultantOrgChartSignature,
  saveConsultantOrgChartData,
  type ConsultantOrgChartVariant,
} from "@/lib/consultant-management";
import { queryKeys } from "@/lib/query-keys";
import { Modal } from "@/components/shared/Modal";
import { OrgChartDiagram } from "@/components/shared/org-chart/OrgChartDiagram";
import {
  nodesToDhtmlx,
  resolveNodeImages,
  toSignatureFooterData,
} from "@/components/shared/org-chart/orgChartUtils";
import type { OrgChartLayoutMode } from "@/components/shared/org-chart/layoutRules";

interface Props {
  variant: ConsultantOrgChartVariant;
  canEdit?: boolean;
}

export function ConsultantFullOrgChart({ variant, canEdit = false }: Props) {
  const queryClient = useQueryClient();
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const [forceRebuild, setForceRebuild] = useState(false);
  const [showNoLayoutInfo, setShowNoLayoutInfo] = useState(false);
  const hasShownNoLayoutInfo = useRef(false);

  const {
    data,
    isLoading: loading,
    error: queryError,
  } = useQuery({
    queryKey: [...queryKeys.consultantManagement.orgChart.full(variant), forceRebuild] as const,
    queryFn: async () => {
      // Always asked first, even on "Rebuild from live data" — in rules mode
      // the server's records are the live chart already laid out (as HR's
      // FullOrgChart).
      let res: Awaited<ReturnType<typeof getConsultantOrgChartData>> | null = null;
      try {
        res = await getConsultantOrgChartData(variant);
      } catch {
        // fall through to the live nodes
      }
      const layoutMode: OrgChartLayoutMode = res?.layout_mode ?? "manual";
      let records: unknown[] | undefined =
        layoutMode === "rules" || (!forceRebuild && res?.records?.length)
          ? (res?.records ?? [])
          : undefined;
      const isFreshBuild = !records;
      if (!records) {
        const nodes = await getConsultantOrgChartNodes();
        records = nodesToDhtmlx(nodes, variant);
      }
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
    queryKey: queryKeys.consultantManagement.orgChart.signature(),
    queryFn: getConsultantOrgChartSignature,
  });
  const signatureFooter = toSignatureFooterData(signatureStatus);

  const records = data?.records;
  const layoutMode = data?.layoutMode ?? "manual";
  const error = queryError instanceof Error ? queryError.message : queryError ? "Failed to load org chart." : null;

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
      await saveConsultantOrgChartData(variant, newRecords);
      setSaveMsg("Layout saved.");
      hasShownNoLayoutInfo.current = false;
      setForceRebuild(false);
      queryClient.invalidateQueries({ queryKey: queryKeys.consultantManagement.orgChart.full(variant) });
    } catch (err) {
      console.error("Consultant org chart save failed:", err);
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
          {variant === "with_images" && "Photos shown where available (consultants show initials — no photo upload of their own)."}
          {variant === "standard" && "Names and job titles."}
          {variant === "redacted" && "Job titles only — names hidden."}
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
          variant={variant}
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
          current consultant/manager data. If you are a Consultant Admin, you
          will need to edit the layout to suit your needs.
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
