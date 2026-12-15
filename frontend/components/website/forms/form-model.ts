/**
 * The form builder's working copy, kept apart from the screen so its rules
 * can be tested on their own: what a form looks like while it is edited, the
 * body sent to the API, the checks the server will make (so every problem
 * shows before sending), and the rows of the messages spreadsheet.
 *
 * The rules mirror `backend/app/api/v1/website/schemas.py` (FormField, FormIn).
 */

import type { FieldErrors } from "@/lib/api-errors";
import {
  FIELD_TYPE_LABELS,
  WEB_LIMITS,
  type FieldType,
  type FormExport,
  type FormField,
  type FormIn,
  type PublicForm,
  type WebForm,
} from "@/lib/website";

export interface OptionDraft {
  uid: string;
  text: string;
}

export interface QuestionDraft {
  /** Identity on screen only: React keys, drag and drop, error keys. */
  uid: string;
  /** What answers are stored under. Never changed for a saved question;
   *  null for a new one (the server makes it from the label). */
  key: string | null;
  label: string;
  type: FieldType;
  required: boolean;
  help_text: string;
  placeholder: string;
  options: OptionDraft[];
}

export interface EmailDraft {
  uid: string;
  text: string;
}

export interface FormDraft {
  name: string;
  questions: QuestionDraft[];
  submit_label: string;
  success_message: string;
  notify: EmailDraft[];
  is_active: boolean;
}

export const DEFAULT_SUBMIT_LABEL = "Send";
export const DEFAULT_SUCCESS_MESSAGE = "Thank you. We have received your message.";

let counter = 0;
export function newUid(): string {
  counter += 1;
  return `n${counter}`;
}

/** Tick boxes and dates have nothing to show as a hint inside the field. */
export function takesPlaceholder(type: FieldType): boolean {
  return type !== "checkbox" && type !== "consent" && type !== "date";
}

export function newQuestion(type: FieldType = "text"): QuestionDraft {
  return {
    uid: newUid(),
    key: null,
    label: "",
    type,
    required: type === "consent",
    help_text: "",
    placeholder: "",
    options: type === "choice" ? [newOption(), newOption()] : [],
  };
}

export function newOption(text = ""): OptionDraft {
  return { uid: newUid(), text };
}

export function blankDraft(): FormDraft {
  return {
    name: "",
    questions: [],
    submit_label: DEFAULT_SUBMIT_LABEL,
    success_message: DEFAULT_SUCCESS_MESSAGE,
    notify: [],
    is_active: true,
  };
}

export function draftFrom(form: WebForm): FormDraft {
  return {
    name: form.name,
    questions: form.fields.map((f) => ({
      uid: newUid(),
      key: f.key,
      label: f.label,
      type: f.type,
      required: f.required,
      help_text: f.help_text ?? "",
      placeholder: f.placeholder ?? "",
      options: f.options.map((o) => newOption(o)),
    })),
    submit_label: form.submit_label,
    success_message: form.success_message,
    notify: form.notify_emails.map((text) => ({ uid: newUid(), text })),
    is_active: form.is_active,
  };
}

/** A copy to edit as a new question: same wording, no key of its own. */
export function duplicateQuestion(q: QuestionDraft): QuestionDraft {
  const label = q.label.trim() ? `${q.label.trim()} (copy)`.slice(0, WEB_LIMITS.fieldLabel) : "";
  return {
    ...q,
    uid: newUid(),
    key: null,
    label,
    options: q.options.map((o) => newOption(o.text)),
  };
}

/** The list with the item at `from` moved to `to`; unchanged when out of range. */
export function move<T>(items: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return items;
  const next = [...items];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

/** A question changing type: a choice starts with two empty options, a
 *  consent box is always required. The key stays. */
export function withType(q: QuestionDraft, type: FieldType): QuestionDraft {
  return {
    ...q,
    type,
    required: type === "consent" ? true : q.required,
    options: type === "choice" && q.options.length === 0 ? [newOption(), newOption()] : q.options,
  };
}

const text = (value: string) => value.trim() || null;

function fieldFrom(q: QuestionDraft): FormField {
  return {
    key: q.key,
    label: q.label.trim(),
    type: q.type,
    required: q.type === "consent" ? true : q.required,
    help_text: text(q.help_text),
    placeholder: takesPlaceholder(q.type) ? text(q.placeholder) : null,
    options: q.type === "choice" ? q.options.map((o) => o.text.trim()).filter(Boolean) : [],
  };
}

/** Addresses as the server keeps them: trimmed, lowercase, blanks and repeats dropped. */
export function cleanEmails(notify: EmailDraft[]): string[] {
  const out: string[] = [];
  for (const { text: raw } of notify) {
    const email = raw.trim().toLowerCase();
    if (email && !out.includes(email)) out.push(email);
  }
  return out;
}

/** What the API takes. Saved questions keep their key; new ones send null. */
export function payloadFrom(draft: FormDraft): FormIn {
  return {
    name: draft.name.trim(),
    fields: draft.questions.map(fieldFrom),
    submit_label: draft.submit_label.trim(),
    success_message: draft.success_message.trim(),
    notify_emails: cleanEmails(draft.notify),
    is_active: draft.is_active,
  };
}

/** The parts of `next` that differ from `before`, for a PATCH. */
export function changedParts(next: FormIn, before: FormIn): Partial<FormIn> {
  const diff: Partial<FormIn> = {};
  for (const key of Object.keys(next) as (keyof FormIn)[]) {
    if (JSON.stringify(next[key]) !== JSON.stringify(before[key])) {
      (diff as Record<string, unknown>)[key] = next[key];
    }
  }
  return diff;
}

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** Error keys: `name`, `fields` (the list as a whole), `submit_label`,
 *  `success_message`, `notify_emails` (the list as a whole); per question
 *  `q.<uid>.label` and `q.<uid>.options`; per address `e.<uid>`. */
export const questionKey = (uid: string, field: "label" | "options" | "help_text" | "placeholder") =>
  `q.${uid}.${field}`;
export const emailKey = (uid: string) => `e.${uid}`;

/** Every problem at once (CB-18), in the server's own words where it has them. */
export function validateDraft(draft: FormDraft): FieldErrors {
  const errors: FieldErrors = {};

  if (!draft.name.trim()) errors.name = "Name is required.";
  else if (draft.name.trim().length > WEB_LIMITS.name) {
    errors.name = `Name must be ${WEB_LIMITS.name} characters or fewer.`;
  }

  if (draft.questions.length === 0) errors.fields = "Add at least one question.";
  else if (draft.questions.length > WEB_LIMITS.formFields) {
    errors.fields = `A form can have at most ${WEB_LIMITS.formFields} questions.`;
  }

  for (const q of draft.questions) {
    if (!q.label.trim()) errors[questionKey(q.uid, "label")] = "Label is required.";
    if (q.type !== "choice") continue;
    const options = q.options.map((o) => o.text.trim()).filter(Boolean);
    const seen = new Set<string>();
    let problem: string | null = null;
    for (const option of options) {
      if (option.length > WEB_LIMITS.option) {
        problem = `Each option must be ${WEB_LIMITS.option} characters or fewer.`;
        break;
      }
      if (seen.has(option.toLowerCase())) {
        problem = `Option '${option}' is listed twice.`;
        break;
      }
      seen.add(option.toLowerCase());
    }
    if (!problem && options.length < 2) problem = "A choice needs at least two options.";
    if (!problem && options.length > WEB_LIMITS.options) {
      problem = `A choice can have at most ${WEB_LIMITS.options} options.`;
    }
    if (problem) errors[questionKey(q.uid, "options")] = problem;
  }

  if (!draft.submit_label.trim()) errors.submit_label = "Button text is required.";
  if (!draft.success_message.trim()) errors.success_message = "Thank-you message is required.";

  for (const { uid, text: raw } of draft.notify) {
    const email = raw.trim().toLowerCase();
    if (!email) continue;
    if (email.length > WEB_LIMITS.email || !EMAIL.test(email)) {
      errors[emailKey(uid)] = `'${email}' is not an email address.`;
    }
  }
  if (cleanEmails(draft.notify).length > WEB_LIMITS.notifyEmails) {
    errors.notify_emails = `At most ${WEB_LIMITS.notifyEmails} addresses can be told.`;
  }

  return errors;
}

/**
 * The server's field errors, moved onto the screen's own keys. The API names
 * a question by its place in the list sent (`fields.2.options`); the screen
 * by the question itself, so an error stays with its question when the list
 * is reordered afterwards.
 */
export function serverErrors(errors: FieldErrors, draft: FormDraft): FieldErrors {
  const out: FieldErrors = {};
  for (const [key, message] of Object.entries(errors)) {
    const match = /^fields\.(\d+)(?:\.(\w+))?/.exec(key);
    if (!match) {
      out[key.startsWith("notify_emails") ? "notify_emails" : key] = message;
      continue;
    }
    const q = draft.questions[Number(match[1])];
    const field = match[2];
    if (q && (field === "label" || field === "options" || field === "help_text" || field === "placeholder")) {
      out[questionKey(q.uid, field)] = message;
    } else if (!out.fields) {
      out.fields = message;
    }
  }
  return out;
}

/** The form as visitors would see it now, for the live preview. Every field
 *  needs a key there, so a new question borrows one. */
export function previewForm(id: string, draft: FormDraft): PublicForm {
  return {
    id,
    token: "preview",
    submit_label: draft.submit_label.trim() || DEFAULT_SUBMIT_LABEL,
    fields: draft.questions.map((q) => ({
      ...fieldFrom(q),
      key: q.key ?? `new_${q.uid}`,
      label: q.label.trim() || `Untitled question (${FIELD_TYPE_LABELS[q.type]})`,
    })),
  };
}

// ── The messages spreadsheet ──────────────────────────────────────────────────

export interface ExportSheet {
  header: string[];
  rows: string[][];
}

/** Received, Status, then one column per question ever asked, as text. */
export function buildExportSheet(data: FormExport, formatDateTime: (iso: string) => string): ExportSheet {
  return {
    header: ["Received", "Status", ...data.columns.map((c) => c.label)],
    rows: data.rows.map((row) => [
      formatDateTime(row.received),
      row.status,
      ...data.columns.map((c) => row.answers[c.key] ?? ""),
    ]),
  };
}

/** "Contact us!" becomes "contact-us-messages.xlsx". */
export function exportFileName(formName: string): string {
  const slug = formName
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
  return `${slug || "form"}-messages.xlsx`;
}
