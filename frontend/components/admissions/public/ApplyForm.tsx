"use client";

/**
 * The application form on a school's public site, in steps: the child, the
 * parents or guardians, the documents the school asks for (left out when it
 * asks for none), then a summary with the declaration.
 *
 * Like the site's other forms it carries the token the page was served with,
 * a field people never see and, when the deployment has one, Cloudflare's
 * visitor check. It runs without the app's providers: plain `fetch` (inside
 * `sendPublicApplication`) and the site's own `ws-*` classes.
 */

import { useEffect, useId, useRef, useState } from "react";

import {
  ADM_LIMITS,
  DOCUMENT_ACCEPT,
  GENDER_LABELS,
  RELATIONSHIPS,
  RELATIONSHIP_LABELS,
  documentProblem,
  sendPublicApplication,
  type Gender,
  type PublicApplyResult,
  type PublicInfo,
  type Relationship,
} from "@/lib/admissions";
import { siteDate } from "@/lib/website-site";

import {
  buildBody,
  earliestBirthDate,
  emptyGuardian,
  emptyValues,
  hasInput,
  stepFields,
  stepOfField,
  stepProblems,
  stepsFor,
  type ApplyValues,
  type GuardianValues,
  type Problems,
  type StepId,
} from "./apply-logic";

// `window.turnstile` is typed where the site's other form declares it
// (components/website/blocks/SiteForm.tsx).
const TURNSTILE_SRC = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

function loadTurnstile(): Promise<NonNullable<Window["turnstile"]>> {
  return new Promise((resolve, reject) => {
    if (window.turnstile) return resolve(window.turnstile);
    let script = document.querySelector<HTMLScriptElement>(`script[src="${TURNSTILE_SRC}"]`);
    if (!script) {
      script = document.createElement("script");
      script.src = TURNSTILE_SRC;
      script.async = true;
      document.head.appendChild(script);
    }
    script.addEventListener("load", () => (window.turnstile ? resolve(window.turnstile) : reject(new Error("unavailable"))));
    script.addEventListener("error", () => reject(new Error("unavailable")));
  });
}

type ChildTextKey = "first_name" | "middle_name" | "last_name" | "previous_school" | "address" | "city" | "medical_notes";
type GuardianTextKey = Exclude<keyof GuardianValues, "relationship">;

const describedBy = (id: string, error?: string, help?: unknown) =>
  [error ? `${id}-error` : null, help ? `${id}-help` : null].filter(Boolean).join(" ") || undefined;

/** A label, its control, the hint and the problem, in that order. */
function FieldShell({
  id,
  label,
  required,
  help,
  error,
  children,
}: {
  id: string;
  label: string;
  required?: boolean;
  help?: React.ReactNode;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="ws-field">
      <label htmlFor={id}>
        {label}
        {required && <span aria-hidden="true"> *</span>}
      </label>
      {children}
      {help && (
        <p className="ws-help" id={`${id}-help`}>
          {help}
        </p>
      )}
      {error && (
        <p className="ws-error" id={`${id}-error`}>
          {error}
        </p>
      )}
    </div>
  );
}

/** The application fee, told before sending (the status page takes it). */
function feeNotice(amount: number, currency: string, online: boolean): string {
  const shown = `${currency} ${amount.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return online
    ? `This school asks for an application fee of ${shown}. Once you have sent the application, you can pay it online from the page that shows where the application stands.`
    : `This school asks for an application fee of ${shown}. The school will tell you how to pay it.`;
}

/** When applications are not being taken: why, and the way back. */
function ApplyClosed({ info, today }: { info: PublicInfo; today: string }) {
  const opensLater = Boolean(info.opens_on) && (info.opens_on as string) > today;
  return (
    <div className="ws-notice" role="status">
      <p style={{ fontWeight: 600 }}>{info.message ?? "The school is not taking applications at the moment."}</p>
      {opensLater && (
        <p style={{ marginTop: "0.5rem" }}>
          Come back on or after <time dateTime={info.opens_on ?? undefined}>{siteDate(info.opens_on as string)}</time> to
          apply.
        </p>
      )}
      <div className="ws-btn-row">
        {/* A plain link: "/" here is the site's home, which the proxy maps; next/link would go to the app's. */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a href="/" className="ws-btn ws-btn-outline">
          Back to the home page
        </a>
      </div>
    </div>
  );
}

function ApplyDone({ result, fee }: { result: PublicApplyResult; fee: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <div className="ws-notice ws-apply-done" role="status" tabIndex={-1} ref={ref}>
      <h2 className="ws-h2">Thank you. We have received the application for {result.child_name}.</h2>
      <p className="ws-eyebrow" style={{ marginTop: "1.25rem" }}>
        Keep this reference
      </p>
      <p className="ws-apply-reference">{result.reference}</p>
      <p>
        {result.emailed_to
          ? `We have emailed it to ${result.emailed_to}.`
          : "Write this reference down: we could not email it."}
      </p>
      <p style={{ marginTop: "1rem" }}>
        <a className="ws-link" href={result.status_path}>
          {fee ? "See where the application stands and pay the application fee" : "See where the application stands"}
        </a>
      </p>
    </div>
  );
}

export function ApplyForm({ info, today }: { info: PublicInfo; /** Today on the school's calendar (YYYY-MM-DD). */ today: string }) {
  const uid = useId();
  const steps = stepsFor(info);
  const [stepIndex, setStepIndex] = useState(0);
  const [values, setValues] = useState<ApplyValues>(() => emptyValues(info));
  const [files, setFiles] = useState<Record<string, File>>({});
  const [errors, setErrors] = useState<Problems>({});
  const [banner, setBanner] = useState<string | null>(null);
  /** Messages the server filed under a name no input here carries. */
  const [loose, setLoose] = useState<string[]>([]);
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState<PublicApplyResult | null>(null);

  const trap = useRef<HTMLInputElement>(null);
  const checkBox = useRef<HTMLDivElement>(null);
  const checkToken = useRef<string | null>(null);
  const checkId = useRef<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  /** Where to put the keyboard after the next draw: a field's name, or the step's heading. */
  const focusNext = useRef<string | null>(null);

  const step = steps[Math.min(stepIndex, steps.length - 1)];
  const onReview = step.id === "review";
  const siteKey = info.open ? info.turnstile_site_key : null;
  const fieldId = (field: string) => `${uid}-${field}`;

  // The visitor check lives on the last step and is drawn each time it is reached.
  useEffect(() => {
    const box = checkBox.current;
    if (!siteKey || !onReview || done || !box) return;
    let cancelled = false;
    loadTurnstile()
      .then((api) => {
        if (cancelled) return;
        checkId.current = api.render(box, {
          sitekey: siteKey,
          callback: (token: string) => (checkToken.current = token),
          "expired-callback": () => (checkToken.current = null),
        });
      })
      // The server lets an application through when the check itself is down.
      .catch(() => undefined);
    return () => {
      cancelled = true;
      checkId.current = null;
      checkToken.current = null;
    };
  }, [siteKey, onReview, done]);

  useEffect(() => {
    const target = focusNext.current;
    if (!target) return;
    focusNext.current = null;
    if (target === "heading") heading.current?.focus();
    else document.getElementById(`${uid}-${target}`)?.focus();
  });

  const unsent = info.open && !done && hasInput(values, files, info);
  useEffect(() => {
    if (!unsent) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsent]);

  if (!info.open) return <ApplyClosed info={info} today={today} />;
  if (done) return <ApplyDone result={done} fee={info.application_fee != null && Boolean(info.fee_payable_online)} />;

  const clearError = (field: string) => {
    if (!errors[field]) return;
    setErrors((prev) => {
      const next = { ...prev };
      delete next[field];
      return next;
    });
  };
  const set = <K extends keyof ApplyValues>(field: K, value: ApplyValues[K]) => {
    setValues((prev) => ({ ...prev, [field]: value }));
    clearError(field);
  };
  const setGuardian = <K extends keyof GuardianValues>(index: number, field: K, value: GuardianValues[K]) => {
    setValues((prev) => ({
      ...prev,
      guardians: prev.guardians.map((g, i) => (i === index ? { ...g, [field]: value } : g)),
    }));
    clearError(`guardians.${index}.${field}`);
  };

  const goTo = (id: StepId) => {
    setStepIndex(steps.findIndex((s) => s.id === id));
    focusNext.current = "heading";
  };

  /** Shows what `id` refuses; true when it refuses nothing. */
  const passes = (id: StepId): boolean => {
    const problems = stepProblems(id, values, files, info, today);
    const firstBad = stepFields(id, values, info).find((field) => problems[field]);
    if (!firstBad) return true;
    setErrors(problems);
    setStepIndex(steps.findIndex((s) => s.id === id));
    focusNext.current = firstBad;
    return false;
  };

  const next = () => {
    setBanner(null);
    setLoose([]);
    if (!passes(step.id)) return;
    setErrors({});
    setStepIndex((i) => Math.min(i + 1, steps.length - 1));
    focusNext.current = "heading";
  };

  const back = () => {
    setBanner(null);
    setLoose([]);
    setStepIndex((i) => Math.max(i - 1, 0));
    focusNext.current = "heading";
  };

  const send = async () => {
    if (sending) return;
    setBanner(null);
    setLoose([]);
    // Every step again, in order: an earlier one may have been left half done.
    for (const s of steps) if (!passes(s.id)) return;
    setErrors({});
    setSending(true);
    const outcome = await sendPublicApplication(
      buildBody(values, {
        token: info.token,
        website: trap.current?.value || null,
        turnstile_token: checkToken.current,
      }),
      files,
    );
    setSending(false);
    if (outcome.ok) {
      setDone(outcome.result);
      return;
    }

    const { failure } = outcome;
    const owned: Problems = {};
    const unowned: string[] = [];
    for (const [field, message] of Object.entries(failure.fields)) {
      if (typeof message !== "string") continue;
      if (stepOfField(field, steps, values, info)) owned[field] = message;
      else unowned.push(message);
    }
    setErrors(owned);
    setBanner(failure.message);
    setLoose(unowned.filter((message) => message !== failure.message));
    if (checkId.current) {
      window.turnstile?.reset(checkId.current);
      checkToken.current = null;
    }
    // To the first step holding a problem, and its first bad input.
    const firstStep = steps.find((s) => stepFields(s.id, values, info).some((field) => owned[field]));
    if (firstStep) {
      setStepIndex(steps.findIndex((s) => s.id === firstStep.id));
      focusNext.current = stepFields(firstStep.id, values, info).find((field) => owned[field]) ?? null;
    }
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (onReview) void send();
    else next();
  };

  const chooseFile = (key: string, input: HTMLInputElement) => {
    const file = input.files?.[0];
    if (!file) return;
    const problem = documentProblem(file);
    if (problem) {
      // Not kept: the input is emptied so the same file can't be sent by mistake.
      input.value = "";
      setErrors((prev) => ({ ...prev, [`doc_${key}`]: problem }));
      return;
    }
    setFiles((prev) => ({ ...prev, [key]: file }));
    clearError(`doc_${key}`);
    focusNext.current = `doc_${key}-remove`;
  };
  const removeFile = (key: string) => {
    setFiles((prev) => {
      const rest = { ...prev };
      delete rest[key];
      return rest;
    });
    focusNext.current = `doc_${key}`;
  };

  const childText = (
    field: ChildTextKey,
    label: string,
    max: number,
    extra: { required?: boolean; autoComplete?: string; help?: string } = {},
  ) => {
    const id = fieldId(field);
    const error = errors[field];
    return (
      <FieldShell id={id} label={label} required={extra.required} help={extra.help} error={error}>
        <input
          id={id}
          name={field}
          className="ws-input"
          type="text"
          value={values[field]}
          maxLength={max}
          required={extra.required}
          autoComplete={extra.autoComplete ?? "off"}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, error, extra.help)}
          onChange={(e) => set(field, e.target.value)}
        />
      </FieldShell>
    );
  };

  const guardianText = (
    index: number,
    field: GuardianTextKey,
    label: string,
    max: number,
    extra: { required?: boolean; autoComplete?: string; help?: string; type?: "text" | "email" | "tel" } = {},
  ) => {
    const key = `guardians.${index}.${field}`;
    const id = fieldId(key);
    const error = errors[key];
    return (
      <FieldShell id={id} label={label} required={extra.required} help={extra.help} error={error}>
        <input
          id={id}
          name={key}
          className="ws-input"
          type={extra.type ?? "text"}
          inputMode={extra.type === "email" ? "email" : extra.type === "tel" ? "tel" : undefined}
          value={values.guardians[index][field]}
          maxLength={max}
          required={extra.required}
          // Only the first is the person filling the form in.
          autoComplete={index === 0 ? (extra.autoComplete ?? "off") : "off"}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id, error, extra.help)}
          onChange={(e) => setGuardian(index, field, e.target.value)}
        />
      </FieldShell>
    );
  };

  const levelName = info.grade_levels.find((level) => level.id === values.grade_level_id)?.name ?? "";
  const fileHelp = `A JPEG or PNG picture, or a PDF, up to ${info.max_file_mb} MB`;

  /** One line of the summary; nothing is drawn for an answer left empty. */
  const line = (label: string, value: string) =>
    value.trim() ? (
      <div key={label}>
        <dt>{label}</dt>
        <dd>{value.trim()}</dd>
      </div>
    ) : null;

  const summaryHead = (id: StepId, title: string, editLabel: string) => (
    <div className="ws-apply-summary-head">
      <h3 className="ws-h3">{title}</h3>
      <button type="button" className="ws-apply-link" aria-label={editLabel} onClick={() => goTo(id)}>
        Edit
      </button>
    </div>
  );

  return (
    <div className="ws-apply">
      {info.instructions && <p className="ws-apply-pre">{info.instructions}</p>}
      {info.closes_on && (
        <p className="ws-muted">
          Apply by <time dateTime={info.closes_on}>{siteDate(info.closes_on)}</time>.
        </p>
      )}

      <nav aria-label="Steps of the application">
        <h2 className="ws-h2 ws-apply-step-title" tabIndex={-1} ref={heading}>
          Step {stepIndex + 1} of {steps.length}: {step.label}
        </h2>
        <ol className="ws-apply-steps">
          {steps.map((s, i) => (
            <li key={s.id} aria-current={i === stepIndex ? "step" : undefined} data-done={i < stepIndex ? "true" : undefined}>
              {s.label}
            </li>
          ))}
        </ol>
      </nav>

      <form className="ws-form" onSubmit={onSubmit} noValidate>
        {step.id === "child" && (
          <>
            <p className="ws-help">Fields marked * are needed.</p>
            <div className="ws-apply-row">
              {childText("first_name", "First name", ADM_LIMITS.namePart, { required: true })}
              {childText("middle_name", "Middle name", ADM_LIMITS.namePart)}
            </div>
            {childText("last_name", "Last name", ADM_LIMITS.namePart, { required: true })}
            <div className="ws-apply-row">
              <FieldShell id={fieldId("gender")} label="Gender" error={errors.gender}>
                <select
                  id={fieldId("gender")}
                  name="gender"
                  className="ws-input"
                  value={values.gender}
                  aria-invalid={errors.gender ? true : undefined}
                  aria-describedby={describedBy(fieldId("gender"), errors.gender)}
                  onChange={(e) => set("gender", e.target.value as Gender | "")}
                >
                  <option value="">—</option>
                  {(Object.keys(GENDER_LABELS) as Gender[]).map((gender) => (
                    <option key={gender} value={gender}>
                      {GENDER_LABELS[gender]}
                    </option>
                  ))}
                </select>
              </FieldShell>
              <FieldShell id={fieldId("date_of_birth")} label="Date of birth" required error={errors.date_of_birth}>
                <input
                  id={fieldId("date_of_birth")}
                  name="date_of_birth"
                  className="ws-input"
                  type="date"
                  value={values.date_of_birth}
                  min={earliestBirthDate(today)}
                  max={today}
                  required
                  autoComplete="off"
                  aria-invalid={errors.date_of_birth ? true : undefined}
                  aria-describedby={describedBy(fieldId("date_of_birth"), errors.date_of_birth)}
                  onChange={(e) => set("date_of_birth", e.target.value)}
                />
              </FieldShell>
            </div>
            <FieldShell id={fieldId("grade_level_id")} label="Applying for" required error={errors.grade_level_id}>
              <select
                id={fieldId("grade_level_id")}
                name="grade_level_id"
                className="ws-input"
                value={values.grade_level_id}
                required
                aria-invalid={errors.grade_level_id ? true : undefined}
                aria-describedby={describedBy(fieldId("grade_level_id"), errors.grade_level_id)}
                onChange={(e) => set("grade_level_id", e.target.value)}
              >
                <option value="">Choose…</option>
                {info.grade_levels.map((level) => (
                  <option key={level.id} value={level.id}>
                    {level.name}
                  </option>
                ))}
              </select>
            </FieldShell>
            {childText("previous_school", "Previous school", ADM_LIMITS.school)}
            {childText("address", "Home address", ADM_LIMITS.address, { autoComplete: "street-address" })}
            {childText("city", "Town or city", ADM_LIMITS.city, { autoComplete: "address-level2" })}
            <FieldShell
              id={fieldId("medical_notes")}
              label="Anything the school should know about the child's health"
              help="Optional. For example allergies, or medicine the child takes."
              error={errors.medical_notes}
            >
              <textarea
                id={fieldId("medical_notes")}
                name="medical_notes"
                className="ws-input"
                value={values.medical_notes}
                maxLength={ADM_LIMITS.notes}
                aria-invalid={errors.medical_notes ? true : undefined}
                aria-describedby={describedBy(fieldId("medical_notes"), errors.medical_notes, true)}
                onChange={(e) => set("medical_notes", e.target.value)}
              />
            </FieldShell>
          </>
        )}

        {step.id === "guardians" && (
          <>
            <p className="ws-help">Fields marked * are needed.</p>
            {values.guardians.map((guardian, i) => {
              const relId = fieldId(`guardians.${i}.relationship`);
              const relError = errors[`guardians.${i}.relationship`];
              return (
                <fieldset className="ws-apply-group" key={i}>
                  <legend>{i === 0 ? "First parent or guardian" : "Second parent or guardian"}</legend>
                  {guardianText(i, "name", "Name", ADM_LIMITS.person, { required: true, autoComplete: "name" })}
                  <FieldShell id={relId} label="Relationship" error={relError}>
                    <select
                      id={relId}
                      name={`guardians.${i}.relationship`}
                      className="ws-input"
                      value={guardian.relationship}
                      aria-invalid={relError ? true : undefined}
                      aria-describedby={describedBy(relId, relError)}
                      onChange={(e) => setGuardian(i, "relationship", e.target.value as Relationship)}
                    >
                      {RELATIONSHIPS.map((relationship) => (
                        <option key={relationship} value={relationship}>
                          {RELATIONSHIP_LABELS[relationship]}
                        </option>
                      ))}
                    </select>
                  </FieldShell>
                  <div className="ws-apply-row">
                    {guardianText(i, "phone", "Phone", ADM_LIMITS.phone, { type: "tel", autoComplete: "tel" })}
                    {guardianText(i, "email", "Email", ADM_LIMITS.email, {
                      type: "email",
                      autoComplete: "email",
                      required: i === 0,
                      help: i === 0 ? "We send your reference and any decision to this address." : undefined,
                    })}
                  </div>
                  {guardianText(i, "address", "Address", ADM_LIMITS.address, { autoComplete: "street-address" })}
                  {guardianText(i, "occupation", "Occupation", ADM_LIMITS.occupation, { autoComplete: "organization-title" })}
                  {i === 1 && (
                    <div>
                      <button
                        type="button"
                        className="ws-apply-link"
                        onClick={() => {
                          setValues((prev) => ({ ...prev, guardians: prev.guardians.slice(0, 1) }));
                          setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([key]) => !key.startsWith("guardians.1."))));
                          focusNext.current = "add-guardian";
                        }}
                      >
                        Remove the second parent or guardian
                      </button>
                    </div>
                  )}
                </fieldset>
              );
            })}
            {values.guardians.length < 2 && (
              <div>
                <button
                  type="button"
                  id={fieldId("add-guardian")}
                  className="ws-btn ws-btn-outline"
                  onClick={() => {
                    setValues((prev) => ({ ...prev, guardians: [...prev.guardians, emptyGuardian("father")] }));
                    focusNext.current = "guardians.1.name";
                  }}
                >
                  Add a second parent or guardian
                </button>
              </div>
            )}
          </>
        )}

        {step.id === "documents" && (
          <>
            <p className="ws-help">A clear photo taken with a phone is fine. Documents marked * are needed.</p>
            {info.documents.map((kind) => {
              const key = `doc_${kind.key}`;
              const id = fieldId(key);
              const error = errors[key];
              const file = files[kind.key];
              return (
                <FieldShell key={kind.key} id={id} label={kind.label} required={kind.required} help={fileHelp} error={error}>
                  {file ? (
                    <div className="ws-apply-file">
                      <span className="ws-apply-file-name">{file.name}</span>
                      <button
                        type="button"
                        id={`${id}-remove`}
                        className="ws-apply-link"
                        aria-label={`Remove ${file.name}`}
                        onClick={() => removeFile(kind.key)}
                      >
                        Remove
                      </button>
                    </div>
                  ) : (
                    <input
                      id={id}
                      name={key}
                      className="ws-input ws-apply-file-input"
                      type="file"
                      accept={DOCUMENT_ACCEPT}
                      required={kind.required}
                      aria-invalid={error ? true : undefined}
                      aria-describedby={describedBy(id, error, true)}
                      onChange={(e) => chooseFile(kind.key, e.target)}
                    />
                  )}
                </FieldShell>
              );
            })}
          </>
        )}

        {step.id === "review" && (
          <>
            <p className="ws-help">Check what you have entered, then agree with the declaration and send.</p>

            <section className="ws-apply-summary" aria-label="The child">
              {summaryHead("child", "The child", "Edit the child's details")}
              <dl>
                {line("Name", [values.first_name, values.middle_name, values.last_name].map((n) => n.trim()).filter(Boolean).join(" "))}
                {line("Gender", values.gender ? GENDER_LABELS[values.gender] : "")}
                {line("Date of birth", values.date_of_birth ? siteDate(values.date_of_birth) : "")}
                {line("Applying for", levelName)}
                {line("Previous school", values.previous_school)}
                {line("Home address", values.address)}
                {line("Town or city", values.city)}
                {line("Health", values.medical_notes)}
              </dl>
            </section>

            <section className="ws-apply-summary" aria-label="Parents or guardians">
              {summaryHead("guardians", "Parents or guardians", "Edit the parents or guardians")}
              {values.guardians.map((guardian, i) => (
                <dl key={i}>
                  {line("Name", guardian.name)}
                  {line("Relationship", RELATIONSHIP_LABELS[guardian.relationship])}
                  {line("Phone", guardian.phone)}
                  {line("Email", guardian.email)}
                  {line("Address", guardian.address)}
                  {line("Occupation", guardian.occupation)}
                </dl>
              ))}
            </section>

            {info.documents.length > 0 && (
              <section className="ws-apply-summary" aria-label="Documents">
                {summaryHead("documents", "Documents", "Edit the documents")}
                <dl>{info.documents.map((kind) => line(kind.label, files[kind.key]?.name ?? "Not attached"))}</dl>
              </section>
            )}

            {info.application_fee != null && info.currency && (
              <section className="ws-apply-summary" aria-label="Application fee">
                <h3 className="ws-h3">Application fee</h3>
                <p>{feeNotice(info.application_fee, info.currency, Boolean(info.fee_payable_online))}</p>
              </section>
            )}

            <section className="ws-apply-summary" aria-label="Declaration">
              <h3 className="ws-h3">Declaration</h3>
              <p className="ws-apply-pre" id={fieldId("declaration-text")}>
                {info.declaration}
              </p>
            </section>

            <div className="ws-field">
              <div className="ws-check">
                <input
                  id={fieldId("declaration_accepted")}
                  name="declaration_accepted"
                  type="checkbox"
                  required
                  checked={values.declaration_accepted}
                  aria-invalid={errors.declaration_accepted ? true : undefined}
                  aria-describedby={
                    [fieldId("declaration-text"), errors.declaration_accepted ? `${fieldId("declaration_accepted")}-error` : null]
                      .filter(Boolean)
                      .join(" ")
                  }
                  onChange={(e) => set("declaration_accepted", e.target.checked)}
                />
                <label htmlFor={fieldId("declaration_accepted")}>
                  I agree with this declaration<span aria-hidden="true"> *</span>
                </label>
              </div>
              {errors.declaration_accepted && (
                <p className="ws-error" id={`${fieldId("declaration_accepted")}-error`}>
                  {errors.declaration_accepted}
                </p>
              )}
            </div>

            <FieldShell id={fieldId("declared_by")} label="Your full name" required error={errors.declared_by}>
              <input
                id={fieldId("declared_by")}
                name="declared_by"
                className="ws-input"
                type="text"
                value={values.declared_by}
                maxLength={ADM_LIMITS.person}
                required
                autoComplete="name"
                aria-invalid={errors.declared_by ? true : undefined}
                aria-describedby={describedBy(fieldId("declared_by"), errors.declared_by)}
                onChange={(e) => set("declared_by", e.target.value)}
              />
            </FieldShell>

            {siteKey && <div ref={checkBox} />}
          </>
        )}

        <div className="ws-trap" aria-hidden="true">
          <label htmlFor={fieldId("website")}>Leave this empty</label>
          <input ref={trap} id={fieldId("website")} name="website" type="text" tabIndex={-1} autoComplete="off" defaultValue="" />
        </div>

        {banner && (
          <div className="ws-error" role="alert">
            <p>{banner}</p>
            {loose.map((message) => (
              <p key={message}>{message}</p>
            ))}
          </div>
        )}

        <div className="ws-apply-actions">
          {stepIndex > 0 && (
            <button type="button" className="ws-btn ws-btn-outline" onClick={back} disabled={sending}>
              Back
            </button>
          )}
          <button type="submit" className="ws-btn" disabled={sending}>
            {onReview ? (sending ? "Sending…" : "Send application") : "Next"}
          </button>
        </div>
      </form>
    </div>
  );
}
