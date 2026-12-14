"use client";

/**
 * PAYE tax bands (`/payroll/tax-bands`): dated tables of monthly bands. A
 * pay run uses the newest set effective on or before its month, so a new
 * GRA table is added without losing the old one. `configure` adds and edits.
 */

import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ListPage, ListTable, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { PAYROLL_APP, formatMoney, formatRate, listBandSets, type BandSet } from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";

/** "0% to 490.00 · 5% to 600.00 · … · 35% above 50,416.67". */
export function bandSummary(set: Pick<BandSet, "bands">): string {
  return set.bands
    .map((b) => (b.upper === null ? `${formatRate(b.rate)} above ${formatMoney(b.lower)}` : `${formatRate(b.rate)} to ${formatMoney(b.upper)}`))
    .join(" · ");
}

function BandSetListInner() {
  const router = useRouter();
  const { formatDate } = useSettings();
  const canConfigure = useAppPermissions(PAYROLL_APP).has("configure");
  const { data, error } = useQuery({ queryKey: queryKeys.payroll.bandSets.list(), queryFn: listBandSets });
  const rows = data ?? [];

  return (
    <ListPage
      title="PAYE tax bands"
      crumbs={[{ label: "Employees", href: "/hr" }]}
      actions={
        canConfigure ? (
          <PrimaryButton onClick={() => router.push("/payroll/tax-bands/new")}>
            <Plus className="size-3.5" aria-hidden="true" />
            New band set
          </PrimaryButton>
        ) : undefined
      }
    >
      {error && (
        <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
          {formErrorFrom(error, "Couldn't load the tax bands.")}
        </div>
      )}
      <p className="border-b border-border px-6 py-3 text-sm text-muted-foreground">
        Monthly taxable income is taxed band by band. A pay run uses the newest set effective on or before its
        month.
      </p>
      <ListTable
        minWidth="min-w-[860px]"
        head={
          <>
            <Th>Effective from</Th>
            <Th>Name</Th>
            <Th>Bands</Th>
            <Th align="right">Pay runs</Th>
          </>
        }
      >
        {rows.map((s) => (
          <Tr key={s.id} onClick={() => router.push(`/payroll/tax-bands/${s.id}`)}>
            <Td className="whitespace-nowrap">
              {formatDate(s.effective_from)}
              {s.is_current && (
                <span className="ml-2">
                  <StatusPill tone="good">In use this month</StatusPill>
                </span>
              )}
            </Td>
            <Td className="max-w-[14rem] truncate font-medium" title={s.name}>
              {s.name}
            </Td>
            <Td className="max-w-[32rem] truncate text-muted-foreground" title={bandSummary(s)}>
              {bandSummary(s)}
            </Td>
            <Td align="right" className="tabular-nums">
              {s.runs}
            </Td>
          </Tr>
        ))}
        {rows.length === 0 && (
          <Tr>
            <Td colSpan={4} align="center">
              <span className="text-muted-foreground">{data === undefined ? "Loading tax bands…" : "No tax bands yet."}</span>
            </Td>
          </Tr>
        )}
      </ListTable>
    </ListPage>
  );
}

export function BandSetList() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <BandSetListInner />
    </PermissionGate>
  );
}
