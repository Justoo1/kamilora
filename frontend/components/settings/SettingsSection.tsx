"use client";

import type { ElementType, ReactNode } from "react";
import { InfoTip } from "@/components/shared/InfoTip";
import { cn } from "@/lib/utils";

/**
 * The card, row and switch the Settings pages are built from — the same look
 * as Settings → General (whose page still keeps its own copies of these).
 */

export function SettingsSection({
  icon: Icon,
  title,
  description,
  children,
}: {
  icon: ElementType;
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="rounded-xl border border-border bg-card overflow-hidden"
    >
      <div className="flex items-center gap-3 px-5 py-4 border-b border-border bg-muted/20">
        <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
          <Icon className="size-4 text-primary" aria-hidden="true" />
        </div>
        <div className="min-w-0">
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          {description && (
            <p className="text-xs text-muted-foreground">{description}</p>
          )}
        </div>
      </div>
      <div className="divide-y divide-border px-5">{children}</div>
    </section>
  );
}

/** One setting: its label (and what it does, behind the info icon) on the
 *  left, the control on the right, an error under the control. */
export function SettingsRow({
  label,
  hint,
  htmlFor,
  error,
  children,
}: {
  label: string;
  hint?: ReactNode;
  htmlFor?: string;
  error?: string;
  children: ReactNode;
}) {
  return (
    <div className="py-3.5">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <label htmlFor={htmlFor} className="text-sm font-medium text-foreground">
            {label}
          </label>
          {hint && <InfoTip label={label}>{hint}</InfoTip>}
        </div>
        <div className="flex shrink-0 items-center gap-2.5">{children}</div>
      </div>
      {error && (
        <p className="mt-1.5 text-right text-xs text-destructive" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function SettingsSwitch({
  checked,
  onChange,
  disabled,
  "aria-label": ariaLabel,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  disabled?: boolean;
  "aria-label": string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      onClick={() => !disabled && onChange(!checked)}
      disabled={disabled}
      className={cn(
        "relative inline-flex h-5 w-9 shrink-0 rounded-full border-2 border-transparent",
        "transition-colors duration-200",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer",
        checked ? "bg-primary" : "bg-muted",
      )}
    >
      <span
        className={cn(
          "pointer-events-none inline-block size-4 rounded-full bg-white shadow-sm",
          "transition-transform duration-200",
          checked ? "translate-x-4" : "translate-x-0",
        )}
      />
    </button>
  );
}
