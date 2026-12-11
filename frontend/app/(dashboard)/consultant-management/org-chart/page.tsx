"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { ConsultantFullOrgChart } from "./components/ConsultantFullOrgChart";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  getConsultantOrgChartNodes,
  getConsultantOrgChartSettings,
  getConsultantOrgChartSignature,
  saveConsultantOrgChartSettings,
  signConsultantOrgChart,
  type ConsultantOrgChartVariant,
} from "@/lib/consultant-management";
import { queryKeys } from "@/lib/query-keys";
import { OrgChartLayoutSettingsButton } from "@/components/shared/org-chart/OrgChartLayoutSettings";
import { OrgChartSignaturePanel } from "@/components/shared/org-chart/OrgChartSignaturePanel";

const TABS: { id: ConsultantOrgChartVariant; label: string }[] = [
  { id: "with_images", label: "With Photos" },
  { id: "standard", label: "Standard" },
  { id: "redacted", label: "Redacted" },
];

export default function ConsultantOrgChartPage() {
  return (
    <PermissionGate appId="consultant_management" action="read" fallback={<AccessDenied />}>
      <ConsultantOrgChartPageContent />
    </PermissionGate>
  );
}

function ConsultantOrgChartPageContent() {
  const { canDelete, has } = useAppPermissions("consultant_management");
  const [activeTab, setActiveTab] = useState<ConsultantOrgChartVariant>("with_images");

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Consultant Management</span>
          <span>/</span>
          <span>Org Chart</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-6 flex flex-col gap-4">
        <OrgChartSignaturePanel
          chartLabel="Consultant"
          queryKey={queryKeys.consultantManagement.orgChart.signature()}
          getSignature={getConsultantOrgChartSignature}
          signChart={signConsultantOrgChart}
          canSign={has("sign_org_chart")}
        />

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1 p-1 rounded-lg bg-muted/50 border border-border w-fit">
            {TABS.map((tab) => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  "px-4 py-1.5 rounded-md text-xs font-medium transition-all",
                  activeTab === tab.id
                    ? "bg-background shadow-sm text-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>
          {/* Same people who can use Edit Layout; covers all three chart views. */}
          {canDelete && (
            <OrgChartLayoutSettingsButton
              settingsQueryKey={queryKeys.consultantManagement.orgChart.settings()}
              chartQueryKey={queryKeys.consultantManagement.orgChart.allFull()}
              nodesQueryKey={queryKeys.consultantManagement.orgChart.nodes()}
              getSettings={getConsultantOrgChartSettings}
              saveSettings={saveConsultantOrgChartSettings}
              getNodes={getConsultantOrgChartNodes}
            />
          )}
        </div>

        <ConsultantFullOrgChart variant={activeTab} canEdit={canDelete} />
      </div>
    </div>
  );
}
