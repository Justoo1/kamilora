"use client";

/** The chemical register, printed — on demand, not a stored snapshot. */

import { useState } from "react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Field, FormSection, PageHeader, PrimaryButton, ErpSelect } from "@/components/erp";
import { fetchChemicalListReportBlob } from "@/lib/chem-inventory";

function messageFor(err: unknown): string {
  if (err instanceof Error) return err.message;
  return "Could not generate the report.";
}

function ChemicalListReportInner() {
  const [status, setStatus] = useState<"" | "true" | "false">("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function download() {
    setError(null);
    setPending(true);
    // Opened synchronously, before the `await`, so popup blockers don't eat
    // it — the same reasoning as every other "print a PDF" action in this app
    // (e.g. the chemical list's own "Print barcode(s)").
    const win = window.open("", "_blank");
    try {
      const blob = await fetchChemicalListReportBlob({
        active: status === "" ? undefined : status === "true",
      });
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setError(messageFor(err));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <PageHeader
        title="Report"
        crumbs={[{ label: "Chemical Inventory", href: "/chem-inventory/chemicals" }]}
      />

      <div className="flex-1 overflow-auto py-6">
        <div className="px-6 lg:pl-[12%] xl:pl-[16%]">
          <h2 className="text-sm font-semibold text-foreground mb-1">Chemical List</h2>
          <p className="text-xs text-muted-foreground mb-4">
            Every chemical in the register — number, name, barcode, department, dates
            received and expiration, storage location, fate and status.
          </p>
        </div>

        <FormSection columns={2}>
          <Field label="Status">
            <ErpSelect
              value={status}
              onChange={(e) => setStatus(e.target.value as "" | "true" | "false")}
            >
              <option value="">All</option>
              <option value="true">Active only</option>
              <option value="false">Archived only</option>
            </ErpSelect>
          </Field>
        </FormSection>

        <div className="px-6 lg:pl-[12%] xl:pl-[16%]">
          {error && <p className="mb-3 text-sm text-destructive">{error}</p>}

          <PrimaryButton onClick={() => void download()} disabled={pending}>
            {pending ? "Generating…" : "Download PDF"}
          </PrimaryButton>
        </div>
      </div>
    </div>
  );
}

export function ChemicalListReportPage() {
  return (
    <PermissionGate appId="chem_inventory" action="read" fallback={<AccessDenied />}>
      <ChemicalListReportInner />
    </PermissionGate>
  );
}
