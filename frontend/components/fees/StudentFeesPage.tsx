"use client";

/**
 * One student's fees: what they were billed, paid and owe; their bills and
 * receipts; discounts; the optional items they are opted into for a year;
 * the reminders their guardians were sent; and statements (the student's,
 * or a guardian's covering every child billed to them) as PDFs.
 *
 * Recording a payment and raising an extra bill open their own pages with
 * the student filled in.
 */

import { useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText } from "lucide-react";

import { openPdf } from "@/components/exams/files";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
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
import { apiClient } from "@/lib/api-client";
import { fieldErrorsFrom, formErrorFrom, isNotFound } from "@/lib/api-errors";
import {
  REMINDER_KIND_LABELS,
  formatMoney,
  getStudentFees,
  getStudentOptions,
  guardianStatementUrl,
  listStudentReminders,
  setStudentOptions,
  studentStatementUrl,
  type StudentFees,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import {
  STUDENT_STATUS_LABELS,
  fetchAcademicYears,
  type StudentStatus,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";

import { StudentDiscounts } from "./StudentDiscounts";
import { FeeFigures, StudentBillsTable, StudentReceiptsTable } from "./StudentFeesTables";

const LIST_HREF = "/fees/students";

/** The API's message for a toast: the form error, else the first field error. */
function messageOf(err: unknown, fallback: string): string {
  return formErrorFrom(err, fallback) ?? Object.values(fieldErrorsFrom(err))[0] ?? fallback;
}

function Section({
  title,
  help,
  actions,
  children,
}: {
  title: string;
  help?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          {help && <p className="text-[13px] text-muted-foreground">{help}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

function StudentFeesLoader() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.fees.students.detail(id),
    queryFn: () => getStudentFees(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
  });
  if (isNotFound(error)) {
    return <RecordNotFound listHref={LIST_HREF} listLabel="Students" what="student" />;
  }
  if (error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load this student's fees.")}
      </div>
    );
  }
  if (isLoading || !data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <StudentFeesView fees={data} />;
}

function StudentFeesView({ fees }: { fees: StudentFees }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const perms = useAppPermissions("fees");
  const studentId = fees.student.id;
  const [statementOpen, setStatementOpen] = useState(false);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.fees.students.all() });
  };

  const openGuardianStatement = async (partnerId: string) => {
    try {
      await openPdf(() => apiClient.getBlob(guardianStatementUrl(partnerId)));
    } catch (err) {
      toast(messageOf(err, "Couldn't open the statement."), "error");
    }
  };

  const status = fees.status as StudentStatus;

  return (
    <div className="flex h-full flex-col">
      <PageHeader
        crumbs={[
          { label: "Fees", href: "/fees" },
          { label: "Students", href: LIST_HREF },
        ]}
        title={fees.student.full_name}
        status={
          fees.status !== "active" ? (
            <StatusPill tone="neutral">{STUDENT_STATUS_LABELS[status] ?? fees.status}</StatusPill>
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={() => setStatementOpen(true)}>
              <FileText className="size-3.5" aria-hidden="true" /> Statement
            </GhostButton>
            {perms.canCreate && (
              <GhostButton onClick={() => router.push(`/fees/bills/new?student_id=${studentId}`)}>
                Extra bill
              </GhostButton>
            )}
            {perms.canCreate && (
              <PrimaryButton onClick={() => router.push(`/fees/payments/new?student_id=${studentId}`)}>
                Record payment
              </PrimaryButton>
            )}
          </div>
        }
      />
      <div className="flex-1 space-y-8 overflow-y-auto px-6 py-6">
        <p className="text-[13px] text-muted-foreground">
          {fees.student.student_number}
          {fees.school_class && ` · ${fees.school_class.name}`}
          {fees.academic_year && ` (${fees.academic_year.name})`}
        </p>
        <FeeFigures
          currency={fees.currency}
          billed={fees.billed}
          paid={fees.paid}
          balance={fees.balance}
          overdue={fees.overdue}
          creditHeld={fees.credit_held}
          creditHref={`/fees/online-payments?student_id=${fees.student.id}&attention=true`}
        />

        <Section
          title="Guardians"
          help="Bills go to the primary guardian. A guardian's statement covers every child billed to them."
        >
          {fees.guardians.length === 0 ? (
            <p className="text-[13px] text-muted-foreground">
              No guardians yet: add one on the student&apos;s School page before billing.
            </p>
          ) : (
            <ul className="divide-y divide-border rounded-lg border border-border">
              {fees.guardians.map((g) => (
                <li key={g.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="truncate font-medium" title={g.name}>{g.name}</span>
                    {g.is_primary && <StatusPill tone="info">Primary</StatusPill>}
                    <span className="truncate text-[13px] text-muted-foreground">
                      {g.email || "No email address"}
                    </span>
                  </div>
                  <GhostButton onClick={() => void openGuardianStatement(g.id)}>Statement</GhostButton>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Bills">
          <StudentBillsTable bills={fees.bills} />
        </Section>

        <Section title="Receipts">
          <StudentReceiptsTable receipts={fees.receipts} />
        </Section>

        <StudentDiscounts
          studentId={studentId}
          discounts={fees.discounts}
          currency={fees.currency}
          onChanged={refresh}
        />

        <OptionalItems studentId={studentId} />

        <Reminders studentId={studentId} currency={fees.currency} />
      </div>

      <StatementDialog
        open={statementOpen}
        studentId={studentId}
        onClose={() => setStatementOpen(false)}
      />
    </div>
  );
}

// ── Optional items ────────────────────────────────────────────────────────────

function OptionalItems({ studentId }: { studentId: string }) {
  const canUpdate = useAppPermissions("fees").canUpdate;
  const queryClient = useQueryClient();
  const [yearId, setYearId] = useState("");
  const [draft, setDraft] = useState<string[] | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const yearOptions = useMemo(
    () =>
      (years ?? []).map((y) => ({
        value: y.id,
        label: `${y.name}${y.is_current ? " (current)" : ""}`,
      })),
    [years],
  );

  const { data, error } = useQuery({
    queryKey: queryKeys.fees.students.options(studentId, yearId || undefined),
    queryFn: () => getStudentOptions(studentId, yearId || undefined),
  });
  const saved = useMemo(() => (data?.items ?? []).map((i) => i.id), [data]);
  const chosen = draft ?? saved;
  const choices = useMemo(() => {
    const list = [...(data?.available ?? [])];
    for (const i of data?.items ?? []) if (!list.some((x) => x.id === i.id)) list.push(i);
    return list.sort((a, b) => a.name.localeCompare(b.name));
  }, [data]);
  const dirty =
    draft !== null && JSON.stringify([...draft].sort()) !== JSON.stringify([...saved].sort());

  const mutation = useMutation({
    mutationFn: () => setStudentOptions(studentId, data!.academic_year.id, chosen),
    onSuccess: (next) => {
      toast("Saved");
      setDraft(null);
      queryClient.setQueryData(queryKeys.fees.students.options(studentId, yearId || undefined), next);
      queryClient.invalidateQueries({ queryKey: ["fees", "students", "options", studentId] });
    },
    onError: (err) => toast(messageOf(err, "Couldn't save the optional items."), "error"),
  });

  const toggle = (id: string) =>
    setDraft(chosen.includes(id) ? chosen.filter((x) => x !== id) : [...chosen, id]);

  return (
    <Section
      title="Optional items"
      help="Items marked optional on a fee structure (transport, feeding) are billed only to students opted in for the year."
      actions={
        canUpdate && data ? (
          <div className="flex items-center gap-2">
            <GhostButton onClick={() => setDraft(null)} disabled={!dirty}>
              Discard
            </GhostButton>
            <PrimaryButton
              onClick={() => mutation.mutate()}
              disabled={!dirty || mutation.isPending}
              title={!dirty ? "Nothing has changed yet" : undefined}
            >
              {mutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        ) : undefined
      }
    >
      <div className="flex w-full flex-col gap-1 sm:w-64">
        <label htmlFor="fees-options-year" className="text-[13px] text-muted-foreground">
          Academic year
        </label>
        <SearchableSelect
          id="fees-options-year"
          value={yearId || data?.academic_year.id || ""}
          onChange={(v) => {
            setYearId(v);
            setDraft(null);
          }}
          options={yearOptions}
          placeholder="Current year"
          searchPlaceholder="Search years…"
        />
      </div>
      {error ? (
        <p className="text-[13px] text-destructive">
          {formErrorFrom(error, "Couldn't load the optional items.")}
        </p>
      ) : data === undefined ? (
        <p className="text-[13px] text-muted-foreground">Loading…</p>
      ) : choices.length === 0 ? (
        <p className="text-[13px] text-muted-foreground">
          No fee structure for {data.academic_year.name} has optional items.
        </p>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {choices.map((item) => (
            <li key={item.id}>
              <CheckField
                label={item.name}
                checked={chosen.includes(item.id)}
                disabled={!canUpdate}
                onChange={() => toggle(item.id)}
              />
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

// ── Reminders ─────────────────────────────────────────────────────────────────

function Reminders({ studentId, currency }: { studentId: string; currency: string }) {
  const { formatDate } = useSettings();
  const { data, error } = useQuery({
    queryKey: queryKeys.fees.students.reminders(studentId),
    queryFn: () => listStudentReminders(studentId),
  });
  const rows = data ?? [];
  return (
    <Section title="Reminders sent">
      {error && (
        <p className="text-[13px] text-destructive">
          {formErrorFrom(error, "Couldn't load the reminders.")}
        </p>
      )}
      <div className="overflow-x-auto rounded-lg border border-border">
        <ListTable
          minWidth="min-w-[720px]"
          head={
            <>
              <Th>Sent</Th>
              <Th>To</Th>
              <Th>Bills</Th>
              <Th>How</Th>
              <Th align="right">Overdue then</Th>
            </>
          }
        >
          {rows.map((r) => (
            <Tr key={r.id}>
              <Td className="whitespace-nowrap">{formatDate(r.sent_at)}</Td>
              <Td className="max-w-[16rem] truncate" title={r.sent_to}>{r.sent_to}</Td>
              <Td className="max-w-[14rem] truncate" title={r.bills.join(", ")}>{r.bills.join(", ")}</Td>
              <Td className="whitespace-nowrap">
                {REMINDER_KIND_LABELS[r.kind]}
                {r.sent_by && <span className="text-muted-foreground"> · {r.sent_by}</span>}
              </Td>
              <Td align="right" className="whitespace-nowrap tabular-nums">{formatMoney(r.amount, currency)}</Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={5} align="center">
                <span className="text-muted-foreground">
                  {data === undefined && !error ? "Loading…" : "No reminders sent."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </div>
    </Section>
  );
}

// ── Statement ─────────────────────────────────────────────────────────────────

function StatementDialog({
  open,
  studentId,
  onClose,
}: {
  open: boolean;
  studentId: string;
  onClose: () => void;
}) {
  return (
    <Modal open={open} onClose={onClose} title="Fees statement">
      {open && <StatementFields studentId={studentId} onClose={onClose} />}
    </Modal>
  );
}

function StatementFields({ studentId, onClose }: { studentId: string; onClose: () => void }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (from && to && to < from) {
      setError("The end date is before the start date.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await openPdf(() =>
        apiClient.getBlob(
          studentStatementUrl(studentId, { date_from: from || undefined, date_to: to || undefined }),
        ),
      );
      onClose();
    } catch (err) {
      setError(messageOf(err, "Couldn't open the statement."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      <p className="text-[13px] text-muted-foreground">
        Bills and payments with a running balance. Leave the dates blank for everything; with a
        start date, earlier entries make up the opening balance.
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="From">
          <ErpInput type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="To">
          <ErpInput type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </Field>
      </div>
      {error && <p className="text-xs text-destructive">{error}</p>}
      <div className="flex justify-end gap-2 pt-1">
        <GhostButton onClick={onClose}>Cancel</GhostButton>
        <PrimaryButton type="submit" disabled={busy}>
          {busy ? "Opening…" : "Open PDF"}
        </PrimaryButton>
      </div>
    </form>
  );
}

export function StudentFeesPage() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <StudentFeesLoader />
    </PermissionGate>
  );
}
