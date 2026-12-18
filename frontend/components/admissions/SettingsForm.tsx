"use client";

/**
 * Admissions → Application form: whether families can apply, for which
 * intake and grade levels, what the form says, which documents it asks for
 * and who in the office is told about each new application. Saved whole (PUT).
 *
 * Someone who can read but not configure sees the same screen with every
 * input disabled.
 */

import { useId, useRef, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, X } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  ErpTextarea,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import {
  ADMISSIONS_APP,
  ADM_LIMITS,
  DEFAULT_DECLARATION,
  fetchOptions,
  fetchSettings,
  saveSettings,
  setupFeeAccount,
  type AdmissionOptions,
  type AdmissionSettings,
  type AdmissionSettingsInput,
} from "@/lib/admissions";
import { MAX_AMOUNT as MAX_MONEY } from "@/lib/accounting";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

interface DocumentRow {
  /** Only for React: a row keeps it while it is moved. */
  row: string;
  /** The saved document's key; null for one added here. */
  key: string | null;
  label: string;
  required: boolean;
}

interface EmailRow {
  row: string;
  value: string;
}

export interface SettingsDraft {
  is_open: boolean;
  intake_label: string;
  academic_year_id: string;
  opens_on: string;
  closes_on: string;
  grade_level_ids: string[];
  instructions: string;
  declaration: string;
  documents: DocumentRow[];
  notify_emails: EmailRow[];
  /** Blank: no application fee. */
  application_fee: string;
  fee_income_account_id: string;
  fee_before_review: boolean;
}

export function draftFrom(settings: AdmissionSettings): SettingsDraft {
  return {
    is_open: settings.is_open,
    intake_label: settings.intake_label ?? "",
    academic_year_id: settings.academic_year?.id ?? "",
    opens_on: settings.opens_on ?? "",
    closes_on: settings.closes_on ?? "",
    grade_level_ids: settings.grade_levels.map((level) => level.id),
    instructions: settings.instructions ?? "",
    declaration: settings.declaration ?? "",
    documents: settings.documents.map((d) => ({ row: `saved-${d.key}`, key: d.key, label: d.label, required: d.required })),
    notify_emails: settings.notify_emails.map((value, i) => ({ row: `saved-${i}`, value })),
    application_fee: settings.application_fee ? settings.application_fee.toFixed(2) : "",
    fee_income_account_id: settings.fee_income_account?.id ?? "",
    fee_before_review: settings.fee_before_review,
  };
}

const blank = (value: string): string | null => value.trim() || null;
/** A name as the server compares it: trimmed, single spaces. */
const tidy = (value: string): string => value.trim().replace(/\s+/g, " ");

/** What is sent: trimmed, an empty text as null, an empty address row left out. */
export function settingsBody(draft: SettingsDraft): AdmissionSettingsInput {
  return {
    is_open: draft.is_open,
    intake_label: blank(draft.intake_label),
    academic_year_id: draft.academic_year_id || null,
    opens_on: draft.opens_on || null,
    closes_on: draft.closes_on || null,
    grade_level_ids: draft.grade_level_ids,
    instructions: blank(draft.instructions),
    declaration: blank(draft.declaration),
    documents: draft.documents.map((d) => ({
      ...(d.key ? { key: d.key } : {}),
      label: tidy(d.label),
      required: d.required,
    })),
    notify_emails: draft.notify_emails.map((e) => e.value.trim()).filter(Boolean),
    // Blank or 0 is no fee; anything else is sent as typed (so a mistyped
    // amount still counts as a change and is refused with a message).
    application_fee: !draft.application_fee.trim() || Number(draft.application_fee) === 0 ? null : draft.application_fee.trim(),
    fee_income_account_id: draft.fee_income_account_id || null,
    fee_before_review: draft.fee_before_review,
  };
}

/** Every problem the server would refuse, keyed as the server keys them
 *  (a document's name as `documents.<n>.label`, an address as `notify_emails.<n>`). */
export function settingsProblems(draft: SettingsDraft, hasGradeLevels: boolean): FieldErrors {
  const errors: FieldErrors = {};
  if (draft.is_open && !hasGradeLevels) {
    errors.is_open = "Add grade levels in School before opening applications: there is nothing to apply for yet.";
  }
  if (draft.opens_on && draft.closes_on && draft.closes_on < draft.opens_on) {
    errors.closes_on = "Closing date must be on or after Opening date.";
  }

  const names = new Set<string>();
  draft.documents.forEach((d, i) => {
    const label = tidy(d.label);
    if (!label) {
      errors[`documents.${i}.label`] = "Document name is required.";
      return;
    }
    if (names.has(label.toLowerCase())) {
      errors[`documents.${i}.label`] = `'${label}' is asked for twice. Each document needs its own name.`;
    }
    names.add(label.toLowerCase());
  });

  const fee = draft.application_fee.trim();
  if (fee) {
    const amount = Number(fee);
    if (Number.isNaN(amount) || !/^-?\d+(\.\d+)?$/.test(fee)) {
      errors.application_fee = "Application fee must be an amount, such as 150.00.";
    } else if (amount < 0) {
      errors.application_fee = "Application fee can't be negative.";
    } else if (!/^\d+(\.\d{1,2})?$/.test(fee)) {
      errors.application_fee = "Application fee can have at most 2 decimal places.";
    } else if (amount > MAX_MONEY) {
      errors.application_fee = `Application fee can be at most ${MAX_MONEY.toLocaleString("en-US")}.`;
    }
    // Asked for even while the fee itself is wrong, so every problem shows at
    // once; a zero or negative fee is no fee and needs no account.
    if (!(amount <= 0) && !draft.fee_income_account_id) {
      errors.fee_income_account_id = "Income account is required when there is an application fee.";
    }
  }

  const addresses = new Set<string>();
  draft.notify_emails.forEach((e, i) => {
    const value = e.value.trim();
    if (!value) return;
    if (!EMAIL.test(value)) {
      errors[`notify_emails.${i}`] = "Enter an email address, such as office@example.org.";
    } else if (addresses.has(value.toLowerCase())) {
      errors[`notify_emails.${i}`] = `${value} is listed twice.`;
    }
    addresses.add(value.toLowerCase());
  });
  return errors;
}

function FieldError({ message, id }: { message?: string; id?: string }) {
  return message ? (
    <p id={id} role="alert" className="mt-1 text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

const iconButton =
  "flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-40 disabled:hover:bg-transparent";

function SettingsLoader() {
  const settings = useQuery({ queryKey: queryKeys.admissions.settings(), queryFn: fetchSettings, staleTime: 0 });
  const options = useQuery({ queryKey: queryKeys.admissions.options(), queryFn: fetchOptions });
  const error = (!settings.data && settings.error) || (!options.data && options.error);
  if (error) {
    return (
      <div role="alert" className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the application form's settings.")}
      </div>
    );
  }
  if (!settings.data || !options.data) {
    return (
      <div className="p-6" aria-busy="true">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <SettingsFields initial={settings.data} options={options.data} />;
}

function StatusPanel({ settings }: { settings: AdmissionSettings }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    if (!settings.apply_url) return;
    try {
      await navigator.clipboard.writeText(settings.apply_url);
      setCopied(true);
      toast("Link copied");
    } catch {
      toast("Couldn't copy the link. Select it and copy it yourself.", "error");
    }
  };
  return (
    <section
      aria-label="Where applications stand"
      className="mx-6 mt-6 rounded-lg border border-border bg-muted/30 px-4 py-3 lg:ml-[12%] xl:ml-[16%]"
    >
      <p className="flex flex-wrap items-center gap-2 text-sm font-semibold text-foreground">
        <span
          aria-hidden="true"
          className={`size-2 rounded-full ${settings.accepting ? "bg-emerald-500" : "bg-muted-foreground/50"}`}
        />
        {settings.accepting ? "Applications are open" : "Applications are closed"}
      </p>
      {!settings.accepting && settings.not_accepting_reason && (
        <p className="mt-1 text-[13px] text-muted-foreground">{settings.not_accepting_reason}</p>
      )}
      {settings.apply_url ? (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
          <span className="text-muted-foreground">Families apply at</span>
          <a
            href={settings.apply_url}
            target="_blank"
            rel="noopener noreferrer"
            title={settings.apply_url}
            className="min-w-0 max-w-full truncate text-primary hover:underline"
          >
            {settings.apply_url}
          </a>
          <button
            type="button"
            onClick={copy}
            className="rounded-md bg-muted px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/70"
          >
            {copied ? "Copied" : "Copy link"}
          </button>
        </div>
      ) : (
        <p className="mt-2 text-[13px] text-muted-foreground">
          The form appears at /apply on your website once the site is switched on.{" "}
          <Link href="/website" className="text-primary hover:underline">
            Open Website
          </Link>
        </p>
      )}
    </section>
  );
}

function SettingsFields({ initial, options }: { initial: AdmissionSettings; options: AdmissionOptions }) {
  const queryClient = useQueryClient();
  const uid = useId();
  const { settings: appSettings } = useSettings();
  const readOnly = !useAppPermissions(ADMISSIONS_APP).has("configure");
  const nextRow = useRef(0);
  const newRow = () => `new-${(nextRow.current += 1)}`;

  const [current, setCurrent] = useState(initial);
  const [saved, setSaved] = useState<SettingsDraft>(() => draftFrom(initial));
  const [draft, setDraft] = useState<SettingsDraft>(() => draftFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  /** The account "Use 4180" just made, until the options are fetched again. */
  const [addedAccount, setAddedAccount] = useState<{ id: string; name: string } | null>(null);

  const dirty = JSON.stringify(settingsBody(draft)) !== JSON.stringify(settingsBody(saved));
  const hasGradeLevels = options.grade_levels.length > 0;

  const mutation = useMutation({
    mutationFn: (body: AdmissionSettingsInput) => saveSettings(body),
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      queryClient.setQueryData(queryKeys.admissions.settings(), next);
      setCurrent(next);
      setSaved(draftFrom(next));
      setDraft(draftFrom(next));
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the application form's settings."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const feeAccount = useMutation({
    mutationFn: setupFeeAccount,
    onSuccess: (account) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.admissions.options() });
      setAddedAccount(account);
      set("fee_income_account_id", account.id);
      toast(`${account.name} ready: save to use it`);
    },
    onError: (err) => setFormError(formErrorFrom(err, "Couldn't set up the income account.")),
  });

  const clear = (...fields: string[]) => {
    setErrors((prev) => fields.reduce((next, field) => clearField(next, field), prev));
    setFormError(null);
  };
  /** Drops every message of a list (the rows may have moved under them). */
  const clearList = (list: "documents" | "notify_emails") => {
    setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([key]) => key !== list && !key.startsWith(`${list}.`))));
    setFormError(null);
  };
  const set = <K extends keyof SettingsDraft>(field: K, value: SettingsDraft[K], ...also: string[]) => {
    setDraft((prev) => ({ ...prev, [field]: value }));
    clear(field, ...also);
  };

  const setDocuments = (change: (rows: DocumentRow[]) => DocumentRow[]) => {
    setDraft((prev) => ({ ...prev, documents: change(prev.documents) }));
    clearList("documents");
  };
  const moveDocument = (index: number, by: -1 | 1) =>
    setDocuments((rows) => {
      const to = index + by;
      if (to < 0 || to >= rows.length) return rows;
      const next = [...rows];
      [next[index], next[to]] = [next[to], next[index]];
      return next;
    });
  const setEmails = (change: (rows: EmailRow[]) => EmailRow[]) => {
    setDraft((prev) => ({ ...prev, notify_emails: change(prev.notify_emails) }));
    clearList("notify_emails");
  };

  const toggleLevel = (id: string, on: boolean) =>
    set(
      "grade_level_ids",
      // Kept in the school's own order, whatever order they were ticked in.
      options.grade_levels
        .map((level) => level.id)
        .filter((levelId) => (levelId === id ? on : draft.grade_level_ids.includes(levelId))),
    );

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly || !dirty || mutation.isPending) return;
    const problems = settingsProblems(draft, hasGradeLevels);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length > 0) return;
    mutation.mutate(settingsBody(draft));
  };

  const discard = () =>
    guard(() => {
      setDraft(saved);
      setErrors({});
      setFormError(null);
    });

  const today = todayIsoInZone(appSettings.timezone);
  const closingPassed = Boolean(draft.closes_on) && draft.closes_on < today && !errors.closes_on;

  const yearOptions = [
    { value: "", label: "—" },
    ...options.academic_years.map((year) => ({ value: year.id, label: year.name })),
  ];
  if (current.academic_year && !options.academic_years.some((year) => year.id === current.academic_year?.id)) {
    yearOptions.push({ value: current.academic_year.id, label: current.academic_year.name });
  }

  const incomeOptions = [
    { value: "", label: "—" },
    ...options.income_accounts.map((a) => ({ value: a.id, label: a.name })),
  ];
  for (const extra of [current.fee_income_account, addedAccount]) {
    if (extra && !incomeOptions.some((o) => o.value === extra.id)) incomeOptions.push({ value: extra.id, label: extra.name });
  }
  const hasFee = Number(draft.application_fee) > 0;

  const documentsFull = draft.documents.length >= ADM_LIMITS.documentKinds;
  const emailsFull = draft.notify_emails.length >= ADM_LIMITS.notifyEmails;
  const yearId = `${uid}-year`;

  return (
    <form onSubmit={submit} noValidate className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "School", href: "/school" }]}
        title="Application form"
        actions={
          readOnly ? undefined : (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton onClick={discard} disabled={!dirty} title={!dirty ? "Nothing has changed yet" : undefined}>
                Discard
              </GhostButton>
              <PrimaryButton
                type="submit"
                disabled={mutation.isPending || !dirty}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
            </div>
          )
        }
      />

      <div className="min-h-0 flex-1 overflow-y-auto">
        {formError && (
          <div
            role="alert"
            className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          >
            {formError}
          </div>
        )}
        {readOnly && (
          <p className="mx-6 mt-6 rounded-lg border border-border bg-muted/30 px-4 py-3 text-[13px] text-muted-foreground lg:ml-[12%] xl:ml-[16%]">
            You can see these settings but not change them. An Admissions Manager or an administrator can.
          </p>
        )}

        <StatusPanel settings={current} />

        <FormSection heading="Taking applications" columns={2}>
          <div className="md:col-span-2">
            <CheckField
              label="Take applications"
              help="While this is on, and between the dates below, families can apply on your website."
              checked={draft.is_open}
              disabled={readOnly}
              onChange={(on) => set("is_open", on)}
            />
            <FieldError message={errors.is_open} />
          </div>
          <Field label="Intake" help="What families are applying for, in your words: 2027/28 academic year.">
            <ErpInput
              value={draft.intake_label}
              maxLength={ADM_LIMITS.intake}
              disabled={readOnly}
              aria-invalid={errors.intake_label ? true : undefined}
              onChange={(e) => set("intake_label", e.target.value)}
            />
            <FieldError message={errors.intake_label} />
          </Field>
          <Field label="Academic year" htmlFor={yearId} help="Classes of this year are offered when a child is enrolled.">
            <SearchableSelect
              id={yearId}
              value={draft.academic_year_id}
              onChange={(value) => set("academic_year_id", value)}
              options={yearOptions}
              placeholder="—"
              searchPlaceholder="Search academic years…"
              disabled={readOnly}
            />
            <FieldError message={errors.academic_year_id} />
          </Field>
          <Field label="Opens on" help="Empty: open as soon as applications are switched on.">
            <ErpInput
              type="date"
              value={draft.opens_on}
              max={draft.closes_on || undefined}
              disabled={readOnly}
              aria-invalid={errors.opens_on ? true : undefined}
              onChange={(e) => set("opens_on", e.target.value, "closes_on")}
            />
            <FieldError message={errors.opens_on} />
          </Field>
          <Field label="Closes on" help="The last day families can apply. Empty: no closing date.">
            <ErpInput
              type="date"
              value={draft.closes_on}
              min={draft.opens_on || undefined}
              disabled={readOnly}
              aria-invalid={errors.closes_on ? true : undefined}
              onChange={(e) => set("closes_on", e.target.value)}
            />
            <FieldError message={errors.closes_on} />
            {closingPassed && (
              <p role="status" className="mt-1 text-xs text-amber-700 dark:text-amber-300">
                This date has passed, so the form is closed to families.
              </p>
            )}
          </Field>
        </FormSection>

        <FormSection heading="Application fee" columns={2}>
          <p className="text-[13px] text-muted-foreground md:col-span-2">
            Charged on applications sent from the website; families pay it online from their status page.
            Applications the office enters are not charged.
            {!current.online_payments_ready && (
              <>
                {" "}
                Online payments aren&apos;t set up yet, so families can&apos;t pay it until they are (
                <Link href="/fees/config/online" className="text-primary hover:underline">
                  Fees → Online payments
                </Link>
                ).
              </>
            )}
          </p>
          <Field label="Application fee" help="Blank or 0: no fee.">
            <ErpInput
              inputMode="decimal"
              className="w-40"
              value={draft.application_fee}
              disabled={readOnly}
              aria-invalid={errors.application_fee ? true : undefined}
              onChange={(e) => set("application_fee", e.target.value, "fee_income_account_id")}
            />
            <FieldError message={errors.application_fee} />
          </Field>
          <Field label="Income account" htmlFor={`${uid}-fee-account`} required={hasFee}>
            <SearchableSelect
              id={`${uid}-fee-account`}
              value={draft.fee_income_account_id}
              onChange={(value) => set("fee_income_account_id", value)}
              options={incomeOptions}
              placeholder="—"
              searchPlaceholder="Search accounts…"
              disabled={readOnly}
            />
            <FieldError message={errors.fee_income_account_id} />
            {!readOnly && !draft.fee_income_account_id && (
              <button
                type="button"
                onClick={() => feeAccount.mutate()}
                disabled={feeAccount.isPending}
                className="mt-1 self-start text-xs text-primary hover:underline disabled:opacity-50"
              >
                {feeAccount.isPending ? "Setting up…" : "Use 4180 Application fees (added if missing)"}
              </button>
            )}
          </Field>
          <div className="md:col-span-2">
            <CheckField
              label="Review only paid applications"
              help="An application with its fee unpaid can't be moved to Under review, Offered or Waitlisted until it is paid or waived."
              checked={draft.fee_before_review}
              disabled={readOnly || !hasFee}
              onChange={(on) => set("fee_before_review", on)}
            />
          </div>
        </FormSection>

        <FormSection heading="Grade levels" columns={1}>
          {hasGradeLevels ? (
            <div role="group" aria-label="Grade levels families can apply for" className="flex flex-col gap-3">
              <p className="text-[13px] text-muted-foreground">
                Tick the grade levels families can apply for. With none ticked, every grade level is offered.
              </p>
              <div className="flex flex-wrap gap-x-6 gap-y-2">
                {options.grade_levels.map((level) => (
                  <CheckField
                    key={level.id}
                    label={level.name}
                    checked={draft.grade_level_ids.includes(level.id)}
                    disabled={readOnly}
                    onChange={(on) => toggleLevel(level.id, on)}
                  />
                ))}
              </div>
              {draft.grade_level_ids.length === 0 && (
                <p className="text-[13px] font-medium text-foreground">Every grade level</p>
              )}
              <FieldError message={errors.grade_level_ids} />
            </div>
          ) : (
            <div>
              <p className="text-[13px] text-muted-foreground">
                The school has no grade levels yet, so there is nothing to apply for. Applications can&apos;t be
                opened until there is at least one.{" "}
                <Link href="/school/config/grade-levels" className="text-primary hover:underline">
                  Add grade levels
                </Link>
              </p>
              <FieldError message={errors.grade_level_ids} />
            </div>
          )}
        </FormSection>

        <FormSection heading="What the form says" columns={1}>
          <Field label="Instructions" help="Shown to families above the form. Optional.">
            <ErpTextarea
              rows={5}
              value={draft.instructions}
              maxLength={ADM_LIMITS.instructions}
              disabled={readOnly}
              aria-invalid={errors.instructions ? true : undefined}
              onChange={(e) => set("instructions", e.target.value)}
            />
            <FieldError message={errors.instructions} />
          </Field>
          <Field
            label="Declaration"
            help={`What the person applying agrees to before sending. Left empty, the form says: ${DEFAULT_DECLARATION}`}
          >
            <ErpTextarea
              rows={4}
              value={draft.declaration}
              maxLength={ADM_LIMITS.declaration}
              placeholder={DEFAULT_DECLARATION}
              disabled={readOnly}
              aria-invalid={errors.declaration ? true : undefined}
              onChange={(e) => set("declaration", e.target.value)}
            />
            <FieldError message={errors.declaration} />
          </Field>
        </FormSection>

        <FormSection heading="Documents asked for" columns={1}>
          <div role="group" aria-label="Documents asked for" className="flex flex-col gap-3">
            <p className="text-[13px] text-muted-foreground">
              Files families attach to the application, such as a birth certificate: a picture or a PDF each. Up to{" "}
              {ADM_LIMITS.documentKinds}. A required one must be attached before the form can be sent.
            </p>
            {draft.documents.length === 0 && <p className="text-[13px] text-foreground">No documents are asked for.</p>}
            <ol className="flex flex-col gap-3">
              {draft.documents.map((doc, i) => {
                const error = errors[`documents.${i}.label`];
                const n = i + 1;
                return (
                  <li key={doc.row}>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                      <ErpInput
                        aria-label={`Document ${n} name`}
                        className="min-w-0 flex-1 basis-56"
                        value={doc.label}
                        maxLength={ADM_LIMITS.docLabel}
                        placeholder="Birth certificate"
                        disabled={readOnly}
                        aria-invalid={error ? true : undefined}
                        aria-describedby={error ? `${uid}-doc-${doc.row}-error` : undefined}
                        onChange={(e) =>
                          setDocuments((rows) => rows.map((r) => (r.row === doc.row ? { ...r, label: e.target.value } : r)))
                        }
                      />
                      <label className="flex items-center gap-2 text-[13px] text-foreground">
                        <input
                          type="checkbox"
                          aria-label={`Document ${n} is required`}
                          className="size-4 shrink-0 rounded-[3px] accent-[hsl(var(--foreground))]"
                          checked={doc.required}
                          disabled={readOnly}
                          onChange={(e) =>
                            setDocuments((rows) =>
                              rows.map((r) => (r.row === doc.row ? { ...r, required: e.target.checked } : r)),
                            )
                          }
                        />
                        Required
                      </label>
                      {!readOnly && (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            className={iconButton}
                            aria-label={`Move document ${n} up`}
                            title={i === 0 ? "Already first" : "Move up"}
                            disabled={i === 0}
                            onClick={() => moveDocument(i, -1)}
                          >
                            <ArrowUp className="size-4" />
                          </button>
                          <button
                            type="button"
                            className={iconButton}
                            aria-label={`Move document ${n} down`}
                            title={i === draft.documents.length - 1 ? "Already last" : "Move down"}
                            disabled={i === draft.documents.length - 1}
                            onClick={() => moveDocument(i, 1)}
                          >
                            <ArrowDown className="size-4" />
                          </button>
                          <button
                            type="button"
                            className={iconButton}
                            aria-label={`Remove document ${n}`}
                            title="Remove"
                            onClick={() => setDocuments((rows) => rows.filter((r) => r.row !== doc.row))}
                          >
                            <X className="size-4" />
                          </button>
                        </div>
                      )}
                    </div>
                    <FieldError id={`${uid}-doc-${doc.row}-error`} message={error} />
                  </li>
                );
              })}
            </ol>
            <FieldError message={errors.documents} />
            {!readOnly && (
              <div>
                <GhostButton
                  disabled={documentsFull}
                  title={documentsFull ? `The form can ask for up to ${ADM_LIMITS.documentKinds} documents` : undefined}
                  onClick={() =>
                    setDocuments((rows) => [...rows, { row: newRow(), key: null, label: "", required: false }])
                  }
                >
                  Add a document
                </GhostButton>
              </div>
            )}
          </div>
        </FormSection>

        <FormSection heading="Who is told" columns={1}>
          <div role="group" aria-label="Tell these addresses about each new application" className="flex flex-col gap-3">
            <p className="text-[13px] text-foreground">Tell these addresses about each new application</p>
            <p className="text-[13px] text-muted-foreground">
              Up to {ADM_LIMITS.notifyEmails}{" "}addresses. These emails are sent only while &quot;New applications to the
              office&quot; is switched on in Settings, Technical,{" "}
              <Link href="/settings/technical/email" className="text-primary hover:underline">
                Email configuration
              </Link>
              .
            </p>
            {draft.notify_emails.length === 0 && <p className="text-[13px] text-foreground">Nobody is told.</p>}
            <ul className="flex flex-col gap-3">
              {draft.notify_emails.map((email, i) => {
                const error = errors[`notify_emails.${i}`];
                return (
                  <li key={email.row}>
                    <div className="flex items-center gap-2">
                      <ErpInput
                        type="email"
                        inputMode="email"
                        autoComplete="off"
                        aria-label={`Address ${i + 1}`}
                        className="min-w-0 max-w-md flex-1"
                        value={email.value}
                        maxLength={ADM_LIMITS.email}
                        placeholder="admissions@example.org"
                        disabled={readOnly}
                        aria-invalid={error ? true : undefined}
                        aria-describedby={error ? `${uid}-email-${email.row}-error` : undefined}
                        onChange={(e) =>
                          setEmails((rows) => rows.map((r) => (r.row === email.row ? { ...r, value: e.target.value } : r)))
                        }
                      />
                      {!readOnly && (
                        <button
                          type="button"
                          className={iconButton}
                          aria-label={`Remove address ${i + 1}`}
                          title="Remove"
                          onClick={() => setEmails((rows) => rows.filter((r) => r.row !== email.row))}
                        >
                          <X className="size-4" />
                        </button>
                      )}
                    </div>
                    <FieldError id={`${uid}-email-${email.row}-error`} message={error} />
                  </li>
                );
              })}
            </ul>
            <FieldError message={errors.notify_emails} />
            {!readOnly && (
              <div>
                <GhostButton
                  disabled={emailsFull}
                  title={emailsFull ? `Up to ${ADM_LIMITS.notifyEmails} addresses can be told` : undefined}
                  onClick={() => setEmails((rows) => [...rows, { row: newRow(), value: "" }])}
                >
                  Add an address
                </GhostButton>
              </div>
            )}
          </div>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function SettingsForm() {
  return (
    <PermissionGate appId={ADMISSIONS_APP} action="read" fallback={<AccessDenied />}>
      <SettingsLoader />
    </PermissionGate>
  );
}
