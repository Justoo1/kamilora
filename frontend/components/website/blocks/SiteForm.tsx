"use client";

/**
 * A form on the public site. It posts to the site's own address
 * (`/api/website/public/…`), carries the token the page was served with
 * (proof it was opened, and when), a field people never see (programs fill
 * it in) and, when the deployment has one, Cloudflare's visitor check.
 *
 * In the editor's preview it draws the same but never sends.
 */

import { useEffect, useId, useRef, useState } from "react";

import type { FormField, PublicForm } from "@/lib/website";

type Answers = Record<string, string | boolean>;

interface TurnstileApi {
  render: (el: HTMLElement, options: Record<string, unknown>) => string;
  reset: (id?: string) => void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

const TURNSTILE_SRC = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

function loadTurnstile(): Promise<TurnstileApi> {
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

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** What can be told without the server, so mistakes show before sending;
 *  the server checks every answer again (phone and number formats are its). */
export function answerProblem(field: FormField, value: string | boolean | undefined): string | null {
  if (field.type === "checkbox" || field.type === "consent") {
    if (field.required && value !== true) {
      return field.type === "consent" ? "Please tick this box to continue." : `${field.label} is required.`;
    }
    return null;
  }
  const text = typeof value === "string" ? value.trim() : "";
  if (!text) return field.required ? `${field.label} is required.` : null;
  if (field.type === "email" && !EMAIL.test(text)) return "Enter an email address, like name@example.org.";
  if (field.type === "choice" && !field.options.includes(text)) return "Choose one of the options.";
  return null;
}

const MAX_LENGTH: Partial<Record<FormField["type"], number>> = {
  text: 200,
  long_text: 5000,
  email: 254,
  phone: 40,
  number: 30,
};

export function SiteForm({
  form,
  path,
  preview,
  turnstileSiteKey,
}: {
  form: PublicForm;
  path: string;
  preview: boolean;
  turnstileSiteKey: string | null;
}) {
  const uid = useId();
  const [answers, setAnswers] = useState<Answers>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [banner, setBanner] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const trap = useRef<HTMLInputElement>(null);
  const checkBox = useRef<HTMLDivElement>(null);
  const checkToken = useRef<string | null>(null);
  const checkId = useRef<string | null>(null);
  const doneRef = useRef<HTMLDivElement>(null);

  const wantsCheck = Boolean(turnstileSiteKey) && !preview;

  useEffect(() => {
    if (!wantsCheck || !checkBox.current || checkId.current) return;
    let cancelled = false;
    loadTurnstile()
      .then((api) => {
        if (cancelled || !checkBox.current || checkId.current) return;
        checkId.current = api.render(checkBox.current, {
          sitekey: turnstileSiteKey,
          callback: (token: string) => (checkToken.current = token),
          "expired-callback": () => (checkToken.current = null),
        });
      })
      // The server lets a message through when the check itself is down.
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [wantsCheck, turnstileSiteKey]);

  useEffect(() => {
    if (done) doneRef.current?.focus();
  }, [done]);

  function set(key: string, value: string | boolean) {
    setAnswers((a) => ({ ...a, [key]: value }));
    if (errors[key]) {
      setErrors((e) => {
        const next = { ...e };
        delete next[key];
        return next;
      });
    }
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (sending) return;
    setBanner(null);
    const found: Record<string, string> = {};
    for (const field of form.fields) {
      const problem = answerProblem(field, answers[field.key ?? ""]);
      if (problem) found[field.key ?? ""] = problem;
    }
    setErrors(found);
    const firstBad = form.fields.find((f) => found[f.key ?? ""]);
    if (firstBad) {
      document.getElementById(`${uid}-${firstBad.key}`)?.focus();
      return;
    }
    if (preview) {
      setBanner("This is a preview: the form is not sent from here.");
      return;
    }
    setSending(true);
    try {
      const res = await fetch(`/api/website/public/forms/${form.id}/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          answers,
          token: form.token,
          website: trap.current?.value || null,
          turnstile_token: checkToken.current,
          page_path: path,
        }),
      });
      const body = await res.json().catch(() => null);
      if (res.ok) {
        setDone(typeof body?.message === "string" ? body.message : "Thank you. We have received your message.");
        return;
      }
      const detail = body?.detail && typeof body.detail === "object" ? body.detail : body;
      const fields = detail?.details?.fields ?? detail?.fields;
      if (fields && typeof fields === "object") setErrors(fields as Record<string, string>);
      const message = typeof detail?.message === "string" ? detail.message : typeof body?.detail === "string" ? body.detail : null;
      setBanner(
        res.status === 429
          ? "Too many messages have been sent from here. Please try again in a few minutes."
          : (message ?? "The form couldn't be sent. Please try again."),
      );
      if (checkId.current) {
        window.turnstile?.reset(checkId.current);
        checkToken.current = null;
      }
    } catch {
      setBanner("The form couldn't be sent. Check your connection and try again.");
    } finally {
      setSending(false);
    }
  }

  if (done) {
    return (
      <div className="ws-notice" role="status" tabIndex={-1} ref={doneRef}>
        {done}
      </div>
    );
  }

  return (
    <form className="ws-form" onSubmit={onSubmit} noValidate>
      {form.fields.map((field) => {
        const key = field.key ?? "";
        const id = `${uid}-${key}`;
        const error = errors[key];
        const described = [error ? `${id}-error` : null, field.help_text ? `${id}-help` : null].filter(Boolean).join(" ") || undefined;
        const common = {
          id,
          name: key,
          "aria-invalid": error ? true : undefined,
          "aria-describedby": described,
          required: field.required,
        } as const;
        const mark = field.required ? <span aria-hidden="true"> *</span> : null;

        if (field.type === "checkbox" || field.type === "consent") {
          return (
            <div className="ws-field" key={key}>
              <div className="ws-check">
                <input {...common} type="checkbox" checked={answers[key] === true} onChange={(e) => set(key, e.target.checked)} />
                <label htmlFor={id}>
                  {field.label}
                  {mark}
                </label>
              </div>
              {field.help_text && <p className="ws-help" id={`${id}-help`}>{field.help_text}</p>}
              {error && <p className="ws-error" id={`${id}-error`}>{error}</p>}
            </div>
          );
        }

        const value = typeof answers[key] === "string" ? (answers[key] as string) : "";
        return (
          <div className="ws-field" key={key}>
            <label htmlFor={id}>
              {field.label}
              {mark}
            </label>
            {field.type === "long_text" ? (
              <textarea {...common} className="ws-input" value={value} maxLength={MAX_LENGTH.long_text} placeholder={field.placeholder ?? undefined} onChange={(e) => set(key, e.target.value)} />
            ) : field.type === "choice" ? (
              <select {...common} className="ws-input" value={value} onChange={(e) => set(key, e.target.value)}>
                <option value="">{field.placeholder ?? "Choose…"}</option>
                {field.options.map((option) => (
                  <option key={option} value={option}>
                    {option}
                  </option>
                ))}
              </select>
            ) : (
              <input
                {...common}
                className="ws-input"
                type={field.type === "email" ? "email" : field.type === "phone" ? "tel" : field.type === "date" ? "date" : "text"}
                inputMode={field.type === "number" ? "decimal" : undefined}
                autoComplete={field.type === "email" ? "email" : field.type === "phone" ? "tel" : undefined}
                value={value}
                maxLength={MAX_LENGTH[field.type]}
                placeholder={field.placeholder ?? undefined}
                onChange={(e) => set(key, e.target.value)}
              />
            )}
            {field.help_text && <p className="ws-help" id={`${id}-help`}>{field.help_text}</p>}
            {error && <p className="ws-error" id={`${id}-error`}>{error}</p>}
          </div>
        );
      })}

      <div className="ws-trap" aria-hidden="true">
        <label htmlFor={`${uid}-website`}>Leave this empty</label>
        <input ref={trap} id={`${uid}-website`} name="website" type="text" tabIndex={-1} autoComplete="off" defaultValue="" />
      </div>

      {wantsCheck && <div ref={checkBox} />}
      {banner && <p className="ws-error" role="alert">{banner}</p>}

      <div>
        <button type="submit" className="ws-btn" disabled={sending}>
          {sending ? "Sending…" : form.submit_label}
        </button>
      </div>
    </form>
  );
}
