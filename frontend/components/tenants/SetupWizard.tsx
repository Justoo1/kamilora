"use client";

/**
 * Set up your school (`/setup`, Phase 15c): what a new school needs before
 * its first day, one step at a time. Every step can be skipped, and
 * everything here can be done later from the School app; the wizard only
 * puts it in one place. Finishing or skipping it (`/tenants/my/setup/done`)
 * takes "Finish setting up" off the launcher.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, CheckCircle2, Plus, Trash2 } from "lucide-react";

import { ErpInput, ErpSelect, Field, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { PeriodPresetDialog } from "@/components/school/PeriodPresetDialog";
import { SetupPresetDialog } from "@/components/school/SetupPresetDialog";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { apiClient } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import {
  createAcademicYear,
  createClassesPerLevel,
  fetchAcademicYears,
  fetchClasses,
  fetchClosures,
  fetchGradeLevels,
  fetchPeriods,
  fetchProgrammes,
  type PresetPopulateResult,
  type SetupPresetKind,
} from "@/lib/school";
import { STAFF_ROLE_HELP, STAFF_ROLE_LABELS, finishSetup, inviteStaff, type StaffRole } from "@/lib/tenants";
import { toast } from "@/lib/toast";
import { resolveUploadUrl } from "@/lib/uploads";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

import {
  isBlankRow,
  staffBody,
  staffProblems,
  suggestYear,
  yearProblems,
  type StaffRow,
  type TermRow,
  type YearDraft,
} from "./setup-logic";

type Errors = Record<string, string>;

const STEPS = [
  { id: "school", label: "Your school" },
  { id: "year", label: "School year" },
  { id: "lists", label: "Levels and subjects" },
  { id: "classes", label: "Classes" },
  { id: "staff", label: "Staff" },
  { id: "done", label: "Finish" },
] as const;
type StepId = (typeof STEPS)[number]["id"];

/** Column lengths of the company fields this wizard edits. */
const COMPANY_LIMITS = { company_name: 200, phone: 32, email: 254, address_line1: 255, city: 100 };
const YEAR_NAME_MAX = 64;
const TERM_NAME_MAX = 64;
const LOGO_ACCEPT = "image/png,image/jpeg,image/webp,image/svg+xml";

type Company = {
  company_name: string;
  phone: string | null;
  email: string | null;
  address_line1: string | null;
  city: string | null;
  country: string | null;
  logo: string | null;
};

const COMPANY_KEY = ["company", "setup"] as const;

function FieldError({ id, message }: { id: string; message?: string }) {
  if (!message) return null;
  return (
    <p id={id} role="alert" className="text-xs text-destructive">
      {message}
    </p>
  );
}

function Banner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
      {message}
    </p>
  );
}

function StepFooter({
  onBack,
  onSkip,
  children,
}: {
  onBack?: () => void;
  onSkip?: () => void;
  children?: React.ReactNode;
}) {
  return (
    <div className="mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
      <div>{onBack && <GhostButton onClick={onBack}>Back</GhostButton>}</div>
      <div className="flex flex-wrap items-center gap-2">
        {onSkip && (
          <button type="button" onClick={onSkip} className="h-8 px-3 text-sm text-muted-foreground hover:text-foreground">
            Skip this step
          </button>
        )}
        {children}
      </div>
    </div>
  );
}

export function SetupWizard() {
  const { state, refreshUser } = useAuth();
  const router = useRouter();
  const [step, setStep] = useState<StepId>("school");
  const [skipOpen, setSkipOpen] = useState(false);
  const index = STEPS.findIndex((s) => s.id === step);
  const go = (offset: number) => setStep(STEPS[Math.min(Math.max(index + offset, 0), STEPS.length - 1)].id);

  const finish = useMutation({
    mutationFn: (skipped: boolean) => finishSetup(skipped),
    onSuccess: async (_data, skipped) => {
      await refreshUser();
      toast(skipped ? "Set-up skipped" : "Your school is set up");
      router.push("/apps");
    },
  });

  if (state.status !== "authenticated") return null;
  if (!state.user.is_admin) {
    return (
      <div className="mx-auto max-w-lg px-6 py-16 text-center">
        <h1 className="text-lg font-semibold">Setting up the school</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Only the school&apos;s administrators can set it up. Ask one of them to finish it.
        </p>
      </div>
    );
  }
  const alreadyDone = state.user.school?.setup_done ?? true;

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)] flex-col">
      <PageHeader
        title="Set up your school"
        actions={
          !alreadyDone && (
            <GhostButton onClick={() => setSkipOpen(true)} disabled={finish.isPending}>
              Skip set-up
            </GhostButton>
          )
        }
      />
      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col gap-8 px-6 py-8 md:flex-row">
        <nav aria-label="Set-up steps" className="md:w-52 md:shrink-0">
          <ol className="flex flex-wrap gap-1 md:flex-col">
            {STEPS.map((s, i) => (
              <li key={s.id}>
                <button
                  type="button"
                  onClick={() => setStep(s.id)}
                  aria-current={s.id === step ? "step" : undefined}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm",
                    s.id === step ? "bg-primary/10 font-medium text-foreground" : "text-muted-foreground hover:bg-muted/60",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-5 shrink-0 items-center justify-center rounded-full text-[11px]",
                      i < index ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
                    )}
                  >
                    {i < index ? <Check className="size-3" aria-hidden /> : i + 1}
                  </span>
                  {s.label}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <section className="min-w-0 flex-1">
          {step === "school" && <SchoolStep onNext={() => go(1)} />}
          {step === "year" && <YearStep onBack={() => go(-1)} onNext={() => go(1)} />}
          {step === "lists" && <ListsStep onBack={() => go(-1)} onNext={() => go(1)} />}
          {step === "classes" && <ClassesStep onBack={() => go(-1)} onNext={() => go(1)} onYear={() => setStep("year")} />}
          {step === "staff" && <StaffStep onBack={() => go(-1)} onNext={() => go(1)} />}
          {step === "done" && (
            <div>
              <h2 className="text-lg font-semibold">You&apos;re ready</h2>
              <p className="mt-2 max-w-prose text-sm text-muted-foreground">
                Everything here can be changed later in the School app: years and terms, grade levels, subjects,
                classes and staff. Next, add your students in School → Students, one at a time or from a spreadsheet.
              </p>
              <Banner message={finish.error ? formErrorFrom(finish.error, "Couldn't finish. Please try again.") : null} />
              <StepFooter onBack={() => go(-1)}>
                {alreadyDone ? (
                  <PrimaryButton onClick={() => router.push("/apps")}>Go to my apps</PrimaryButton>
                ) : (
                  <PrimaryButton onClick={() => finish.mutate(false)} disabled={finish.isPending}>
                    {finish.isPending ? "Finishing…" : "Finish set-up"}
                  </PrimaryButton>
                )}
              </StepFooter>
            </div>
          )}
        </section>
      </div>
      <ConfirmDialog
        open={skipOpen}
        title="Skip set-up?"
        message="Everything in these steps can be done later in the School app. The reminder to finish setting up goes away."
        confirmLabel="Skip set-up"
        pending={finish.isPending}
        error={finish.error ?? undefined}
        onConfirm={() => finish.mutate(true)}
        onCancel={() => setSkipOpen(false)}
      />
    </div>
  );
}

// ── Your school ───────────────────────────────────────────────────────────────

function SchoolStep({ onNext }: { onNext: () => void }) {
  const company = useQuery({ queryKey: COMPANY_KEY, queryFn: () => apiClient.get<Company>("/company/") });
  if (company.isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;
  if (company.error || !company.data) {
    return <Banner message={formErrorFrom(company.error, "Couldn't load the school's details.")} />;
  }
  // Fresh fields each time the saved details change.
  return <SchoolDetails key={company.dataUpdatedAt} initial={company.data} onNext={onNext} />;
}

function SchoolDetails({ initial, onNext }: { initial: Company; onNext: () => void }) {
  const queryClient = useQueryClient();
  const { reloadSettings } = useSettings();
  const [values, setValues] = useState(() => ({
    company_name: initial.company_name ?? "",
    phone: initial.phone ?? "",
    email: initial.email ?? "",
    address_line1: initial.address_line1 ?? "",
    city: initial.city ?? "",
  }));
  const [logo, setLogo] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(() => resolveUploadUrl(initial.logo));
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const dirty =
    logo !== null ||
    values.company_name !== (initial.company_name ?? "") ||
    values.phone !== (initial.phone ?? "") ||
    values.email !== (initial.email ?? "") ||
    values.address_line1 !== (initial.address_line1 ?? "") ||
    values.city !== (initial.city ?? "");
  const { guard, dialog } = useUnsavedChanges(dirty);

  const save = useMutation({
    mutationFn: () => {
      const form = new FormData();
      for (const [key, value] of Object.entries(values)) form.append(key, value.trim());
      if (logo) form.append("logo", logo);
      return apiClient.patchForm<Company>("/company/update", form);
    },
    onSuccess: async () => {
      setLogo(null);
      await queryClient.invalidateQueries({ queryKey: COMPANY_KEY });
      reloadSettings();
      toast("Saved");
      onNext();
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length ? null : formErrorFrom(err));
    },
  });

  const submit = () => {
    if (!dirty) return onNext();
    const problems: Errors = {};
    if (!values.company_name.trim()) problems.company_name = "School name is required.";
    if (values.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(values.email.trim())) {
      problems.email = "Enter an email address, like office@school.org.";
    }
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) save.mutate();
  };

  const input = (key: keyof typeof values, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <Field label={label} required={key === "company_name"}>
      <ErpInput
        value={values[key]}
        maxLength={COMPANY_LIMITS[key]}
        aria-invalid={errors[key] ? true : undefined}
        aria-describedby={errors[key] ? `setup-${key}-error` : undefined}
        onChange={(e) => {
          setValues((prev) => ({ ...prev, [key]: e.target.value }));
          setErrors((prev) => clearField(prev, key));
        }}
        {...props}
      />
      <FieldError id={`setup-${key}-error`} message={errors[key]} />
    </Field>
  );

  return (
    <div>
      <h2 className="text-lg font-semibold">Your school</h2>
      <p className="mt-1 text-sm text-muted-foreground">How the school appears on report cards, bills and its emails.</p>
      <div className="mt-6 grid gap-5 md:grid-cols-2">
        {formError && (
          <div className="md:col-span-2">
            <Banner message={formError} />
          </div>
        )}
        <div className="md:col-span-2">{input("company_name", "School name")}</div>
        {input("phone", "Phone", { type: "tel", autoComplete: "tel" })}
        {input("email", "Email", { type: "email", autoComplete: "email" })}
        {input("address_line1", "Address")}
        {input("city", "Town or city")}
        <Field label="Logo" help="PNG, JPEG, WebP or SVG. Shown on report cards, bills and the website.">
          <div className="flex items-center gap-3">
            {preview && (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={preview} alt="School logo" className="size-14 rounded-md border border-border object-contain" />
            )}
            <input
              type="file"
              accept={LOGO_ACCEPT}
              onChange={(e) => {
                const file = e.target.files?.[0] ?? null;
                setLogo(file);
                if (file) setPreview(URL.createObjectURL(file));
              }}
              className="text-sm"
            />
          </div>
          <FieldError id="setup-logo-error" message={errors.logo} />
        </Field>
      </div>
      <StepFooter onSkip={() => guard(onNext)}>
        <PrimaryButton onClick={submit} disabled={save.isPending}>
          {save.isPending ? "Saving…" : dirty ? "Save and continue" : "Continue"}
        </PrimaryButton>
      </StepFooter>
      {dialog}
    </div>
  );
}

// ── School year ───────────────────────────────────────────────────────────────

function YearStep({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const queryClient = useQueryClient();
  const { settings, formatDate } = useSettings();
  const years = useQuery({ queryKey: queryKeys.school.years(), queryFn: fetchAcademicYears });
  const company = useQuery({ queryKey: COMPANY_KEY, queryFn: () => apiClient.get<Company>("/company/") });
  const [draft, setDraft] = useState<YearDraft | null>(null);
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const suggestion = useMemo(
    () => (company.data ? suggestYear(todayIsoInZone(settings.timezone), company.data.country) : null),
    [company.data, settings.timezone],
  );
  const year = draft ?? suggestion;

  const save = useMutation({
    mutationFn: (y: YearDraft) =>
      createAcademicYear({
        name: y.name.trim(),
        start_date: y.start_date,
        end_date: y.end_date,
        is_current: true,
        terms: y.terms.map((t, i) => ({ name: t.name.trim(), sequence: i + 1, start_date: t.start_date, end_date: t.end_date })),
      }),
    onSuccess: async () => {
      setDraft(null);
      await queryClient.invalidateQueries({ queryKey: queryKeys.school.years() });
      toast("Saved");
      onNext();
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length ? null : formErrorFrom(err));
    },
  });
  const { guard, dialog } = useUnsavedChanges(draft !== null);

  if (years.isLoading || company.isLoading || !year) return <p className="text-sm text-muted-foreground">Loading…</p>;

  const existing = years.data ?? [];
  if (existing.length > 0) {
    return (
      <div>
        <h2 className="text-lg font-semibold">School year</h2>
        <p className="mt-1 text-sm text-muted-foreground">The school already has its years.</p>
        <ul className="mt-4 divide-y divide-border rounded-md border border-border">
          {existing.map((y) => (
            <li key={y.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-sm">
              <span className="truncate font-medium" title={y.name}>
                {y.name}
                {y.is_current && <span className="ml-2 text-xs font-normal text-muted-foreground">current</span>}
              </span>
              <span className="text-muted-foreground">
                {formatDate(y.start_date)} – {formatDate(y.end_date)} · {y.terms.length} {y.terms.length === 1 ? "term" : "terms"}
              </span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-sm">
          <Link href="/school/config/academic-years" className="text-primary hover:underline">
            Change years and terms
          </Link>
        </p>
        <StepFooter onBack={onBack}>
          <PrimaryButton onClick={onNext}>Continue</PrimaryButton>
        </StepFooter>
      </div>
    );
  }

  const change = (patch: Partial<YearDraft>, field?: string) => {
    setDraft({ ...year, ...patch });
    if (field) setErrors((prev) => clearField(prev, field));
  };
  const changeTerm = (i: number, patch: Partial<TermRow>, field: string) => {
    const terms = year.terms.map((t, j) => (j === i ? { ...t, ...patch } : t));
    change({ terms }, `terms.${i}.${field}`);
  };
  const submit = () => {
    const problems = yearProblems(year);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) save.mutate(year);
  };
  const dateInput = (value: string, onChange: (v: string) => void, errorKey: string, label: string) => (
    <Field label={label} required>
      <ErpInput
        type="date"
        value={value}
        aria-invalid={errors[errorKey] ? true : undefined}
        aria-describedby={errors[errorKey] ? `setup-${errorKey}-error` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      <FieldError id={`setup-${errorKey}-error`} message={errors[errorKey]} />
    </Field>
  );

  return (
    <div>
      <h2 className="text-lg font-semibold">School year</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        The year that is running and its terms. These dates are only a start: change them to your school&apos;s own.
      </p>
      <div className="mt-6 flex flex-col gap-5">
        <Banner message={formError} />
        <div className="grid gap-5 md:grid-cols-3">
          <Field label="Name" required>
            <ErpInput
              value={year.name}
              maxLength={YEAR_NAME_MAX}
              aria-invalid={errors.name ? true : undefined}
              onChange={(e) => change({ name: e.target.value }, "name")}
            />
            <FieldError id="setup-name-error" message={errors.name} />
          </Field>
          {dateInput(year.start_date, (v) => change({ start_date: v }, "start_date"), "start_date", "Starts")}
          {dateInput(year.end_date, (v) => change({ end_date: v }, "end_date"), "end_date", "Ends")}
        </div>
        <div>
          <h3 className="mb-2 text-sm font-semibold">Terms</h3>
          <FieldError id="setup-terms-error" message={errors.terms} />
          <div className="flex flex-col gap-3">
            {year.terms.map((term, i) => (
              <div key={i} className="grid items-start gap-3 rounded-md border border-border p-3 md:grid-cols-[1fr_1fr_1fr_auto]">
                <Field label="Term" required>
                  <ErpInput
                    value={term.name}
                    maxLength={TERM_NAME_MAX}
                    aria-invalid={errors[`terms.${i}.name`] ? true : undefined}
                    onChange={(e) => changeTerm(i, { name: e.target.value }, "name")}
                  />
                  <FieldError id={`setup-terms.${i}.name-error`} message={errors[`terms.${i}.name`]} />
                </Field>
                {dateInput(term.start_date, (v) => changeTerm(i, { start_date: v }, "start_date"), `terms.${i}.start_date`, "Starts")}
                {dateInput(term.end_date, (v) => changeTerm(i, { end_date: v }, "end_date"), `terms.${i}.end_date`, "Ends")}
                <button
                  type="button"
                  onClick={() => change({ terms: year.terms.filter((_, j) => j !== i) })}
                  aria-label={`Remove ${term.name || `term ${i + 1}`}`}
                  title="Remove this term"
                  className="mt-6 flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                >
                  <Trash2 className="size-4" aria-hidden />
                </button>
              </div>
            ))}
          </div>
          <button
            type="button"
            onClick={() => change({ terms: [...year.terms, { name: `Term ${year.terms.length + 1}`, start_date: "", end_date: "" }] }, "terms")}
            disabled={year.terms.length >= 6}
            title={year.terms.length >= 6 ? "Six terms at most" : undefined}
            className="mt-3 flex items-center gap-1.5 text-sm text-primary hover:underline disabled:text-muted-foreground disabled:no-underline"
          >
            <Plus className="size-4" aria-hidden /> Add a term
          </button>
        </div>
      </div>
      <StepFooter onBack={() => guard(onBack)} onSkip={() => guard(onNext)}>
        <PrimaryButton onClick={submit} disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save and continue"}
        </PrimaryButton>
      </StepFooter>
      {dialog}
    </div>
  );
}

// ── Levels, subjects, periods and holidays ────────────────────────────────────

function ListsStep({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState<SetupPresetKind | "periods" | null>(null);
  const levels = useQuery({ queryKey: queryKeys.school.gradeLevels(false), queryFn: () => fetchGradeLevels(false) });
  const programmes = useQuery({ queryKey: queryKeys.school.programmes.list(""), queryFn: () => fetchProgrammes() });
  const periods = useQuery({ queryKey: queryKeys.school.periods(), queryFn: fetchPeriods });
  const closures = useQuery({
    queryKey: queryKeys.school.closures.list({ when: "all", size: 1 }),
    queryFn: () => fetchClosures({ when: "all", size: 1 }),
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["school"] });
  };
  const count = (n: number | undefined, one: string, many: string) =>
    n === undefined ? "…" : n === 0 ? `No ${many} yet` : `${n} ${n === 1 ? one : many}`;

  const rows: { key: SetupPresetKind | "periods"; label: string; help: string; status: string; href: string }[] = [
    {
      key: "grade-levels",
      label: "Grade levels",
      help: "The years a child moves through: Class 1, JHS 2, Form 3.",
      status: count(levels.data?.length, "grade level", "grade levels"),
      href: "/school/config/grade-levels",
    },
    {
      key: "programmes",
      label: "Programmes and subjects",
      help: "The subjects taught, grouped into programmes.",
      status: count(programmes.data?.length, "programme", "programmes"),
      href: "/school/config/programmes",
    },
    {
      key: "periods",
      label: "The school day",
      help: "Lessons and breaks, for timetables and registers by lesson.",
      status: count(periods.data?.length, "period", "periods"),
      href: "/school/config/periods",
    },
    {
      key: "closures",
      label: "Holidays",
      help: "Public holidays and breaks: no registers or lessons on those days.",
      status: count(closures.data?.total, "closure", "closures"),
      href: "/school/config/closures",
    },
  ];

  return (
    <div>
      <h2 className="text-lg font-semibold">Levels and subjects</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        Ready-made lists to start from, ticked to fit what the school teaches. Add the ones that fit; change any of them
        later.
      </p>
      <ul className="mt-6 divide-y divide-border rounded-md border border-border">
        {rows.map((row) => (
          <li key={row.key} className="flex flex-wrap items-center gap-3 px-4 py-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm font-medium">{row.label}</p>
              <p className="text-xs text-muted-foreground">{row.help}</p>
            </div>
            <span className="text-xs text-muted-foreground">{row.status}</span>
            <GhostButton onClick={() => setOpen(row.key)}>Fill in for me</GhostButton>
            <Link href={row.href} className="text-sm text-primary hover:underline">
              Open
            </Link>
          </li>
        ))}
      </ul>
      <StepFooter onBack={onBack}>
        <PrimaryButton onClick={onNext}>Continue</PrimaryButton>
      </StepFooter>
      {(["grade-levels", "programmes", "closures"] as const).map((kind) => (
        <SetupPresetDialog
          key={kind}
          open={open === kind}
          onClose={() => setOpen(null)}
          kind={kind}
          title={
            kind === "grade-levels" ? "Fill in the grade levels" : kind === "programmes" ? "Fill in the programmes" : "Fill in the holidays"
          }
          onDone={refresh}
        />
      ))}
      <PeriodPresetDialog open={open === "periods"} onClose={() => setOpen(null)} />
    </div>
  );
}

// ── Classes ───────────────────────────────────────────────────────────────────

function ClassesStep({ onBack, onNext, onYear }: { onBack: () => void; onNext: () => void; onYear: () => void }) {
  const queryClient = useQueryClient();
  const years = useQuery({ queryKey: queryKeys.school.years(), queryFn: fetchAcademicYears });
  const year = years.data?.find((y) => y.is_current) ?? years.data?.[0];
  const levels = useQuery({ queryKey: queryKeys.school.gradeLevels(false), queryFn: () => fetchGradeLevels(false) });
  const classes = useQuery({
    queryKey: queryKeys.school.classes.list({ academic_year_id: year?.id, size: 1 }),
    queryFn: () => fetchClasses({ academic_year_id: year?.id, size: 1 }),
    enabled: Boolean(year),
  });
  const [result, setResult] = useState<PresetPopulateResult | null>(null);

  const make = useMutation({
    mutationFn: () => createClassesPerLevel(year!.id),
    onSuccess: async (data) => {
      setResult(data);
      await queryClient.invalidateQueries({ queryKey: queryKeys.school.classes.all() });
      if (data.created.length) toast(`${data.created.length} ${data.created.length === 1 ? "class" : "classes"} added`);
    },
  });

  if (years.isLoading || levels.isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>;

  const levelCount = levels.data?.length ?? 0;
  const disabledWhy = !year
    ? "Add a school year first."
    : levelCount === 0
      ? "Add grade levels first (Levels and subjects)."
      : undefined;

  return (
    <div>
      <h2 className="text-lg font-semibold">Classes</h2>
      {!year ? (
        <p className="mt-2 text-sm text-muted-foreground">
          Classes belong to a school year.{" "}
          <button type="button" onClick={onYear} className="text-primary hover:underline">
            Add the school year
          </button>{" "}
          first.
        </p>
      ) : (
        <p className="mt-1 text-sm text-muted-foreground">
          {year.name} has {classes.data?.total ?? "…"} {classes.data?.total === 1 ? "class" : "classes"}. One class per grade
          level is a start; split a level into streams (A, B) in the School app.
        </p>
      )}
      <div className="mt-6 flex flex-wrap items-center gap-3">
        <PrimaryButton onClick={() => make.mutate()} disabled={Boolean(disabledWhy) || make.isPending} title={disabledWhy}>
          {make.isPending ? "Adding…" : "Make a class for each grade level"}
        </PrimaryButton>
        {disabledWhy && <span className="text-xs text-muted-foreground">{disabledWhy}</span>}
        <Link href="/school/classes" className="text-sm text-primary hover:underline">
          Open Classes
        </Link>
      </div>
      <Banner message={make.error ? formErrorFrom(make.error) : null} />
      {result && (
        <div className="mt-4 rounded-md border border-border p-3 text-sm">
          {result.created.length > 0 ? (
            <p>
              <CheckCircle2 className="mr-1 inline size-4 text-emerald-500" aria-hidden />
              Added {result.created.join(", ")}.
            </p>
          ) : (
            <p className="text-muted-foreground">Nothing to add.</p>
          )}
          {result.skipped.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-xs text-muted-foreground">
              {result.skipped.map((s) => (
                <li key={s.label}>
                  {s.label}: {s.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <StepFooter onBack={onBack}>
        <PrimaryButton onClick={onNext}>Continue</PrimaryButton>
      </StepFooter>
    </div>
  );
}

// ── Staff ─────────────────────────────────────────────────────────────────────

let rowKey = 0;
const newRow = (): StaffRow => ({ key: ++rowKey, full_name: "", email: "", role: "teacher" });

function StaffStep({ onBack, onNext }: { onBack: () => void; onNext: () => void }) {
  const [rows, setRows] = useState<StaffRow[]>(() => [newRow(), newRow(), newRow()]);
  const [errors, setErrors] = useState<Errors>({});
  const [invited, setInvited] = useState<string[]>([]);
  const dirty = rows.some((row) => !isBlankRow(row));
  const { guard, dialog } = useUnsavedChanges(dirty);

  const send = useMutation({
    mutationFn: (sent: StaffRow[]) => inviteStaff(staffBody(sent)),
    onSuccess: (results, sent) => {
      const people = sent.filter((row) => !isBlankRow(row));
      const failed: Errors = {};
      const left: StaffRow[] = [];
      const done: string[] = [];
      results.forEach((result, i) => {
        const row = people[i];
        if (result.ok) done.push(`${row.full_name.trim()} (${STAFF_ROLE_LABELS[row.role]})`);
        else {
          left.push(row);
          failed[`${row.key}.email`] = result.message ?? "Couldn't invite this person.";
        }
      });
      setInvited((prev) => [...prev, ...done]);
      setRows(left.length ? left : [newRow()]);
      setErrors(failed);
      if (done.length) toast(`${done.length} ${done.length === 1 ? "invitation" : "invitations"} sent`);
    },
  });

  const change = (key: number, patch: Partial<StaffRow>, field: string) => {
    setRows((prev) => prev.map((row) => (row.key === key ? { ...row, ...patch } : row)));
    setErrors((prev) => clearField(prev, `${key}.${field}`));
  };
  const submit = () => {
    const problems = staffProblems(rows);
    setErrors(problems);
    if (Object.keys(problems).length === 0 && dirty) send.mutate(rows);
  };

  return (
    <div>
      <h2 className="text-lg font-semibold">Staff</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        Each person gets an email to choose a password. You can give them more or less access later in Settings → Users.
      </p>
      <ul className="mt-3 grid gap-1 text-xs text-muted-foreground sm:grid-cols-3">
        {(Object.keys(STAFF_ROLE_LABELS) as StaffRole[]).map((role) => (
          <li key={role}>
            <span className="font-medium text-foreground">{STAFF_ROLE_LABELS[role]}:</span> {STAFF_ROLE_HELP[role]}
          </li>
        ))}
      </ul>
      {invited.length > 0 && (
        <div role="status" className="mt-4 rounded-md border border-emerald-500/30 bg-emerald-500/5 p-3 text-sm">
          <p className="font-medium">Invited</p>
          <ul className="mt-1 list-disc pl-5 text-muted-foreground">
            {invited.map((name, i) => (
              <li key={i}>{name}</li>
            ))}
          </ul>
        </div>
      )}
      <Banner message={send.error ? formErrorFrom(send.error) : null} />
      <div className="mt-6 flex flex-col gap-3">
        {rows.map((row) => (
          <div key={row.key} className="grid items-start gap-3 md:grid-cols-[1fr_1fr_10rem_auto]">
            <Field label="Name">
              <ErpInput
                value={row.full_name}
                maxLength={200}
                aria-invalid={errors[`${row.key}.full_name`] ? true : undefined}
                onChange={(e) => change(row.key, { full_name: e.target.value }, "full_name")}
              />
              <FieldError id={`staff-${row.key}-name-error`} message={errors[`${row.key}.full_name`]} />
            </Field>
            <Field label="Email">
              <ErpInput
                type="email"
                value={row.email}
                maxLength={254}
                aria-invalid={errors[`${row.key}.email`] ? true : undefined}
                onChange={(e) => change(row.key, { email: e.target.value }, "email")}
              />
              <FieldError id={`staff-${row.key}-email-error`} message={errors[`${row.key}.email`]} />
            </Field>
            <Field label="Role">
              <ErpSelect value={row.role} onChange={(e) => change(row.key, { role: e.target.value as StaffRole }, "role")}>
                {(Object.keys(STAFF_ROLE_LABELS) as StaffRole[]).map((role) => (
                  <option key={role} value={role}>
                    {STAFF_ROLE_LABELS[role]}
                  </option>
                ))}
              </ErpSelect>
            </Field>
            <button
              type="button"
              onClick={() => setRows((prev) => (prev.length > 1 ? prev.filter((r) => r.key !== row.key) : [newRow()]))}
              aria-label="Remove this person"
              title="Remove this person"
              className="mt-6 flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              <Trash2 className="size-4" aria-hidden />
            </button>
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={() => setRows((prev) => [...prev, newRow()])}
        disabled={rows.length >= 50}
        title={rows.length >= 50 ? "Fifty people at a time" : undefined}
        className="mt-3 flex items-center gap-1.5 text-sm text-primary hover:underline disabled:text-muted-foreground disabled:no-underline"
      >
        <Plus className="size-4" aria-hidden /> Add another person
      </button>
      <StepFooter onBack={() => guard(onBack)} onSkip={() => guard(onNext)}>
        <GhostButton onClick={submit} disabled={!dirty || send.isPending} title={!dirty ? "Fill in a name and email first" : undefined}>
          {send.isPending ? "Sending…" : "Send invitations"}
        </GhostButton>
        <PrimaryButton onClick={() => guard(onNext)}>Continue</PrimaryButton>
      </StepFooter>
      {dialog}
    </div>
  );
}
