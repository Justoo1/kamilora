"use client";

/**
 * One pay run (`/payroll/runs/[id]`): its payslips with totals, and the
 * actions its state and the user's rights allow.
 *
 * - Compute (draft, `compute`) works out every payslip from today's pay
 *   profiles, rates and tax bands; computing again updates them.
 * - Post (draft, `post`) makes one balanced journal entry. Disabled, with
 *   the reasons listed, while `post_problems` has any.
 * - Mark paid (posted, `pay`) records the payment from a bank or cash
 *   journal.
 * - Reopen (posted or paid, `reopen`) needs a reason; both entries are undone.
 * - Cancel (draft, `delete`) needs a reason; Delete removes a draft or
 *   cancelled run.
 * - Email payslips (posted or paid, `post`) sends the ones not sent yet.
 *
 * Every mutation refreshes the run and its audit trail.
 */

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, FileText, Mail, Pencil } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  ErpInput,
  ErpTextarea,
  Field,
  GhostButton,
  ListTable,
  PageHeader,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import {
  PAYMENT_METHOD_LABELS,
  PAYROLL_APP,
  PAY_LIMITS,
  RUN_RES_MODEL,
  RUN_STATE_LABELS,
  RUN_STATE_TONE,
  cancelRun,
  computeRun,
  deleteRun,
  emailPayslips,
  formatMoney,
  formatRate,
  getOptions,
  getRun,
  markRunPaid,
  postRun,
  refreshChatter,
  reopenRun,
  reportFilename,
  runActions,
  runPayslipsPdf,
  runReport,
  updateRun,
  type Run,
  type RunReport,
} from "@/lib/payroll";
import { queryKeys } from "@/lib/query-keys";
import { todayIsoInZone } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { openPdf, saveBlob } from "./files";

function RunInner() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const perms = useAppPermissions(PAYROLL_APP);
  const [banner, setBanner] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [postOpen, setPostOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [paidOpen, setPaidOpen] = useState(false);
  const [reasonFor, setReasonFor] = useState<"reopen" | "cancel" | null>(null);
  const [editOpen, setEditOpen] = useState(false);

  const { data: run, error, isLoading } = useQuery({
    queryKey: queryKeys.payroll.runs.detail(id),
    queryFn: () => getRun(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const refresh = (next?: Run) => {
    if (next) queryClient.setQueryData(queryKeys.payroll.runs.detail(id), next);
    queryClient.invalidateQueries({
      queryKey: queryKeys.payroll.runs.all(),
      predicate: (q) => !(next && q.queryKey[2] === "detail" && q.queryKey[3] === id),
    });
    refreshChatter(RUN_RES_MODEL, id);
  };

  const compute = useMutation({
    mutationFn: () => computeRun(id),
    onSuccess: (next) => {
      setBanner(null);
      refresh(next);
      toast(`Payslips computed for ${next.totals.employees} employee${next.totals.employees === 1 ? "" : "s"}`);
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't compute the payslips.")),
  });

  const post = useMutation({
    mutationFn: () => postRun(id),
    onSuccess: (next) => {
      setPostOpen(false);
      setBanner(null);
      refresh(next);
      toast(next.emails_enabled ? "Posted. Payslips are being emailed to employees." : "Posted");
    },
  });

  const email = useMutation({
    mutationFn: () => emailPayslips(id),
    onSuccess: (res) => {
      setBanner(null);
      refresh();
      toast(
        res.queued === 0 && res.no_address === 0
          ? "Every payslip has already been emailed"
          : `${res.queued} payslip${res.queued === 1 ? "" : "s"} queued for emailing` +
              (res.no_address > 0
                ? `; ${res.no_address} employee${res.no_address === 1 ? " has" : "s have"} no email address`
                : ""),
      );
    },
    onError: (err) => setBanner(formErrorFrom(err, "Couldn't email the payslips.")),
  });

  const remove = useMutation({
    mutationFn: () => deleteRun(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.payroll.runs.all() });
      toast("Pay run deleted");
      router.push("/payroll/runs");
    },
  });

  const document = async (key: string, task: () => Promise<void>) => {
    setBusy(key);
    setBanner(null);
    try {
      await task();
    } catch (err) {
      setBanner(formErrorFrom(err, "Couldn't create the file."));
    } finally {
      setBusy(null);
    }
  };
  const pdf = (key: string, fetchPdf: () => Promise<Blob>) => void document(key, () => openPdf(fetchPdf));
  const xlsx = (report: RunReport) =>
    void document(`${report}-xlsx`, async () => {
      if (!run) return;
      saveBlob(await runReport(id, report, "xlsx"), reportFilename(report, run.period, "xlsx"));
    });

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/payroll/runs" listLabel="Pay runs" what="pay run" />;
  }
  if (error && !run) {
    return (
      <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the pay run.")}
      </div>
    );
  }
  if (isLoading || !run) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }

  const can = runActions(run.state);
  const hasSlips = run.payslips.length > 0;
  const problems = run.post_problems;
  const t = run.totals;
  const rates = run.rates;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Employees", href: "/hr" },
          { label: "Pay runs", href: "/payroll/runs" },
        ]}
        title={run.title}
        status={<StatusPill tone={RUN_STATE_TONE[run.state]}>{RUN_STATE_LABELS[run.state]}</StatusPill>}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  disabled={busy !== null || !hasSlips}
                  title={!hasSlips ? "Compute the payslips first" : undefined}
                  className="flex h-8 items-center gap-1.5 rounded-md bg-muted px-3 text-sm font-medium text-foreground hover:bg-muted/70 disabled:opacity-50"
                >
                  <FileText className="size-3.5" aria-hidden="true" />
                  {busy ? "Preparing…" : "Documents"}
                  <ChevronDown className="size-3.5" aria-hidden="true" />
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={() => pdf("payslips", () => runPayslipsPdf(id))}>
                  All payslips (PDF)
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => pdf("paye-pdf", () => runReport(id, "paye", "pdf"))}>
                  PAYE schedule (PDF)
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => xlsx("paye")}>PAYE schedule (Excel)</DropdownMenuItem>
                <DropdownMenuItem onSelect={() => pdf("ssnit-pdf", () => runReport(id, "ssnit", "pdf"))}>
                  SSNIT contributions (PDF)
                </DropdownMenuItem>
                <DropdownMenuItem onSelect={() => xlsx("ssnit")}>SSNIT contributions (Excel)</DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={() => xlsx("bank")}>Bank payment list (Excel)</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            {can.email && perms.has("post") && run.emails_enabled && (
              <GhostButton onClick={() => email.mutate()} disabled={email.isPending}>
                <Mail className="size-3.5" aria-hidden="true" />
                {email.isPending ? "Sending…" : "Email payslips"}
              </GhostButton>
            )}
            {can.cancel && perms.canDelete && (
              <GhostButton onClick={() => setReasonFor("cancel")}>Cancel run</GhostButton>
            )}
            {can.remove && perms.canDelete && (
              <GhostButton onClick={() => setDeleteOpen(true)}>Delete</GhostButton>
            )}
            {can.reopen && perms.has("reopen") && (
              <GhostButton onClick={() => setReasonFor("reopen")}>Reopen</GhostButton>
            )}
            {can.markPaid && perms.has("pay") && (
              <PrimaryButton onClick={() => setPaidOpen(true)}>Mark paid</PrimaryButton>
            )}
            {can.compute && perms.has("compute") && (
              <GhostButton onClick={() => compute.mutate()} disabled={compute.isPending}>
                {compute.isPending ? "Computing…" : hasSlips ? "Compute again" : "Compute payslips"}
              </GhostButton>
            )}
            {can.post && perms.has("post") && (
              <PrimaryButton
                onClick={() => {
                  post.reset();
                  setPostOpen(true);
                }}
                disabled={problems.length > 0}
                title={problems.length > 0 ? `Can't post yet: ${problems.join(" ")}` : undefined}
              >
                Post
              </PrimaryButton>
            )}
          </div>
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-border px-6 py-3 text-sm text-muted-foreground">
          <span>Pay date {formatDate(run.pay_date)}</span>
          {run.computed_at && (
            <span title={formatDateTime(run.computed_at)}>
              Computed {formatDate(run.computed_at)}
              {run.computed_by ? ` by ${run.computed_by.name}` : ""}
            </span>
          )}
          {run.tax_band_set && <span>PAYE bands: {run.tax_band_set.name}</span>}
          {rates && (
            <span>
              SSNIT {rates.ssnit_enabled === false ? "off" : `${formatRate(rates.employee_rate)} + ${formatRate(rates.employer_rate)}`}
              {rates.cap ? `, capped at ${formatMoney(Number(rates.cap))}` : ""}
              {rates.paye_enabled === false ? " · PAYE off" : ""}
            </span>
          )}
          {run.move && (
            <a className="text-primary hover:underline" href={`/accounting/journal-entries?entry=${run.move.id}`}>
              Journal entry {run.move.name}
            </a>
          )}
          {run.paid_on && (
            <span>
              Paid {formatDate(run.paid_on)}
              {run.payment_journal ? ` from ${run.payment_journal.name}` : ""}
              {run.payment_move && (
                <>
                  {" "}
                  (
                  <a
                    className="text-primary hover:underline"
                    href={`/accounting/journal-entries?entry=${run.payment_move.id}`}
                  >
                    {run.payment_move.name}
                  </a>
                  )
                </>
              )}
            </span>
          )}
          {can.edit && perms.canUpdate && (
            <button
              type="button"
              onClick={() => setEditOpen(true)}
              className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              <Pencil className="size-3" aria-hidden="true" />
              Edit pay date and notes
            </button>
          )}
        </div>
        {run.notes && <p className="whitespace-pre-line px-6 pt-3 text-sm text-muted-foreground">{run.notes}</p>}

        {banner && (
          <div role="alert" className="mx-6 mt-4 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        {run.state === "draft" && problems.length > 0 && hasSlips && (
          <div
            role="status"
            data-testid="post-problems"
            className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            <p className="font-medium">Before this run can be posted:</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
        )}
        {(run.state === "posted" || run.state === "paid") && (
          <p className="mx-6 mt-4 text-sm text-muted-foreground">
            The payslips are frozen as posted.
            {perms.has("reopen") ? " Reopen the run to change them." : ""}
          </p>
        )}
        {run.state === "draft" && !run.emails_enabled && perms.has("post") && (
          <p className="mx-6 mt-4 text-xs text-muted-foreground">
            Payslips are not emailed to employees: the &quot;Payslips to employees&quot; email is switched off in
            Settings → Technical → Email Configuration.
          </p>
        )}

        <div className="overflow-x-auto px-6 py-4">
          <ListTable
            minWidth="min-w-[1100px]"
            head={
              <>
                <Th>Employee</Th>
                <Th>Paid by</Th>
                <Th align="right">Basic</Th>
                <Th align="right">Allowances</Th>
                <Th align="right">Gross</Th>
                <Th align="right">SSNIT</Th>
                <Th align="right">PAYE</Th>
                <Th align="right">Other deductions</Th>
                <Th align="right">Net pay</Th>
                <Th align="right">Employer SSNIT</Th>
              </>
            }
          >
            {run.payslips.map((s) => (
              <Tr key={s.id} onClick={() => router.push(`/payroll/runs/${id}/payslips/${s.id}`)}>
                <Td className="max-w-[16rem]">
                  <span className="block truncate font-medium" title={s.employee.name}>
                    {s.employee.name}
                  </span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {[s.employee_number, s.department].filter(Boolean).join(" · ") || "—"}
                  </span>
                  {s.emailed_at ? (
                    <span className="block text-xs text-muted-foreground" title={formatDateTime(s.emailed_at)}>
                      Emailed {formatDate(s.emailed_at)}
                    </span>
                  ) : (
                    !s.has_email && <span className="block text-xs text-muted-foreground">No email address</span>
                  )}
                </Td>
                <Td className="whitespace-nowrap">{PAYMENT_METHOD_LABELS[s.payment_method]}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.basic_salary)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.total_allowances)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.gross_pay)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.employee_ssnit)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.paye)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.other_deductions)}</Td>
                <Td align="right" className="tabular-nums font-medium">{formatMoney(s.net_pay)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(s.employer_ssnit)}</Td>
              </Tr>
            ))}
            {hasSlips && (
              <Tr className="bg-muted/40 font-semibold" data-testid="run-totals">
                <Td>
                  Total ({t.employees} employee{t.employees === 1 ? "" : "s"})
                </Td>
                <Td />
                <Td align="right" className="tabular-nums">{formatMoney(t.basic)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(t.allowances)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(t.gross)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(t.employee_ssnit)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(t.paye)}</Td>
                <Td align="right" className="tabular-nums">
                  {formatMoney(t.before_tax_deductions + t.after_tax_deductions)}
                </Td>
                <Td align="right" className="tabular-nums">{formatMoney(t.net)}</Td>
                <Td align="right" className="tabular-nums">{formatMoney(t.employer_ssnit)}</Td>
              </Tr>
            )}
            {!hasSlips && (
              <Tr>
                <Td colSpan={10} align="center">
                  <span className="text-muted-foreground">
                    {run.state === "draft"
                      ? perms.has("compute")
                        ? "No payslips yet. Compute the payslips to work out everyone's pay."
                        : "No payslips yet."
                      : "This run has no payslips."}
                  </span>
                </Td>
              </Tr>
            )}
          </ListTable>
          {hasSlips && (
            <p className="mt-3 text-xs text-muted-foreground">
              Amounts in {run.currency} · SSNIT Tier 1 {formatMoney(t.tier1)} · Tier 2 {formatMoney(t.tier2)} · Taxable income{" "}
              {formatMoney(t.taxable_income)}
            </p>
          )}
        </div>

        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={RUN_RES_MODEL} resId={run.id} />
        </div>
      </div>

      <ConfirmDialog
        open={postOpen}
        title={`Post ${run.title}?`}
        message={
          <>
            One journal entry is made: gross pay {formatMoney(t.gross)} and employer SSNIT{" "}
            {formatMoney(t.employer_ssnit)} as expenses; PAYE, SSNIT, other deductions and net pay{" "}
            {formatMoney(t.net)} as amounts owed. The payslips are then frozen until the run is reopened.
            {run.emails_enabled && " Each employee's payslip is emailed to them."}
          </>
        }
        confirmLabel="Post"
        destructive={false}
        pending={post.isPending}
        error={post.error ?? undefined}
        onConfirm={() => post.mutate()}
        onCancel={() => setPostOpen(false)}
      />
      <ConfirmDialog
        open={deleteOpen}
        title={`Delete ${run.title}?`}
        message="The run and its payslips are removed for good."
        confirmLabel="Delete permanently"
        destructive
        pending={remove.isPending}
        error={remove.error ?? undefined}
        onConfirm={() => remove.mutate()}
        onCancel={() => {
          remove.reset();
          setDeleteOpen(false);
        }}
      />
      {reasonFor && (
        <ReasonDialog
          run={run}
          kind={reasonFor}
          onClose={() => setReasonFor(null)}
          onDone={(next) => {
            setReasonFor(null);
            refresh(next);
            toast(reasonFor === "reopen" ? "Reopened" : "Pay run cancelled");
          }}
        />
      )}
      {paidOpen && (
        <MarkPaidDialog
          run={run}
          onClose={() => setPaidOpen(false)}
          onPaid={(next) => {
            setPaidOpen(false);
            refresh(next);
            toast("Marked paid");
          }}
        />
      )}
      {editOpen && (
        <EditRunDialog
          run={run}
          onClose={() => setEditOpen(false)}
          onSaved={(next) => {
            setEditOpen(false);
            refresh(next);
            toast("Saved");
          }}
        />
      )}
    </div>
  );
}

/** Reopen (a posted or paid run) or cancel (a draft): a reason is required
 *  and goes on the run's audit trail. */
function ReasonDialog({
  run,
  kind,
  onClose,
  onDone,
}: {
  run: Run;
  kind: "reopen" | "cancel";
  onClose: () => void;
  onDone: (run: Run) => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => (kind === "reopen" ? reopenRun(run.id, reason.trim()) : cancelRun(run.id, reason.trim())),
    onSuccess: onDone,
    onError: (err) => setError(fieldErrorsFrom(err).reason ?? null),
  });
  const submit = () => {
    if (!reason.trim()) {
      setError("Reason is required.");
      return;
    }
    mutation.mutate();
  };
  const banner = mutation.error
    ? formErrorFrom(mutation.error, kind === "reopen" ? "Couldn't reopen the pay run." : "Couldn't cancel the pay run.")
    : null;
  const entries = [run.move?.name, run.payment_move?.name].filter(Boolean).join(" and ");

  return (
    <Modal open onClose={onClose} title={kind === "reopen" ? "Reopen pay run" : "Cancel pay run"} maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          {kind === "reopen"
            ? `${run.title} goes back to draft${entries ? `: journal entr${entries.includes(" and ") ? "ies" : "y"} ${entries} ${entries.includes(" and ") ? "are" : "is"} removed from accounting` : ""}. Payslips already emailed are not recalled.`
            : `${run.title} is cancelled and can't be changed again. The month is free for a new run.`}
        </p>
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Reason" required>
          <ErpTextarea
            rows={3}
            maxLength={PAY_LIMITS.reason}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
          />
          {error && <p className="text-xs text-destructive">{error}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Back
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending
              ? kind === "reopen"
                ? "Reopening…"
                : "Cancelling…"
              : kind === "reopen"
                ? "Reopen"
                : "Cancel run"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

/** The date paid and the bank or cash journal the net pay left from. */
function MarkPaidDialog({ run, onClose, onPaid }: { run: Run; onClose: () => void; onPaid: (run: Run) => void }) {
  const { settings } = useSettings();
  // Pay is often sent before the pay date, and the server refuses a date paid
  // in the future: offer the pay date only once it has come.
  const today = todayIsoInZone(settings.timezone ?? "UTC");
  const [paidOn, setPaidOn] = useState(run.pay_date < today ? run.pay_date : today);
  const [journalId, setJournalId] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const { data: options } = useQuery({ queryKey: queryKeys.payroll.options(), queryFn: getOptions });
  const journals = options?.payment_journals ?? [];

  const mutation = useMutation({
    mutationFn: () => markRunPaid(run.id, { paid_on: paidOn, journal_id: journalId }),
    onSuccess: onPaid,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const submit = () => {
    const next: FieldErrors = {};
    if (!paidOn) next.paid_on = "Date paid is required.";
    else if (paidOn < run.period) next.paid_on = "Date paid must be on or after the first day of the month paid.";
    else if (paidOn > today) next.paid_on = "Date paid can't be in the future.";
    if (!journalId) next.journal_id = "Paid from is required.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };
  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't mark the run paid.") : null;

  return (
    <Modal open onClose={onClose} title="Mark paid" maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Net pay of {formatMoney(run.totals.net, run.currency)} leaves the chosen account: net salaries payable is debited and
          the bank or cash account credited.
        </p>
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Date paid" required>
          <ErpInput
            type="date"
            value={paidOn}
            min={run.period}
            max={today}
            onChange={(e) => {
              setPaidOn(e.target.value);
              setErrors((p) => clearField(p, "paid_on"));
            }}
          />
          {errors.paid_on && <p className="text-xs text-destructive">{errors.paid_on}</p>}
        </Field>
        <Field label="Paid from" required htmlFor="pay-journal">
          <SearchableSelect
            id="pay-journal"
            value={journalId}
            onChange={(v) => {
              setJournalId(v);
              setErrors((p) => clearField(p, "journal_id"));
            }}
            options={journals.map((j) => ({ value: j.id, label: `${j.name} (${j.code})` }))}
            placeholder={options ? (journals.length ? "Pick a bank or cash journal" : "No bank or cash journals") : "Loading…"}
            searchPlaceholder="Search journals…"
          />
          {errors.journal_id && <p className="text-xs text-destructive">{errors.journal_id}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Mark paid"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

/** A draft run's pay date and notes. */
function EditRunDialog({ run, onClose, onSaved }: { run: Run; onClose: () => void; onSaved: (run: Run) => void }) {
  const [payDate, setPayDate] = useState(run.pay_date);
  const [notes, setNotes] = useState(run.notes ?? "");
  const [errors, setErrors] = useState<FieldErrors>({});
  const mutation = useMutation({
    mutationFn: () => updateRun(run.id, { pay_date: payDate, notes: notes.trim() || null }),
    onSuccess: onSaved,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });
  const submit = () => {
    const next: FieldErrors = {};
    if (!payDate) next.pay_date = "Pay date is required.";
    else if (payDate < run.period) next.pay_date = "Pay date must be on or after the first day of the month paid.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };
  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't save the pay run.") : null;
  return (
    <Modal open onClose={onClose} title={`Edit ${run.title}`} maxWidth="max-w-lg">
      <div className="space-y-4">
        {banner && (
          <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {banner}
          </div>
        )}
        <Field label="Pay date" required>
          <ErpInput
            type="date"
            value={payDate}
            onChange={(e) => {
              setPayDate(e.target.value);
              setErrors((p) => clearField(p, "pay_date"));
            }}
          />
          {errors.pay_date && <p className="text-xs text-destructive">{errors.pay_date}</p>}
        </Field>
        <Field label="Notes">
          <ErpTextarea
            rows={3}
            maxLength={PAY_LIMITS.notes}
            value={notes}
            onChange={(e) => {
              setNotes(e.target.value);
              setErrors((p) => clearField(p, "notes"));
            }}
          />
          {errors.notes && <p className="text-xs text-destructive">{errors.notes}</p>}
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Save"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

export function RunPage() {
  return (
    <PermissionGate appId={PAYROLL_APP} action="read" fallback={<AccessDenied />}>
      <RunInner />
    </PermissionGate>
  );
}
