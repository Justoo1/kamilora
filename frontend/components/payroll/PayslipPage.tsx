"use client";

/**
 * One payslip (`/payroll/runs/[id]/payslips/[payslipId]`): the frozen copy
 * of who the employee was, how they are paid and every figure — earnings,
 * deductions, PAYE band by band and the employer's contributions — with its
 * PDF.
 */

import { useState } from "react";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { FileText } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { GhostButton, PageHeader, StatusPill } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  PAYMENT_METHOD_LABELS,
  PAYROLL_APP,
  RUN_STATE_LABELS,
  RUN_STATE_TONE,
  formatMoney,
  formatRate,
  getPayslip,
  monthLabel,
  paidTo,
  payslipPdf,
  type PayslipLine,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";

import { openPdf } from "./files";

function Row({ label, value, muted, strong }: { label: React.ReactNode; value: number; muted?: boolean; strong?: boolean }) {
  return (
    <div
      className={
        "flex items-baseline justify-between gap-4 border-b border-border/60 py-1.5 text-sm" +
        (strong ? " font-semibold" : "") +
        (muted ? " text-muted-foreground" : "")
      }
    >
      <span>{label}</span>
      <span className="tabular-nums">{formatMoney(value)}</span>
    </div>
  );
}

function lineLabel(line: PayslipLine): string {
  return line.amount_type === "percent" && line.rate !== null ? `${line.name} (${formatRate(line.rate)} of basic)` : line.name;
}

function PayslipInner() {
  const { id, payslipId } = useParams<{ id: string; payslipId: string }>();
  const { formatDate, formatDateTime } = useSettings();
  const [busy, setBusy] = useState(false);
  const [banner, setBanner] = useState<string | null>(null);

  const { data: slip, error, isLoading } = useQuery({
    queryKey: queryKeys.payroll.runs.payslip(id, payslipId),
    queryFn: () => getPayslip(id, payslipId),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref={`/payroll/runs/${id}`} listLabel="Pay run" what="payslip" />;
  }
  if (error && !slip) {
    return (
      <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the payslip.")}
      </div>
    );
  }
  if (isLoading || !slip) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const allowances = slip.lines.filter((l) => l.kind === "allowance");
  const beforeTax = slip.lines.filter((l) => l.kind === "deduction" && l.before_tax);
  const afterTax = slip.lines.filter((l) => l.kind === "deduction" && !l.before_tax);
  const rates = slip.rates ?? {};

  const openSlip = async () => {
    setBusy(true);
    setBanner(null);
    try {
      await openPdf(() => payslipPdf(id, payslipId));
    } catch (err) {
      setBanner(formErrorFrom(err, "Couldn't create the PDF."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Employees", href: "/hr" },
          { label: "Pay runs", href: "/payroll/runs" },
          { label: slip.run.name, href: `/payroll/runs/${id}` },
        ]}
        title={slip.employee.name}
        status={<StatusPill tone={RUN_STATE_TONE[slip.run_state]}>{RUN_STATE_LABELS[slip.run_state]}</StatusPill>}
        actions={
          <GhostButton onClick={() => void openSlip()} disabled={busy}>
            <FileText className="size-3.5" aria-hidden="true" />
            {busy ? "Preparing…" : "Payslip PDF"}
          </GhostButton>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        {banner && (
          <div role="alert" className="mb-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        {slip.run_state === "draft" && (
          <p className="mb-4 text-sm text-amber-700 dark:text-amber-400">
            Draft figures: they change when the run is computed again, until it is posted.
          </p>
        )}
        <dl className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
          {[
            ["Month", monthLabel(slip.period)],
            ["Pay date", formatDate(slip.pay_date)],
            ["Employee number", slip.employee_number ?? "—"],
            ["Department", slip.department ?? "—"],
            ["Job title", slip.job_title ?? "—"],
            ["TIN / Ghana Card", slip.tax_id ?? "—"],
            ["SSNIT number", `${slip.ssnit_number ?? "—"}${slip.ssnit_exempt ? " (SSNIT exempt)" : ""}`],
            ["Paid by", PAYMENT_METHOD_LABELS[slip.payment_method]],
            ["Paid to", paidTo(slip)],
            ["Emailed", slip.emailed_at ? formatDateTime(slip.emailed_at) : "Not yet"],
          ].map(([label, value]) => (
            <div key={label} className="flex flex-col">
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="truncate text-foreground" title={value}>
                {value}
              </dd>
            </div>
          ))}
        </dl>

        <div className="mt-6 grid gap-8 lg:grid-cols-2">
          <section>
            <h2 className="mb-2 text-sm font-semibold">Earnings</h2>
            <Row label="Basic salary" value={slip.basic_salary} />
            {allowances.map((a, i) => (
              <Row
                key={`a${i}`}
                label={
                  <>
                    {lineLabel(a)}
                    {!a.taxable && <span className="text-muted-foreground"> (not taxable)</span>}
                  </>
                }
                value={a.amount}
              />
            ))}
            <Row label="Gross pay" value={slip.gross_pay} strong />
          </section>
          <section>
            <h2 className="mb-2 text-sm font-semibold">Deductions</h2>
            <Row
              label={`SSNIT, employee ${formatRate(rates.employee_rate)}${slip.ssnit_exempt ? " (exempt)" : ""}`}
              value={slip.employee_ssnit}
            />
            {beforeTax.map((d, i) => (
              <Row
                key={`b${i}`}
                label={
                  <>
                    {lineLabel(d)} <span className="text-muted-foreground">(before tax)</span>
                  </>
                }
                value={d.amount}
              />
            ))}
            <Row label={`PAYE${slip.paye_exempt ? " (exempt)" : ""}`} value={slip.paye} />
            {afterTax.map((d, i) => (
              <Row key={`c${i}`} label={lineLabel(d)} value={d.amount} />
            ))}
            <Row label="Total deductions" value={slip.total_deductions} strong />
          </section>
        </div>

        <div className="mt-6 flex items-baseline justify-between rounded-lg bg-muted/50 px-4 py-3 text-base font-semibold">
          <span>Net pay</span>
          <span className="tabular-nums">{formatMoney(slip.net_pay, slip.currency)}</span>
        </div>

        <div className="mt-6 grid gap-8 lg:grid-cols-2">
          <section>
            <h2 className="mb-2 text-sm font-semibold">Tax</h2>
            <Row label="Taxable income" value={slip.taxable_income} />
            {slip.paye_bands.map((b, i) => (
              <Row key={i} label={`${formatMoney(b.amount)} at ${formatRate(b.rate)}`} value={b.tax} muted />
            ))}
            <Row label="PAYE" value={slip.paye} strong />
            <p className="mt-2 text-xs text-muted-foreground">
              Taxable income is basic salary plus taxable allowances, less employee SSNIT and deductions taken
              before tax.
            </p>
          </section>
          <section>
            <h2 className="mb-2 text-sm font-semibold">Employer contributions</h2>
            <Row label="Insurable earnings" value={slip.ssnit_base} muted />
            <Row label={`SSNIT, employer ${formatRate(rates.employer_rate)}`} value={slip.employer_ssnit} />
            <Row label={`Tier 1 (${formatRate(rates.tier1_rate)})`} value={slip.tier1} muted />
            <Row label={`Tier 2 (${formatRate(rates.tier2_rate)})`} value={slip.tier2} muted />
          </section>
        </div>
      </div>
    </div>
  );
}

export function PayslipPage() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <PayslipInner />
    </PermissionGate>
  );
}
