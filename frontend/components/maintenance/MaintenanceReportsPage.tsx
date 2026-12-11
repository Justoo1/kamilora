"use client";

/** Equipment List report (spec §3.6) — on demand, not a stored snapshot. */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Field, FormSection, PageHeader, PrimaryButton, ErpSelect } from "@/components/erp";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { queryKeys } from "@/lib/query-keys";
import { fetchCategories, fetchEquipmentListReportBlob } from "@/lib/maintenance";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Could not generate the report.";
}

function MaintenanceReportsInner() {
  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.maintenance.categories(),
    queryFn: fetchCategories,
  });

  const [categoryId, setCategoryId] = useState("");
  const [status, setStatus] = useState<"in_service" | "out_of_service">("in_service");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);

  async function download(format: "pdf" | "xlsx" | "csv") {
    setError(null);
    setPending(format);
    const win = format === "pdf" ? window.open("", "_blank") : null;
    try {
      const blob = await fetchEquipmentListReportBlob({
        format,
        category_id: categoryId || undefined,
        status,
      });
      const url = URL.createObjectURL(blob);
      if (win) {
        win.location.href = url;
      } else {
        const a = document.createElement("a");
        a.href = url;
        a.download = `equipment-list.${format}`;
        a.click();
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setError(messageFor(err));
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <PageHeader title="Reports" crumbs={[{ label: "Maintenance", href: "/maintenance" }]} />

      <div className="flex-1 overflow-auto py-6">
        <div className="px-6 lg:pl-[12%] xl:pl-[16%]">
          <h2 className="text-sm font-semibold text-foreground mb-1">Equipment List</h2>
          <p className="text-xs text-muted-foreground mb-4">
            Equipment Name, Asset Number, Serial Number, Date of Calibration, Location and
            Owner — landscape, sorted by asset number.
          </p>
        </div>

        <FormSection columns={2}>
          <Field label="Category">
            <SearchableSelect
              value={categoryId}
              onChange={setCategoryId}
              options={[
                { value: "", label: "All categories" },
                ...categories.map((c) => ({ value: c.id, label: c.name })),
              ]}
              placeholder="All categories"
            />
          </Field>
          <Field label="Status">
            <ErpSelect
              value={status}
              onChange={(e) => setStatus(e.target.value as "in_service" | "out_of_service")}
            >
              <option value="in_service">In Service</option>
              <option value="out_of_service">Out of Service</option>
            </ErpSelect>
          </Field>
        </FormSection>

        <div className="px-6 lg:pl-[12%] xl:pl-[16%]">
          {error && <p className="mb-3 text-sm text-destructive">{error}</p>}

          <div className="flex gap-2">
            <PrimaryButton onClick={() => void download("pdf")} disabled={pending !== null}>
              {pending === "pdf" ? "Generating…" : "Download PDF"}
            </PrimaryButton>
            <PrimaryButton onClick={() => void download("xlsx")} disabled={pending !== null}>
              {pending === "xlsx" ? "Generating…" : "Download XLSX"}
            </PrimaryButton>
            <PrimaryButton onClick={() => void download("csv")} disabled={pending !== null}>
              {pending === "csv" ? "Generating…" : "Download CSV"}
            </PrimaryButton>
          </div>
        </div>
      </div>
    </div>
  );
}

export function MaintenanceReportsPage() {
  return (
    <PermissionGate appId="maintenance" action="read" fallback={<AccessDenied />}>
      <MaintenanceReportsInner />
    </PermissionGate>
  );
}
