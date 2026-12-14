"use client";

/**
 * Billing a term (`/fees/billing`, Fees Manager `bill`).
 *
 * Pick the term (and, optionally, only some grade levels or classes), then
 * Preview: every student in those classes with the lines they would be
 * billed (structure amounts, discounts, net) and the students who would be
 * skipped, and why. Nothing is written until Confirm, which bills exactly
 * the students the preview listed: one bill each, an invoice to the primary
 * guardian, posted unless "leave as drafts" is ticked. Running it again
 * skips everyone already billed for the term.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  Field,
  FormSection,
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
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  SKIP_REASON_LABELS,
  confirmBilling,
  formatMoney,
  formatPercent,
  previewBilling,
  skippedByReason,
  type BillingPreview,
  type BillingResult,
  type BillingRunInput,
  type PreviewSkipped,
  type PreviewStudent,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { defaultTermId, fetchAcademicYears, fetchClassOptions, fetchGradeLevels, termOptions } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { ErrorBanner, FieldError } from "./FeesShared";

/** A multi-pick as chips plus a select to add one more. */
function MultiPick({
  value,
  onChange,
  options,
  placeholder,
}: {
  value: string[];
  onChange: (ids: string[]) => void;
  options: { value: string; label: string }[];
  placeholder: string;
}) {
  const left = options.filter((o) => !value.includes(o.value));
  return (
    <div className="space-y-2">
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {value.map((id) => (
            <span key={id} className="flex items-center gap-1 rounded-md bg-muted px-2 py-0.5 text-xs">
              {options.find((o) => o.value === id)?.label ?? "…"}
              <button
                type="button"
                aria-label="Remove"
                onClick={() => onChange(value.filter((v) => v !== id))}
                className="text-muted-foreground hover:text-foreground"
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
      <SearchableSelect
        value=""
        onChange={(id) => id && onChange([...value, id])}
        options={left}
        placeholder={value.length ? "Add another…" : placeholder}
        searchPlaceholder="Search…"
        disabled={left.length === 0}
      />
    </div>
  );
}

function BillingRunInner() {
  const queryClient = useQueryClient();
  const { formatDate } = useSettings();
  const perms = useAppPermissions("fees");

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const [termChoice, setTermChoice] = useState("");
  const termId = termChoice || (years ? defaultTermId(years) : "");
  const year = (years ?? []).find((y) => y.terms.some((t) => t.id === termId));

  const [gradeLevelIds, setGradeLevelIds] = useState<string[]>([]);
  const [classIds, setClassIds] = useState<string[]>([]);
  const [dueDate, setDueDate] = useState("");
  const [leaveAsDrafts, setLeaveAsDrafts] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [preview, setPreview] = useState<BillingPreview | null>(null);
  const [previewedWith, setPreviewedWith] = useState<BillingRunInput | null>(null);
  const [result, setResult] = useState<BillingResult | null>(null);
  const [resultCurrency, setResultCurrency] = useState<string | undefined>(undefined);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const { data: levels } = useQuery({
    queryKey: queryKeys.school.gradeLevels(false),
    queryFn: () => fetchGradeLevels(false),
  });
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ academic_year_id: year?.id ?? "", limit: 200 }),
    queryFn: () => fetchClassOptions({ academic_year_id: year?.id, limit: 200 }),
    enabled: Boolean(year),
  });

  const body: BillingRunInput = {
    term_id: termId,
    grade_level_ids: gradeLevelIds,
    class_ids: classIds,
    due_date: dueDate || null,
    leave_as_drafts: leaveAsDrafts,
  };
  const stale = preview !== null && JSON.stringify(previewedWith) !== JSON.stringify(body);

  const resetRun = () => {
    setResult(null);
    setErrors({});
  };

  const previewMutation = useMutation({
    mutationFn: () => previewBilling(body),
    onSuccess: (p) => {
      setPreview(p);
      setPreviewedWith(body);
      setExpanded(new Set());
      setErrors({});
    },
    onError: (err) => {
      setPreview(null);
      setErrors(fieldErrorsFrom(err));
    },
  });

  const confirmMutation = useMutation({
    mutationFn: () => confirmBilling({ ...previewedWith!, student_ids: preview!.students.map((s) => s.student.id) }),
    onSuccess: (res) => {
      setConfirmOpen(false);
      setResultCurrency(preview?.currency);
      setResult(res);
      setPreview(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.all() });
      toast(`${res.created} bill${res.created === 1 ? "" : "s"} created`);
    },
  });

  if (!perms.has("bill")) return <AccessDenied />;

  const runPreview = () => {
    const next: FieldErrors = {};
    if (!termId) next.term_id = "Term is required.";
    setErrors(next);
    setResult(null);
    if (Object.keys(next).length === 0) previewMutation.mutate();
  };

  const levelOptions = (levels ?? []).map((l) => ({ value: l.id, label: l.name }));
  const classOptions = (classes ?? []).map((c) => ({ value: c.id, label: c.name }));
  const previewError = previewMutation.error ? formErrorFrom(previewMutation.error, "Couldn't preview the billing run.") : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Fees", href: "/fees" }]}
        title="Bill a term"
        actions={
          <div className="flex items-center gap-2">
            <GhostButton onClick={runPreview} disabled={previewMutation.isPending || !termId}>
              {previewMutation.isPending ? "Working…" : preview ? "Preview again" : "Preview"}
            </GhostButton>
            <PrimaryButton
              onClick={() => {
                confirmMutation.reset();
                setConfirmOpen(true);
              }}
              disabled={!preview || stale || preview.students.length === 0}
              title={
                !preview
                  ? "Preview the run first"
                  : stale
                    ? "The choices changed since the preview: preview again"
                    : preview.students.length === 0
                      ? "Nobody to bill"
                      : undefined
              }
            >
              Confirm
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <FormSection heading="Who and when" columns={2}>
          <Field label="Term" required>
            <SearchableSelect
              value={termId}
              onChange={(v) => {
                setTermChoice(v);
                setClassIds([]);
                resetRun();
                setErrors((p) => clearField(p, "term_id"));
              }}
              options={termOptions(years ?? [])}
              placeholder="Choose a term"
              searchPlaceholder="Search terms…"
            />
            <FieldError message={errors.term_id} />
          </Field>
          <Field label="Due date" help="Blank: the term's first day plus the days set in Fees settings (never before today).">
            <ErpInput
              type="date"
              value={dueDate}
              onChange={(e) => {
                setDueDate(e.target.value);
                setErrors((p) => clearField(p, "due_date"));
              }}
            />
            <FieldError message={errors.due_date} />
          </Field>
          <Field label="Grade levels" help="Blank: every grade level.">
            <MultiPick value={gradeLevelIds} onChange={setGradeLevelIds} options={levelOptions} placeholder="All grade levels" />
            <FieldError message={errors.grade_level_ids} />
          </Field>
          <Field label="Classes" help={year ? `Classes of ${year.name}. Blank: every class.` : "Blank: every class."}>
            <MultiPick value={classIds} onChange={setClassIds} options={classOptions} placeholder="All classes" />
            <FieldError message={errors.class_ids} />
          </Field>
          <CheckField
            label="Leave as drafts"
            help="Drafts can be checked and edited, then posted one by one. Otherwise every bill is posted at once."
            checked={leaveAsDrafts}
            onChange={setLeaveAsDrafts}
          />
        </FormSection>

        <div className="space-y-4 px-6 py-6">
          <ErrorBanner>{previewError}</ErrorBanner>
          {result && (
            <ResultSummary result={result} currency={resultCurrency} termId={previewedWith?.term_id ?? termId} />
          )}
          {stale && (
            <p className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300">
              The choices above changed since this preview. Preview again before confirming.
            </p>
          )}
          {preview && (
            <>
              <div className="flex flex-wrap gap-x-6 gap-y-1 text-sm text-muted-foreground">
                <span>
                  {preview.term.name} · {preview.academic_year.name}
                </span>
                <span>Bill date {formatDate(preview.bill_date)}</span>
                <span>Due {formatDate(preview.due_date)}</span>
                <span>
                  {preview.students.length} student{preview.students.length === 1 ? "" : "s"} to bill ·{" "}
                  <span className="font-medium text-foreground">{formatMoney(preview.total, preview.currency)}</span>
                </span>
                {preview.skipped.length > 0 && <span>{preview.skipped.length} skipped</span>}
              </div>
              <PreviewTable
                students={preview.students}
                currency={preview.currency}
                expanded={expanded}
                onToggle={(id) =>
                  setExpanded((prev) => {
                    const next = new Set(prev);
                    if (next.has(id)) next.delete(id);
                    else next.add(id);
                    return next;
                  })
                }
              />
              <SkippedList skipped={preview.skipped} />
            </>
          )}
          {!preview && !result && !previewMutation.isPending && (
            <p className="text-sm text-muted-foreground">
              Choose a term and press Preview to see who would be billed and for what. Nothing is created
              until you confirm.
            </p>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmOpen}
        title={`Bill ${preview?.students.length ?? 0} student${preview?.students.length === 1 ? "" : "s"}?`}
        message={
          preview ? (
            <>
              {preview.students.length} bill{preview.students.length === 1 ? "" : "s"} totalling{" "}
              {formatMoney(preview.total, preview.currency)} for {preview.term.name} {preview.academic_year.name},
              due {formatDate(preview.due_date)}.{" "}
              {previewedWith?.leave_as_drafts
                ? "They are left as drafts to check and post."
                : "They are posted at once and owed by each student's primary guardian."}
            </>
          ) : (
            ""
          )
        }
        confirmLabel={previewedWith?.leave_as_drafts ? "Create drafts" : "Create and post"}
        destructive={false}
        pending={confirmMutation.isPending}
        error={confirmMutation.error ?? undefined}
        onConfirm={() => confirmMutation.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </div>
  );
}

function PreviewTable({
  students,
  currency,
  expanded,
  onToggle,
}: {
  students: PreviewStudent[];
  currency: string;
  expanded: Set<string>;
  onToggle: (id: string) => void;
}) {
  if (students.length === 0) {
    return <p className="text-sm text-muted-foreground">Nobody would be billed.</p>;
  }
  return (
    <div className="overflow-x-auto rounded-xl border border-border bg-card">
      <ListTable
        minWidth="min-w-[900px]"
        head={
          <>
            <Th className="w-8">
              <span className="sr-only">Lines</span>
            </Th>
            <Th>Student</Th>
            <Th>Class</Th>
            <Th>Billed to</Th>
            <Th>Lines</Th>
            <Th align="right">Total</Th>
          </>
        }
      >
        {students.map((s) => {
          const open = expanded.has(s.student.id);
          const discounted = s.lines.some((l) => l.discount_percent > 0 || l.fixed_discount > 0);
          return (
            <PreviewRows key={s.student.id} s={s} open={open} discounted={discounted} currency={currency} onToggle={() => onToggle(s.student.id)} />
          );
        })}
      </ListTable>
    </div>
  );
}

function PreviewRows({
  s,
  open,
  discounted,
  currency,
  onToggle,
}: {
  s: PreviewStudent;
  open: boolean;
  discounted: boolean;
  currency: string;
  onToggle: () => void;
}) {
  return (
    <>
      <Tr onClick={onToggle}>
        <Td>
          {open ? (
            <ChevronDown className="size-4 text-muted-foreground" aria-hidden="true" />
          ) : (
            <ChevronRight className="size-4 text-muted-foreground" aria-hidden="true" />
          )}
        </Td>
        <Td className="max-w-[16rem]">
          <span className="block truncate font-medium" title={s.student.full_name}>
            {s.student.full_name}
          </span>
          <span className="text-xs text-muted-foreground">{s.student.student_number}</span>
        </Td>
        <Td className="max-w-[10rem] truncate">{s.school_class.name}</Td>
        <Td className="max-w-[12rem] truncate" title={s.guardian.name}>
          {s.guardian.name}
        </Td>
        <Td className="text-[13px] text-muted-foreground">
          {s.lines.length} line{s.lines.length === 1 ? "" : "s"}
          {s.new_student && (
            <>
              {" "}
              <StatusPill tone="info">New student</StatusPill>
            </>
          )}
          {discounted && (
            <>
              {" "}
              <StatusPill tone="good">Discount</StatusPill>
            </>
          )}
        </Td>
        <Td align="right" className="whitespace-nowrap font-medium tabular-nums">
          {formatMoney(s.total, currency)}
        </Td>
      </Tr>
      {open && (
        <tr>
          <td colSpan={6} className="bg-muted/20 px-12 py-3">
            <table className="w-full text-[13px]">
              <thead className="text-muted-foreground">
                <tr>
                  <th className="py-1 text-left font-normal">Item</th>
                  <th className="py-1 text-right font-normal">Amount</th>
                  <th className="py-1 text-right font-normal">Fixed discount</th>
                  <th className="py-1 text-right font-normal">Discount %</th>
                  <th className="py-1 text-right font-normal">Net</th>
                </tr>
              </thead>
              <tbody>
                {s.lines.map((l, i) => (
                  <tr key={`${l.fee_item.id}-${i}`}>
                    <td className="py-1" title={l.description}>
                      {l.description}
                    </td>
                    <td className="py-1 text-right tabular-nums">{formatMoney(l.amount)}</td>
                    <td className="py-1 text-right tabular-nums">{l.fixed_discount ? formatMoney(-l.fixed_discount) : "—"}</td>
                    <td className="py-1 text-right tabular-nums">{l.discount_percent ? formatPercent(l.discount_percent) : "—"}</td>
                    <td className="py-1 text-right font-medium tabular-nums">{formatMoney(l.net)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </td>
        </tr>
      )}
    </>
  );
}

function SkippedList({ skipped }: { skipped: PreviewSkipped[] }) {
  if (skipped.length === 0) return null;
  return (
    <section className="rounded-xl border border-border bg-card px-5 py-4">
      <h2 className="mb-2 text-sm font-semibold text-foreground">
        Skipped ({skipped.length})
      </h2>
      <div className="space-y-3">
        {skippedByReason(skipped).map(([reason, rows]) => (
          <div key={reason}>
            <p className="text-[13px] font-medium text-foreground">
              {SKIP_REASON_LABELS[reason]} ({rows.length})
            </p>
            <ul className="mt-1 space-y-0.5 text-[13px] text-muted-foreground">
              {rows.map((r) => (
                <li key={r.student.id}>
                  <span className="text-foreground">{r.student.full_name}</span>
                  {r.school_class ? ` (${r.school_class.name})` : ""}: {r.message}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}

function ResultSummary({
  result,
  currency,
  termId,
}: {
  result: BillingResult;
  currency?: string;
  termId: string;
}) {
  return (
    <div role="status" className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 px-5 py-4 text-sm">
      <p className="font-medium text-foreground">
        {result.created} bill{result.created === 1 ? "" : "s"} created
        {result.posted > 0 ? `, ${result.posted} posted` : ", left as drafts"}, totalling{" "}
        {formatMoney(result.total, currency)}.
        {result.skipped.length > 0 && ` ${result.skipped.length} skipped.`}
      </p>
      {result.failed.length > 0 && (
        <div className="mt-2 text-destructive">
          <p className="font-medium">
            {result.failed.length} could not be billed:
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {result.failed.map((f) => (
              <li key={f.student.id}>
                {f.student.full_name}: {f.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {result.skipped.length > 0 && (
        <div className="mt-2">
          <SkippedList skipped={result.skipped} />
        </div>
      )}
      <Link href={`/fees/bills?term_id=${termId}`} className="mt-2 inline-block text-primary hover:underline">
        See the term&apos;s bills
      </Link>
    </div>
  );
}

export function BillingRun() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <BillingRunInner />
    </PermissionGate>
  );
}
