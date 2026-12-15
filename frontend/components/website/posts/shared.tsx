"use client";

/**
 * Small pieces the News and Events screens share: the message under a field,
 * the address (slug) field, and the list of records a bulk delete left behind.
 */

import { X } from "lucide-react";

import { ErpInput, Field } from "@/components/erp";
import { RESERVED_SLUGS, WEB_LIMITS, slugify, type BulkDeleteFailure } from "@/lib/website";

export function FieldError({ message }: { message?: string }) {
  return message ? (
    <p role="alert" className="mt-1 text-xs text-destructive">
      {message}
    </p>
  ) : null;
}

/** What the server will store for a typed address: trimmed, lower case, no slashes. */
export function cleanSlug(value: string): string {
  return value.trim().toLowerCase().replace(/^\/+|\/+$/g, "");
}

/**
 * The address a title suggests. Empty when the title gives nothing usable
 * (or a word the site keeps for itself): the server then picks one.
 */
export function slugFromTitle(title: string): string {
  const slug = slugify(title);
  return RESERVED_SLUGS.includes(slug) ? "" : slug;
}

/** The address field, with the path it gives shown underneath. */
export function AddressField({
  value,
  prefix,
  required,
  disabled,
  error,
  onChange,
}: {
  value: string;
  /** "/news" or "/events". */
  prefix: string;
  required?: boolean;
  disabled?: boolean;
  error?: string;
  onChange: (value: string) => void;
}) {
  const slug = cleanSlug(value);
  return (
    <Field
      label="Address"
      required={required}
      help={
        slug ? (
          <>
            On the site: <span className="break-all font-mono text-xs">{`${prefix}/${slug}`}</span>
          </>
        ) : (
          "Leave blank to make one from the title."
        )
      }
    >
      <ErpInput
        value={value}
        maxLength={WEB_LIMITS.slug}
        disabled={disabled}
        aria-invalid={error ? true : undefined}
        placeholder="made-from-the-title"
        className="font-mono"
        onChange={(e) => onChange(e.target.value)}
      />
      <FieldError message={error} />
    </Field>
  );
}

/** What a bulk delete could not delete, and why. */
export function BulkFailures({
  noun,
  failures,
  onDismiss,
}: {
  /** "post" or "event". */
  noun: string;
  failures: BulkDeleteFailure[];
  onDismiss: () => void;
}) {
  if (failures.length === 0) return null;
  return (
    <div
      role="alert"
      className="mx-6 my-3 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
    >
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium">
          {failures.length} {noun}
          {failures.length === 1 ? "" : "s"} could not be deleted
        </p>
        <button
          type="button"
          aria-label="Dismiss"
          title="Dismiss"
          onClick={onDismiss}
          className="flex size-6 shrink-0 items-center justify-center rounded hover:bg-destructive/10"
        >
          <X className="size-3.5" aria-hidden="true" />
        </button>
      </div>
      <ul className="mt-1.5 space-y-1">
        {failures.map((f) => (
          <li key={f.id} className="break-words">
            <span className="font-medium">{f.label}</span>: {f.reason}
          </li>
        ))}
      </ul>
    </div>
  );
}
