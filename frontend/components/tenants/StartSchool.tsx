"use client";

/**
 * Start your school (`/start`, Phase 15c): the school and the person, then
 * the 4-digit code emailed to them. The code opens the school, signs its new
 * administrator in and goes on to the set-up wizard (`/setup`).
 *
 * The form carries the server's signed form token, a field people never see
 * and, when the server has one, Cloudflare's visitor check: the same guard
 * as a school website's forms.
 */

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Mail, School, XCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useAuth } from "@/context/auth-context";
import { ApiError } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { PASSWORD_RULES } from "@/lib/password-rules";
import { PRODUCT_NAME } from "@/lib/product";
import {
  OPENING_LIMITS,
  OTHER_COUNTRY,
  getSignupInfo,
  planStartText,
  priceText,
  resendSignup,
  startSignup,
  verifySignup,
  type SignupInfo,
  type SignupStarted,
} from "@/lib/tenants";
import { loadTurnstile } from "@/lib/turnstile";
import { cn } from "@/lib/utils";

import { EMPTY_START, cleanCode, startProblems, type StartValues } from "./start-logic";

type Errors = Record<string, string>;

const RESEND_SECONDS = 30;

function Card({ children, wide = false }: { children: React.ReactNode; wide?: boolean }) {
  return (
    <div className={cn("w-full py-6", wide ? "max-w-xl" : "max-w-sm")}>
      <div className="flex flex-col gap-6 rounded-xl border border-border bg-card px-6 py-8 shadow-xl sm:px-8">
        {children}
      </div>
      <p className="mt-6 text-center text-[11px] text-muted-foreground/60">
        © {new Date().getFullYear()} {PRODUCT_NAME}
      </p>
    </div>
  );
}

function Field({
  id,
  label,
  error,
  help,
  children,
}: {
  id: string;
  label: string;
  error?: string;
  help?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <label htmlFor={id} className="text-xs font-medium text-foreground">
        {label}
      </label>
      {children}
      {help && !error && <div className="text-[11px] text-muted-foreground">{help}</div>}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

export function StartSchool() {
  const info = useQuery({
    queryKey: ["tenants", "signup-info"],
    queryFn: getSignupInfo,
    retry: false,
    staleTime: Infinity,
  });
  const [started, setStarted] = useState<SignupStarted | null>(null);
  const [values, setValues] = useState<StartValues>(EMPTY_START);

  if (info.isLoading) {
    return (
      <Card>
        <p className="text-sm text-muted-foreground">Loading…</p>
      </Card>
    );
  }
  if (info.error || !info.data) {
    return (
      <Card>
        <h1 className="text-lg font-semibold">This page isn&apos;t available</h1>
        <p role="alert" className="text-sm text-muted-foreground">
          {formErrorFrom(info.error, "Try again in a moment.")}
        </p>
      </Card>
    );
  }
  if (!info.data.open) {
    return (
      <Card>
        <h1 className="text-lg font-semibold">Sign-up is closed</h1>
        <p className="text-sm text-muted-foreground">
          New schools aren&apos;t taken online on this server. Ask whoever runs it to open your school.
        </p>
        <Link href="/login" className="text-sm text-primary hover:underline">
          Already have an account? Sign in
        </Link>
      </Card>
    );
  }
  if (started) {
    return <CodeStep started={started} onBack={() => setStarted(null)} />;
  }
  return (
    <SchoolForm
      info={info.data}
      values={values}
      setValues={setValues}
      onStarted={setStarted}
      onStale={() => void info.refetch()}
    />
  );
}

// ── The form ──────────────────────────────────────────────────────────────────

function SchoolForm({
  info,
  values,
  setValues,
  onStarted,
  onStale,
}: {
  info: SignupInfo;
  values: StartValues;
  setValues: React.Dispatch<React.SetStateAction<StartValues>>;
  onStarted: (s: SignupStarted) => void;
  onStale: () => void;
}) {
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const trap = useRef<HTMLInputElement>(null);
  const checkBox = useRef<HTMLDivElement>(null);
  const checkId = useRef<string | null>(null);
  const checkToken = useRef<string | null>(null);
  const siteKey = info.turnstile_site_key;

  // A plan picked before: the default one otherwise.
  const planId = values.plan_id || info.default_plan_id || info.plans[0]?.id || "";

  useEffect(() => {
    const box = checkBox.current;
    if (!siteKey || !box) return;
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
      // The server lets the form through when the check itself is down.
      .catch(() => undefined);
    return () => {
      cancelled = true;
      checkId.current = null;
      checkToken.current = null;
    };
  }, [siteKey]);

  const send = useMutation({
    mutationFn: () => {
      const other = values.country === OTHER_COUNTRY;
      return startSignup({
        school_name: values.school_name.trim(),
        country: values.country,
        country_name: other ? values.country_name.trim() : null,
        currency: other ? values.currency.trim().toUpperCase() : null,
        timezone: other ? values.timezone.trim() : null,
        date_format: other ? values.date_format : null,
        level: values.level,
        full_name: values.full_name.trim(),
        email: values.email.trim(),
        password: values.password,
        plan_id: planId || null,
        form_token: info.form_token ?? "",
        website: trap.current?.value ?? "",
        turnstile_token: checkToken.current,
      });
    },
    onSuccess: (data) => onStarted(data),
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setErrors(fields);
      setFormError(Object.keys(fields).length > 0 ? null : formErrorFrom(err, "That didn't work. Please try again."));
      // A form open too long, or one the guard refused: a fresh token and check.
      if (err instanceof ApiError && err.status === 400) {
        if (checkId.current) window.turnstile?.reset(checkId.current);
        checkToken.current = null;
        onStale();
      }
    },
  });

  const set = (key: keyof StartValues, value: string) => {
    setValues((prev) => {
      const next = { ...prev, [key]: value };
      // A country from the list brings its own currency, time zone and format.
      if (key === "country" && value !== OTHER_COUNTRY) {
        const preset = info.countries.find((c) => c.key === value);
        if (preset) Object.assign(next, { currency: preset.currency, timezone: preset.timezone, date_format: preset.date_format });
      }
      return next;
    });
    setErrors((prev) => clearField(prev, key));
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const problems = startProblems(values);
    setErrors(problems);
    setFormError(null);
    if (Object.keys(problems).length === 0) send.mutate();
  };

  const text = (key: keyof StartValues, label: string, props: React.ComponentProps<typeof Input> = {}, help?: React.ReactNode) => (
    <Field id={`start-${key}`} label={label} error={errors[key]} help={help}>
      <Input
        id={`start-${key}`}
        value={values[key]}
        onChange={(e) => set(key, e.target.value)}
        aria-invalid={errors[key] ? true : undefined}
        aria-describedby={errors[key] ? `start-${key}-error` : undefined}
        disabled={send.isPending}
        {...props}
      />
    </Field>
  );

  const countryOptions = [
    ...info.countries.map((c) => ({ value: c.key, label: c.label })),
    { value: OTHER_COUNTRY, label: "Other country" },
  ];
  const chosenCountry = info.countries.find((c) => c.key === values.country);

  return (
    <Card wide>
      <div className="flex flex-col items-center gap-3 text-center">
        <div className="flex size-14 items-center justify-center rounded-2xl bg-primary/10 dark:bg-primary/20">
          <School className="size-7 text-primary" aria-hidden />
        </div>
        <div>
          <h1 className="text-xl font-bold text-foreground">Start your school</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {`Your school on ${PRODUCT_NAME} in a few minutes. You'll be its administrator.`}
          </p>
        </div>
      </div>

      <form onSubmit={submit} noValidate className="flex flex-col gap-5">
        {formError && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            {formError}
          </p>
        )}

        <fieldset className="flex flex-col gap-4">
          <legend className="mb-2 text-sm font-semibold text-foreground">The school</legend>
          {text("school_name", "School name", { maxLength: OPENING_LIMITS.school_name, autoComplete: "organization" })}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              id="start-country"
              label="Country"
              error={errors.country}
              help={chosenCountry ? `${chosenCountry.currency} · ${chosenCountry.timezone} · ${chosenCountry.date_format}` : undefined}
            >
              <SearchableSelect
                id="start-country"
                value={values.country}
                onChange={(v) => set("country", v)}
                options={countryOptions}
                placeholder="Choose a country"
                disabled={send.isPending}
              />
            </Field>
            <Field id="start-level" label="What the school teaches" error={errors.level}>
              <SearchableSelect
                id="start-level"
                value={values.level}
                onChange={(v) => set("level", v)}
                options={info.levels.map((lv) => ({ value: lv.key, label: lv.label }))}
                placeholder="Choose"
                disabled={send.isPending}
              />
            </Field>
          </div>
          {values.country === OTHER_COUNTRY && (
            <div className="grid gap-4 rounded-lg border border-border bg-muted/30 p-3 sm:grid-cols-2">
              {text("country_name", "Country name", { maxLength: OPENING_LIMITS.country_name })}
              {text("currency", "Currency code", { maxLength: OPENING_LIMITS.currency, placeholder: "USD", className: "uppercase" })}
              {text("timezone", "Time zone", { maxLength: OPENING_LIMITS.timezone, placeholder: "Africa/Accra" })}
              <Field id="start-date_format" label="Date format" error={errors.date_format}>
                <SearchableSelect
                  id="start-date_format"
                  value={values.date_format}
                  onChange={(v) => set("date_format", v)}
                  options={info.date_formats.map((f) => ({ value: f, label: f }))}
                  placeholder="Choose"
                  disabled={send.isPending}
                />
              </Field>
            </div>
          )}
          {info.plans.length > 1 && (
            <div role="radiogroup" aria-label="Plan" className="grid gap-2 sm:grid-cols-2">
              {info.plans.map((plan) => (
                <label
                  key={plan.id}
                  className={cn(
                    "flex cursor-pointer flex-col gap-0.5 rounded-lg border p-3 text-sm",
                    planId === plan.id ? "border-primary bg-primary/5" : "border-border hover:bg-muted/40",
                  )}
                >
                  <span className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="plan"
                      value={plan.id}
                      checked={planId === plan.id}
                      onChange={() => set("plan_id", plan.id)}
                      disabled={send.isPending}
                    />
                    <span className="truncate font-medium" title={plan.name}>
                      {plan.name}
                    </span>
                  </span>
                  <span className="text-xs text-muted-foreground">{priceText(plan)}</span>
                  <span className="text-xs text-muted-foreground">{planStartText(plan)}</span>
                </label>
              ))}
            </div>
          )}
          {info.plans.length === 1 && (
            <p className="text-xs text-muted-foreground">
              {info.plans[0].name}: {priceText(info.plans[0])}. {planStartText(info.plans[0])}.
            </p>
          )}
          {errors.plan_id && (
            <p role="alert" className="text-xs text-destructive">
              {errors.plan_id}
            </p>
          )}
        </fieldset>

        <fieldset className="flex flex-col gap-4">
          <legend className="mb-2 text-sm font-semibold text-foreground">You</legend>
          <div className="grid gap-4 sm:grid-cols-2">
            {text("full_name", "Your name", { maxLength: OPENING_LIMITS.full_name, autoComplete: "name" })}
            {text("email", "Email", { type: "email", maxLength: OPENING_LIMITS.email, autoComplete: "email" }, "We'll email you a code to check it.")}
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            {text("password", "Password", { type: "password", maxLength: OPENING_LIMITS.password, autoComplete: "new-password" })}
            {text("password_confirm", "Password again", { type: "password", maxLength: OPENING_LIMITS.password, autoComplete: "new-password" })}
          </div>
          {values.password && (
            <ul className="grid gap-1 sm:grid-cols-2">
              {PASSWORD_RULES.map((rule) => {
                const ok = rule.test(values.password);
                return (
                  <li key={rule.label} className="flex items-center gap-1.5 text-[11px]">
                    {ok ? (
                      <CheckCircle2 className="size-3 shrink-0 text-emerald-500" aria-hidden />
                    ) : (
                      <XCircle className="size-3 shrink-0 text-muted-foreground/50" aria-hidden />
                    )}
                    <span className={ok ? "text-emerald-600 dark:text-emerald-400" : "text-muted-foreground"}>{rule.label}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </fieldset>

        {/* People never see this; programs fill it in. */}
        <div aria-hidden="true" className="absolute -left-[9999px] h-0 w-0 overflow-hidden">
          <label>
            Website
            <input ref={trap} type="text" name="website" tabIndex={-1} autoComplete="off" defaultValue="" />
          </label>
        </div>
        {siteKey && <div ref={checkBox} />}

        <Button type="submit" disabled={send.isPending} className="h-10 w-full text-sm font-semibold">
          {send.isPending ? "Sending your code…" : "Continue"}
        </Button>
        <p className="text-center text-xs text-muted-foreground">
          Already have an account?{" "}
          <Link href="/login" className="text-primary hover:underline">
            Sign in
          </Link>
        </p>
      </form>
    </Card>
  );
}

// ── The code ──────────────────────────────────────────────────────────────────

function CodeStep({ started, onBack }: { started: SignupStarted; onBack: () => void }) {
  const router = useRouter();
  const { startSession } = useAuth();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [gone, setGone] = useState<string | null>(null);
  const [wait, setWait] = useState(RESEND_SECONDS);
  const [resent, setResent] = useState(false);

  useEffect(() => {
    if (wait <= 0) return;
    const timer = window.setTimeout(() => setWait((w) => w - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [wait]);

  const verify = useMutation({
    mutationFn: () => verifySignup(started.signup_id, code),
    onSuccess: async (data) => {
      const ok = await startSession(data);
      router.replace(ok ? "/setup" : "/login");
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 410) {
        setGone(err.message);
        return;
      }
      setError(fieldErrorsFrom(err).code ?? formErrorFrom(err, "That didn't work. Please try again."));
    },
  });

  const resend = useMutation({
    mutationFn: () => resendSignup(started.signup_id),
    onSuccess: () => {
      setResent(true);
      setWait(RESEND_SECONDS);
      setError(null);
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 410) setGone(err.message);
      else setError(formErrorFrom(err, "Couldn't send the code again. Try in a moment."));
    },
  });

  if (gone) {
    return (
      <Card>
        <h1 className="text-lg font-semibold">Start again</h1>
        <p role="alert" className="text-sm text-muted-foreground">
          {gone}
        </p>
        <Button type="button" onClick={onBack} className="h-10 w-full">
          Back to the form
        </Button>
      </Card>
    );
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (code.length !== 4) {
      setError("Type the 4-digit code from the email.");
      return;
    }
    setError(null);
    verify.mutate();
  };

  return (
    <Card>
      <div className="flex flex-col items-center gap-3 text-center">
        <div className="flex size-14 items-center justify-center rounded-2xl bg-primary/10 dark:bg-primary/20">
          <Mail className="size-7 text-primary" aria-hidden />
        </div>
        <div>
          <h1 className="text-xl font-bold text-foreground">Check your email</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            We sent a 4-digit code to <span className="break-all font-medium text-foreground">{started.email}</span>. Type
            it within 10 minutes, or ask for a new one.
          </p>
        </div>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-4">
        <Field id="start-code" label="Code" error={error ?? undefined}>
          <Input
            id="start-code"
            value={code}
            onChange={(e) => {
              setCode(cleanCode(e.target.value));
              setError(null);
            }}
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={4}
            autoFocus
            className="text-center text-lg tracking-[0.5em]"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "start-code-error" : undefined}
            disabled={verify.isPending}
          />
        </Field>
        {resent && !error && (
          <p role="status" className="text-xs text-muted-foreground">
            A new code is on its way.
          </p>
        )}
        <Button type="submit" disabled={verify.isPending} className="h-10 w-full text-sm font-semibold">
          {verify.isPending ? "Opening your school…" : "Open my school"}
        </Button>
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <button type="button" onClick={onBack} className="text-primary hover:underline" disabled={verify.isPending}>
            Change details
          </button>
          <button
            type="button"
            onClick={() => resend.mutate()}
            disabled={wait > 0 || resend.isPending || verify.isPending}
            title={wait > 0 ? `You can ask again in ${wait} s` : undefined}
            className="text-primary hover:underline disabled:cursor-not-allowed disabled:text-muted-foreground disabled:no-underline"
          >
            {wait > 0 ? `Send the code again (${wait} s)` : "Send the code again"}
          </button>
        </div>
      </form>
    </Card>
  );
}
