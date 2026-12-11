/**
 * Turn an API error into what a form shows (QA common bug CB-18).
 *
 * The backend's 422 handler (core/exception_handlers.py) already writes each
 * validation error as "<Field label> <plain rule>" and lists them per field in
 * `details.fields`; a service can do the same with
 * `core.validators.field_error(field, message)`. This file just reads that
 * shape so a form can put each message under its own input instead of in a
 * banner above the form.
 *
 *   const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
 *   onError: (err) => { setFieldErrors(fieldErrorsFrom(err)); setFormError(formErrorFrom(err)); }
 *   <ErpInput ... onChange={(e) => { setName(e.target.value); setFieldErrors(clearField(fieldErrors, "name")); }} />
 *   {fieldErrors.name && <FieldErrorText>{fieldErrors.name}</FieldErrorText>}
 */

import { ApiError } from "@/lib/api-client";

export type FieldErrors = Record<string, string>;

/** Per-field messages from a 422/409 response, keyed by the API field name. */
export function fieldErrorsFrom(err: unknown): FieldErrors {
  if (!(err instanceof ApiError)) return {};
  const details = err.details as { fields?: unknown } | null;
  const fields = details?.fields;
  if (!fields || typeof fields !== "object") return {};
  const out: FieldErrors = {};
  for (const [key, value] of Object.entries(fields as Record<string, unknown>)) {
    if (typeof value === "string") out[key] = value;
  }
  return out;
}

/**
 * The banner text for errors that belong to no field — or null when every
 * message is already shown under a field, so the same text isn't printed twice.
 */
export function formErrorFrom(err: unknown, fallback = "Couldn't save. Please try again."): string | null {
  if (err == null) return null;
  if (Object.keys(fieldErrorsFrom(err)).length > 0) return null;
  if (err instanceof ApiError) {
    if (err.status === 404) return "This record doesn't exist or was deleted.";
    if (err.status >= 500) return "Something went wrong on our side. Please try again.";
    return err.message || fallback;
  }
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

/** Remove one field's error — call from that field's onChange (CB-20). */
export function clearField(errors: FieldErrors, field: string): FieldErrors {
  if (!(field in errors)) return errors;
  const next = { ...errors };
  delete next[field];
  return next;
}

/** True for "the record isn't there" — drive the not-found state (CB-23). */
export function isNotFound(err: unknown): boolean {
  return err instanceof ApiError && err.status === 404;
}
