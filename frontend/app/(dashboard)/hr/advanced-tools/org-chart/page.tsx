"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { FullOrgChart } from "./components/FullOrgChart";
import { FocusedOrgChart } from "./components/FocusedOrgChart";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  getOrgChartEmployees,
  getOrgChartSettings,
  getOrgChartSignature,
  saveOrgChartSettings,
  signOrgChart,
  type OrgChartVariant,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { OrgChartLayoutSettingsButton } from "@/components/shared/org-chart/OrgChartLayoutSettings";
import { OrgChartSignaturePanel } from "@/components/shared/org-chart/OrgChartSignaturePanel";

type Tab = OrgChartVariant | "focused";

const TABS: { id: Tab; label: string }[] = [
  { id: "with_images", label: "With Photos" },
  { id: "standard", label: "Standard" },
  { id: "redacted", label: "Redacted" },
  { id: "job_function", label: "Job Function" },
  { id: "focused", label: "Focused View" },
];

export default function OrgChartPage() {
  return (
    <PermissionGate appId="hr_employees" action="read" fallback={<AccessDenied />}>
      <OrgChartPageContent />
    </PermissionGate>
  );
}

function OrgChartPageContent() {
  const { canDelete, has } = useAppPermissions("hr_employees");
  const [activeTab, setActiveTab] = useState<Tab>("with_images");

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Advanced Tools</span>
          <span>/</span>
          <span>Org Chart</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-6 flex flex-col gap-4">
        <OrgChartSignaturePanel
          chartLabel="HR"
          queryKey={queryKeys.hr.orgChart.signature()}
          getSignature={getOrgChartSignature}
          signChart={signOrgChart}
          canSign={has("sign_org_chart")}
        />

        {/* Tab bar */}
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
          {/* Same people who can use Edit Layout; covers all four chart views. */}
          {canDelete && (
            <OrgChartLayoutSettingsButton
              settingsQueryKey={queryKeys.hr.orgChart.settings()}
              chartQueryKey={queryKeys.hr.orgChart.allFull()}
              nodesQueryKey={queryKeys.hr.orgChart.chartPeople()}
              getSettings={getOrgChartSettings}
              saveSettings={saveOrgChartSettings}
              getNodes={getOrgChartEmployees}
            />
          )}
        </div>

        {/* Tab content */}
        {activeTab === "with_images" && <FullOrgChart variant="with_images" canEdit={canDelete} />}
        {activeTab === "standard" && <FullOrgChart variant="standard" canEdit={canDelete} />}
        {activeTab === "redacted" && <FullOrgChart variant="redacted" canEdit={canDelete} />}
        {activeTab === "job_function" && <FullOrgChart variant="job_function" canEdit={canDelete} />}
        {activeTab === "focused" && <FocusedOrgChart />}
      </div>
    </div>
  );
}
