"use client";

/**
 * Operator console → a school: its use against its plan's limits, its plan,
 * its state (with a reason, a hold and its release), the date it is covered
 * until, its invoices (and issuing the next one now), opening it read-only
 * while its support access is on, its exports, closing, reopening and
 * deleting it, and its history. Every change asks for a reason and is written to
 * the history; the lines marked "Shown to the school" appear on the school's
 * Settings → Subscription.
 */

import { use, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Archive,
  CalendarPlus,
  Eye,
  FilePlus2,
  Pause,
  Play,
  PlayCircle,
  Repeat,
  ToggleLeft,
} from "lucide-react";

import {
  CheckField,
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ExportList } from "@/components/tenants/SchoolData";
import { InvoiceList } from "@/components/tenants/SubscriptionBilling";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, isNotFound, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import {
  PLAN_LIMITS,
  SETTABLE_STATES,
  SIGNUP_LABELS,
  STATE_LABELS,
  STATE_TONES,
  changeSchoolHold,
  changeSchoolPlan,
  changeSchoolState,
  closeSchool,
  deleteSchool,
  exportPending,
  extendSchoolCover,
  getSchool,
  issueInvoiceNow,
  openSupportSession,
  reopenSchool,
  requestSchoolExport,
  schoolExportFile,
  listPlans,
  runSchoolNow,
  schoolInvoicePdf,
  usageText,
  type AccountState,
  type SchoolDetail,
} from "@/lib/tenants";
import { supportStartUrl } from "@/lib/support-session";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const CRUMBS = [
  { label: "Operator", href: "/operator/schools" },
  { label: "Schools", href: "/operator/schools" },
];

type Dialog = "plan" | "state" | "hold" | "cover" | "close" | "reopen" | "delete" | null;

function FieldError({ message }: { message?: string }) {
  return message ? <p className="text-xs text-destructive">{message}</p> : null;
}

/** The reason box every change asks for. */
function ReasonField({
  value,
  error,
  onChange,
}: {
  value: string;
  error?: string;
  onChange: (value: string) => void;
}) {
  return (
    <Field label="Reason" required help="Written to the school's history.">
      <ErpTextarea
        rows={2}
        value={value}
        maxLength={PLAN_LIMITS.reason}
        aria-invalid={error ? true : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      <FieldError message={error} />
    </Field>
  );
}

/** A dialog's form: reason required, field errors from the server, unsaved
 *  changes guarded, closed and refreshed on success. */
function ChangeDialog({
  title,
  school,
  dirty,
  check,
  send,
  onClose,
  children,
  confirmLabel = "Save",
  doneText = "Saved",
  destructive = false,
}: {
  title: string;
  school: SchoolDetail;
  dirty: boolean;
  check: () => FieldErrors;
  send: () => Promise<SchoolDetail>;
  onClose: (saved?: SchoolDetail) => void;
  children: (errors: FieldErrors, clear: (field: string) => void) => React.ReactNode;
  confirmLabel?: string;
  doneText?: string;
  /** A red button: the change can't be taken back (closing, deleting). */
  destructive?: boolean;
}) {
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: send,
    onSuccess: (saved) => {
      toast(doneText);
      onClose(saved);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the change."));
    },
  });
  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending && !mutation.isSuccess);
  const close = () => guard(() => onClose());
  const clear = (field: string) => {
    setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };
  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems = check();
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) mutation.mutate();
  };
  return (
    <>
      <Modal open onClose={close} title={`${title}: ${school.school_name}`} maxWidth="max-w-lg">
        <form onSubmit={submit} noValidate className="space-y-4">
          {children(errors, clear)}
          {formError && (
            <p role="alert" className="text-sm text-destructive">
              {formError}
            </p>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <GhostButton onClick={close} disabled={mutation.isPending}>
              Cancel
            </GhostButton>
            {destructive ? (
              <button
                type="submit"
                disabled={mutation.isPending || !dirty}
                title={dirty ? undefined : "Fill in the form first"}
                className="flex h-8 items-center gap-1.5 rounded-md bg-destructive px-4 text-sm font-medium text-destructive-foreground hover:opacity-90 disabled:opacity-50"
              >
                {mutation.isPending ? "Working…" : confirmLabel}
              </button>
            ) : (
              <PrimaryButton type="submit" disabled={mutation.isPending || !dirty} title={dirty ? undefined : "Nothing has changed yet"}>
                {mutation.isPending ? "Saving…" : confirmLabel}
              </PrimaryButton>
            )}
          </div>
        </form>
      </Modal>
      {dialog}
    </>
  );
}

function reasonProblem(reason: string): FieldErrors {
  return reason.trim() ? {} : { reason: "Reason is required." };
}

function PlanDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const [planId, setPlanId] = useState(school.plan?.id ?? "");
  const [atNext, setAtNext] = useState(false);
  const [reason, setReason] = useState("");
  const { data: plans } = useQuery({
    queryKey: queryKeys.tenants.plans.list({ active: true, size: 100 }),
    queryFn: () => listPlans({ active: true, size: 100 }),
  });
  const options = [
    { value: "", label: "No plan (no limits, never billed)" },
    ...(plans?.items ?? []).map((p) => ({ value: p.id, label: `${p.name} (${p.code})` })),
  ];
  return (
    <ChangeDialog
      title="Change plan"
      school={school}
      dirty={planId !== (school.plan?.id ?? "") || Boolean(reason.trim())}
      check={() => reasonProblem(reason)}
      send={() => changeSchoolPlan(school.id, { plan_id: planId || null, at_next_period: atNext, reason: reason.trim() })}
      onClose={onClose}
    >
      {(errors, clear) => (
        <>
          <Field label="Plan">
            <SearchableSelect
              value={planId}
              onChange={(value) => {
                setPlanId(value);
                clear("plan_id");
              }}
              options={options}
            />
            <FieldError message={errors.plan_id} />
          </Field>
          {school.plan && (
            <CheckField
              label="From the next period"
              help="The school keeps its plan until the period it has paid for ends."
              checked={atNext}
              onChange={setAtNext}
            />
          )}
          {!school.plan && planId && (
            <p className="rounded-md border border-border bg-muted/40 px-3 py-2 text-[13px] text-muted-foreground">
              A school with no plan starts the plan&apos;s trial today, or a first period when the plan has no trial.
            </p>
          )}
          <ReasonField
            value={reason}
            error={errors.reason}
            onChange={(v) => {
              setReason(v);
              clear("reason");
            }}
          />
        </>
      )}
    </ChangeDialog>
  );
}

function StateDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const [state, setState] = useState<AccountState>(school.state === "closed" ? "off" : school.state);
  const [hold, setHold] = useState(school.held);
  const [reason, setReason] = useState("");
  return (
    <ChangeDialog
      title="Change state"
      school={school}
      dirty={state !== school.state || hold !== school.held || Boolean(reason.trim())}
      check={() => reasonProblem(reason)}
      send={() => changeSchoolState(school.id, { state, hold, reason: reason.trim() })}
      onClose={onClose}
    >
      {(errors, clear) => (
        <>
          <Field label="State" required>
            <ErpSelect
              value={state}
              onChange={(e) => {
                setState(e.target.value as AccountState);
                clear("state");
              }}
            >
              {SETTABLE_STATES.map((s) => (
                <option key={s} value={s}>
                  {STATE_LABELS[s]}
                </option>
              ))}
            </ErpSelect>
            <FieldError message={errors.state} />
          </Field>
          <CheckField
            label="Hold this state"
            help="The hourly check leaves a held school as it is until it is released."
            checked={hold}
            onChange={setHold}
          />
          <ReasonField
            value={reason}
            error={errors.reason}
            onChange={(v) => {
              setReason(v);
              clear("reason");
            }}
          />
        </>
      )}
    </ChangeDialog>
  );
}

function HoldDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const [reason, setReason] = useState("");
  const held = !school.held;
  return (
    <ChangeDialog
      title={held ? "Hold" : "Release"}
      school={school}
      dirty={Boolean(reason.trim())}
      check={() => reasonProblem(reason)}
      send={() => changeSchoolHold(school.id, { held, reason: reason.trim() })}
      onClose={onClose}
    >
      {(errors, clear) => (
        <>
          <p className="text-[13px] text-muted-foreground">
            {held
              ? `The school stays ${school.state_label.toLowerCase()} whatever its dates say, until it is released.`
              : "The hourly check manages the school's state again from its next run."}
          </p>
          <ReasonField
            value={reason}
            error={errors.reason}
            onChange={(v) => {
              setReason(v);
              clear("reason");
            }}
          />
        </>
      )}
    </ChangeDialog>
  );
}

function CoverDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone ?? "UTC");
  const [until, setUntil] = useState(school.covered_until ?? "");
  const [reason, setReason] = useState("");
  return (
    <ChangeDialog
      title={school.state === "trial" ? "Extend the trial" : "Change covered until"}
      school={school}
      dirty={until !== (school.covered_until ?? "") || Boolean(reason.trim())}
      check={() => {
        const errors = reasonProblem(reason);
        if (!until) errors.until = "Covered until is required.";
        else if (until < today) errors.until = "Covered until can't be in the past.";
        return errors;
      }}
      send={() => extendSchoolCover(school.id, { until, reason: reason.trim() })}
      onClose={onClose}
    >
      {(errors, clear) => (
        <>
          <Field
            label="Covered until"
            required
            help="The last day the school is paid for, or on trial. A later date brings a read-only or switched-off school back at once."
          >
            <ErpInput
              type="date"
              min={today}
              value={until}
              aria-invalid={errors.until ? true : undefined}
              onChange={(e) => {
                setUntil(e.target.value);
                clear("until");
              }}
            />
            <FieldError message={errors.until} />
          </Field>
          <ReasonField
            value={reason}
            error={errors.reason}
            onChange={(v) => {
              setReason(v);
              clear("reason");
            }}
          />
        </>
      )}
    </ChangeDialog>
  );
}

function CloseDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const [reason, setReason] = useState("");
  return (
    <ChangeDialog
      title="Close school"
      school={school}
      dirty={Boolean(reason.trim())}
      check={() => reasonProblem(reason)}
      send={() => closeSchool(school.id, reason.trim())}
      onClose={onClose}
      confirmLabel="Close school"
      doneText="School closed"
      destructive
    >
      {(errors, clear) => (
        <>
          <p className="text-[13px] text-muted-foreground">
            The school is switched off at once. Its administrators can still sign in to export its data. Its data
            can be deleted for good once the days kept in Settings have passed; until then you can reopen it.
          </p>
          <ReasonField
            value={reason}
            error={errors.reason}
            onChange={(v) => {
              setReason(v);
              clear("reason");
            }}
          />
        </>
      )}
    </ChangeDialog>
  );
}

function ReopenDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const [reason, setReason] = useState("");
  return (
    <ChangeDialog
      title="Reopen"
      school={school}
      dirty={Boolean(reason.trim())}
      check={() => reasonProblem(reason)}
      send={() => reopenSchool(school.id, reason.trim())}
      onClose={onClose}
      confirmLabel="Reopen"
      doneText="School reopened"
    >
      {(errors, clear) => (
        <>
          <p className="text-[13px] text-muted-foreground">
            The school is judged by its dates at once: covered, it works again; otherwise it is read-only or
            switched off until it pays.
          </p>
          <ReasonField
            value={reason}
            error={errors.reason}
            onChange={(v) => {
              setReason(v);
              clear("reason");
            }}
          />
        </>
      )}
    </ChangeDialog>
  );
}

function DeleteDialog({ school, onClose }: { school: SchoolDetail; onClose: (saved?: SchoolDetail) => void }) {
  const [name, setName] = useState("");
  const matches = name.trim().replace(/\s+/g, " ").toLowerCase() === school.school_name.trim().replace(/\s+/g, " ").toLowerCase();
  return (
    <ChangeDialog
      title="Delete for good"
      school={school}
      dirty={Boolean(name.trim())}
      check={(): FieldErrors => (matches ? {} : { name: "Type the school's name exactly as shown." })}
      send={() => deleteSchool(school.id, name.trim())}
      onClose={onClose}
      confirmLabel="Delete for good"
      doneText="Deleting the school's data"
      destructive
    >
      {(errors, clear) => (
        <>
          <p className="text-[13px] text-muted-foreground">
            Every record and file of the school is deleted and can&apos;t be brought back, except from a backup.
            Its name and history stay in this console.
          </p>
          <Field label={`Type "${school.school_name}" to confirm`} required>
            <ErpInput
              value={name}
              maxLength={200}
              autoComplete="off"
              aria-invalid={errors.name ? true : undefined}
              onChange={(e) => {
                setName(e.target.value);
                clear("name");
              }}
            />
            <FieldError message={errors.name} />
          </Field>
        </>
      )}
    </ChangeDialog>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2 text-sm">
      <dt className="shrink-0 text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-right text-foreground">{children}</dd>
    </div>
  );
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-border bg-card">
      <h2 className="border-b border-border px-4 py-3 text-sm font-semibold text-foreground">{title}</h2>
      <div className="px-4 py-2">{children}</div>
    </section>
  );
}

export default function OperatorSchoolPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const [dialog, setDialog] = useState<Dialog>(null);
  // Deleting runs on the worker: after asking, look again until it is done.
  const [deleteAsked, setDeleteAsked] = useState(false);

  const { data: school, error, isLoading } = useQuery({
    queryKey: queryKeys.tenants.schools.detail(id),
    queryFn: () => getSchool(id),
    retry: (count, err) => !isNotFound(err) && count < 2,
    // While an export is being made or the data deleted, ask again until done.
    refetchInterval: (query) => {
      const data = query.state.data;
      if (deleteAsked && data && !data.deleted_at) return 2000;
      return exportPending(data?.exports ?? []) ? 5000 : false;
    },
  });

  const saved = (detail?: SchoolDetail) => {
    setDialog(null);
    if (detail) {
      queryClient.setQueryData(queryKeys.tenants.schools.detail(id), detail);
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.schools.all() });
    }
  };

  const run = useMutation({
    mutationFn: () => runSchoolNow(id),
    onSuccess: (detail) => {
      saved(detail);
      toast("Checked");
    },
  });

  const exportNow = useMutation({
    mutationFn: () => requestSchoolExport(id),
    onSuccess: (detail) => {
      saved(detail);
      toast("Export asked for");
    },
  });

  // The new tab is opened on the click, before the request, so the browser
  // counts it as the click's own window rather than a popup.
  const [opening, setOpening] = useState(false);
  const [openError, setOpenError] = useState<string | null>(null);
  async function openSchool(name: string) {
    setOpenError(null);
    setOpening(true);
    const win = window.open("", "_blank");
    try {
      const session = await openSupportSession(id);
      const url = supportStartUrl({ ...session, schoolName: name, accountId: id });
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      void queryClient.invalidateQueries({ queryKey: queryKeys.tenants.schools.detail(id) });
    } catch (err) {
      win?.close();
      setOpenError(formErrorFrom(err, "Couldn't open the school."));
    } finally {
      setOpening(false);
    }
  }

  const issue = useMutation({
    mutationFn: () => issueInvoiceNow(id),
    onSuccess: (detail) => {
      saved(detail);
      toast("Invoice issued");
    },
  });

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/operator/schools" listLabel="Schools" what="school" />;
  }
  if (isLoading || !school) {
    return (
      <div className="p-6 text-sm text-muted-foreground">
        {error ? formErrorFrom(error, "Couldn't load the school.") : "Loading…"}
      </div>
    );
  }

  const closed = school.state === "closed";
  const deleted = Boolean(school.deleted_at);
  const locked = closed || deleted;
  const lockedWhy = deleted ? "This school's data has been deleted." : "This school is closed.";
  const deletable = school.can_delete;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title={school.school_name}
        status={
          <span className="inline-flex items-center gap-1">
            <StatusPill tone={STATE_TONES[school.state]}>{school.state_label}</StatusPill>
            {school.held && <StatusPill tone="neutral">Held</StatusPill>}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={() => setDialog("plan")} disabled={deleted} title={deleted ? lockedWhy : undefined}>
              <Repeat className="size-3.5" aria-hidden="true" />
              Change plan
            </GhostButton>
            <GhostButton onClick={() => setDialog("state")} disabled={locked} title={locked ? lockedWhy : undefined}>
              <ToggleLeft className="size-3.5" aria-hidden="true" />
              Change state
            </GhostButton>
            <GhostButton onClick={() => setDialog("hold")} disabled={locked} title={locked ? lockedWhy : undefined}>
              {school.held ? <Play className="size-3.5" aria-hidden="true" /> : <Pause className="size-3.5" aria-hidden="true" />}
              {school.held ? "Release" : "Hold"}
            </GhostButton>
            <GhostButton
              onClick={() => setDialog("cover")}
              disabled={locked || !school.plan}
              title={locked ? lockedWhy : !school.plan ? "Give the school a plan first" : undefined}
            >
              <CalendarPlus className="size-3.5" aria-hidden="true" />
              {school.state === "trial" ? "Extend trial" : "Covered until"}
            </GhostButton>
            <PrimaryButton
              onClick={() => run.mutate()}
              disabled={run.isPending || locked || !school.plan}
              title={
                locked ? lockedWhy : !school.plan ? "A school with no plan is never checked" : "Run the hourly check for this school now"
              }
            >
              <PlayCircle className="size-3.5" aria-hidden="true" />
              {run.isPending ? "Checking…" : "Check now"}
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-auto">
        {run.error && (
          <p role="alert" className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(run.error, "Couldn't run the check.")}
          </p>
        )}
        <div className="grid gap-4 p-4 sm:p-6 lg:grid-cols-2">
          <Panel title="Account">
            <dl className="divide-y divide-border">
              <Row label="State">
                {school.state_label}
                {school.state_since && (
                  <span className="text-muted-foreground"> since {formatDateTime(school.state_since)}</span>
                )}
              </Row>
              {school.state_reason && <Row label="Reason">{school.state_reason}</Row>}
              <Row label="Covered until">{school.covered_until ? formatDate(school.covered_until) : "No end"}</Row>
              {school.delete_after && <Row label="Data deleted after">{formatDate(school.delete_after)}</Row>}
              <Row label="Signed up">{SIGNUP_LABELS[school.signed_up_via] ?? school.signed_up_via}</Row>
              <Row label="Since">{school.created_at ? formatDate(school.created_at) : ""}</Row>
              <Row label="Last sign-in">{school.last_active_at ? formatDateTime(school.last_active_at) : "Never"}</Row>
              <Row label="Support access">
                <span className="inline-flex flex-wrap items-center justify-end gap-2">
                  {school.support_until ? `On until ${formatDateTime(school.support_until)}` : "Off"}
                  <GhostButton
                    onClick={() => openSchool(school.school_name)}
                    disabled={opening || locked || !school.support_until}
                    title={
                      locked
                        ? lockedWhy
                        : !school.support_until
                          ? "The school hasn't turned support access on: ask one of its administrators to turn it on in Settings → Subscription."
                          : "Open the school read-only in a new tab. The visit is shown to the school."
                    }
                  >
                    <Eye className="size-3.5" aria-hidden="true" />
                    {opening ? "Opening…" : "Open school"}
                  </GhostButton>
                </span>
              </Row>
              {openError && (
                <p role="alert" className="py-2 text-sm text-destructive">
                  {openError}
                </p>
              )}
            </dl>
          </Panel>

          <Panel title="Plan and use">
            <dl className="divide-y divide-border">
              <Row label="Plan">{school.plan ? `${school.plan.name} (${school.plan.code})` : "No plan"}</Row>
              {school.next_plan && <Row label="From the next period">{school.next_plan.name}</Row>}
              <Row label="Active students">{usageText(school.usage.students, school.usage.max_students)}</Row>
              <Row label="Staff accounts">{usageText(school.usage.staff, school.usage.max_staff)}</Row>
              <Row label="Stored files (MB)">{usageText(school.usage.storage_mb, school.usage.max_storage_mb)}</Row>
              <Row label="Administrators">
                {school.admins.length === 0 ? (
                  <span className="text-muted-foreground">None</span>
                ) : (
                  <ul>
                    {school.admins.map((email) => (
                      <li key={email} className="truncate" title={email}>
                        {email}
                      </li>
                    ))}
                  </ul>
                )}
              </Row>
            </dl>
          </Panel>

          <section className="rounded-xl border border-border bg-card lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
              <h2 className="text-sm font-semibold text-foreground">Invoices</h2>
              {school.plan && (
                <GhostButton
                  onClick={() => issue.mutate()}
                  disabled={issue.isPending || locked || school.billing_problems.length > 0}
                  title={
                    locked
                      ? lockedWhy
                      : school.billing_problems.length > 0
                        ? "Billing isn't set up yet: see the note below."
                        : "Issue the next period's invoice now instead of waiting for the hourly run"
                  }
                >
                  <FilePlus2 className="size-3.5" aria-hidden="true" />
                  {issue.isPending ? "Issuing…" : "Issue invoice now"}
                </GhostButton>
              )}
            </div>
            <div className="px-4">
              {issue.error && (
                <p role="alert" className="pt-3 text-sm text-destructive">
                  {formErrorFrom(issue.error, "Couldn't issue the invoice.")}
                </p>
              )}
              {school.plan && school.billing_problems.length > 0 && (
                <div role="status" className="mt-3 rounded-md border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-sm text-amber-800 dark:text-amber-300">
                  <p className="flex items-center gap-2 font-medium">
                    <AlertTriangle className="size-4 shrink-0" aria-hidden="true" />
                    No invoices are issued until billing is set up in Settings:
                  </p>
                  <ul className="mt-1 list-disc pl-9">
                    {school.billing_problems.map((p) => (
                      <li key={p}>{p}</li>
                    ))}
                  </ul>
                </div>
              )}
              {school.plan ? (
                <InvoiceList
                  invoices={school.invoices}
                  fetchPdf={(invoice) => schoolInvoicePdf(id, invoice.id)}
                />
              ) : (
                <p className="py-3 text-sm text-muted-foreground">A school with no plan is never billed.</p>
              )}
            </div>
          </section>

          <section className="rounded-xl border border-border bg-card lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
              <h2 className="text-sm font-semibold text-foreground">Data and closing</h2>
              {!deleted && !deleteAsked && (
                <div className="flex flex-wrap items-center gap-2">
                  <GhostButton
                    onClick={() => exportNow.mutate()}
                    disabled={exportNow.isPending || exportPending(school.exports)}
                    title={exportPending(school.exports) ? "An export is being made" : "A zip of every table and file of the school"}
                  >
                    <Archive className="size-3.5" aria-hidden="true" />
                    Export
                  </GhostButton>
                  {closed ? (
                    <>
                      <GhostButton onClick={() => setDialog("reopen")}>Reopen</GhostButton>
                      <GhostButton
                        onClick={() => setDialog("delete")}
                        disabled={!deletable}
                        title={
                          deletable
                            ? "Delete every record and file of the school for good"
                            : school.delete_after
                              ? `Its data is kept until ${formatDate(school.delete_after)}.`
                              : undefined
                        }
                      >
                        Delete for good
                      </GhostButton>
                    </>
                  ) : (
                    <GhostButton
                      onClick={() => setDialog("close")}
                      disabled={school.is_billing_company}
                      title={school.is_billing_company ? "This is the billing company, which runs the server." : undefined}
                    >
                      Close school
                    </GhostButton>
                  )}
                </div>
              )}
            </div>
            <div className="px-4">
              {exportNow.error && (
                <p role="alert" className="pt-3 text-sm text-destructive">
                  {formErrorFrom(exportNow.error, "Couldn't ask for the export.")}
                </p>
              )}
              {deleted ? (
                <p className="py-3 text-sm text-muted-foreground">
                  This school&apos;s data was deleted {school.deleted_at ? formatDateTime(school.deleted_at) : ""}.
                </p>
              ) : (
                <>
                  {closed && school.delete_after && (
                    <p className="pt-3 text-sm text-muted-foreground">
                      {deleteAsked
                        ? "Deleting the school's data for good…"
                        : deletable
                        ? "Closed: its data can now be deleted for good."
                        : `Closed: its data is kept until ${formatDate(school.delete_after)}.`}
                    </p>
                  )}
                  <ExportList
                    exports={school.exports}
                    fetchFile={(exportId) => schoolExportFile(id, exportId)}
                    fileStem={school.school_name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "school"}
                  />
                </>
              )}
            </div>
          </section>

          <section className="rounded-xl border border-border bg-card lg:col-span-2">
            <h2 className="border-b border-border px-4 py-3 text-sm font-semibold text-foreground">History</h2>
            {school.events.length === 0 ? (
              <p className="px-4 py-3 text-sm text-muted-foreground">Nothing yet.</p>
            ) : (
              <ul className="divide-y divide-border">
                {school.events.map((e) => (
                  <li key={e.id} className="flex flex-wrap items-start justify-between gap-2 px-4 py-2.5">
                    <div className="min-w-0">
                      <p className="text-sm text-foreground">{e.body}</p>
                      <p className="text-xs text-muted-foreground">
                        {e.created_at ? formatDateTime(e.created_at) : ""}
                        {e.actor_name ? ` · ${e.actor_name}` : " · Automatic"}
                      </p>
                    </div>
                    {e.visible_to_school && <StatusPill tone="info">Shown to the school</StatusPill>}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>

      {dialog === "plan" && <PlanDialog school={school} onClose={saved} />}
      {dialog === "state" && <StateDialog school={school} onClose={saved} />}
      {dialog === "hold" && <HoldDialog school={school} onClose={saved} />}
      {dialog === "cover" && <CoverDialog school={school} onClose={saved} />}
      {dialog === "close" && <CloseDialog school={school} onClose={saved} />}
      {dialog === "reopen" && <ReopenDialog school={school} onClose={saved} />}
      {dialog === "delete" && (
        <DeleteDialog
          school={school}
          onClose={(detail) => {
            if (detail) setDeleteAsked(true);
            saved(detail);
          }}
        />
      )}
    </div>
  );
}
