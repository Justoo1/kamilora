"use client";

/**
 * Pieces the Fees screens share: the bill state pill, the reason dialog
 * (cancelling a bill, voiding a receipt), the student picker, an error
 * banner, and opening the PDFs and spreadsheets Fees produces.
 */

import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";

import { openPdf, saveBlob } from "@/components/exams/files";
import { ErpTextarea, Field, GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { apiClient } from "@/lib/api-client";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import {
  BILL_STATE_LABELS,
  BILL_STATE_TONE,
  FEE_LIMITS,
  type BillState,
} from "@/lib/fees";
import { queryKeys } from "@/lib/query-keys";
import { fetchStudentOptions } from "@/lib/school";
import { cn } from "@/lib/utils";

export function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

export function ErrorBanner({ children, className }: { children: React.ReactNode; className?: string }) {
  if (!children) return null;
  return (
    <div
      role="alert"
      className={cn(
        "rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive",
        className,
      )}
    >
      {children}
    </div>
  );
}

/** A bill's state; with `overdue`, an Overdue tag beside it. */
export function BillStatePill({ state, overdue }: { state: BillState; overdue?: boolean }) {
  const pill = <StatusPill tone={BILL_STATE_TONE[state]}>{BILL_STATE_LABELS[state]}</StatusPill>;
  if (!overdue) return pill;
  return (
    <span className="inline-flex items-center gap-1">
      {pill}
      <span className="rounded-md bg-destructive/10 px-1.5 py-0.5 text-xs font-medium text-destructive">
        Overdue
      </span>
    </span>
  );
}

/** Open a PDF the API serves (a path under the API base) in a new tab. */
export function openApiPdf(path: string): Promise<void> {
  return openPdf(() => apiClient.getBlob(path));
}

/** Download a file the API serves. */
export async function downloadApiFile(path: string, filename: string): Promise<void> {
  const blob = await apiClient.getBlob(path);
  saveBlob(blob, filename);
}

/** A required reason, then the action: cancelling a bill, voiding a receipt.
 *  The server's refusal (a bill with payments on it…) shows as given. */
export function ReasonDialog<T>({
  title,
  intro,
  confirmLabel,
  pendingLabel,
  onSubmit,
  onDone,
  onClose,
}: {
  title: string;
  intro: React.ReactNode;
  confirmLabel: string;
  pendingLabel: string;
  onSubmit: (reason: string) => Promise<T>;
  onDone: (result: T) => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => onSubmit(reason.trim()),
    onSuccess: onDone,
    onError: (err) => setError(fieldErrorsFrom(err).reason ?? null),
  });

  const submit = () => {
    if (!reason.trim()) {
      setError("Reason is required.");
      return;
    }
    mutation.mutate();
  };

  const banner = mutation.error ? formErrorFrom(mutation.error, "Couldn't do that.") : null;

  return (
    <Modal open onClose={onClose} title={title} maxWidth="max-w-lg">
      <div className="space-y-4">
        <div className="text-sm text-muted-foreground">{intro}</div>
        <ErrorBanner>{banner}</ErrorBanner>
        <Field label="Reason" required>
          <ErpTextarea
            rows={3}
            maxLength={FEE_LIMITS.reason}
            value={reason}
            autoFocus
            onChange={(e) => {
              setReason(e.target.value);
              setError(null);
            }}
          />
          <FieldError message={error ?? undefined} />
        </Field>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Back
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? pendingLabel : confirmLabel}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

export interface PickedStudent {
  id: string;
  student_number: string;
  full_name: string;
}

/** Search students by name or number (the school's student options, 20 at
 *  a time) and pick one. Shows the pick with a way to change it. */
export function StudentPicker({
  id,
  value,
  onChange,
  disabled,
}: {
  id?: string;
  value: PickedStudent | null;
  onChange: (student: PickedStudent | null) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 250);
    return () => clearTimeout(t);
  }, [text]);

  const params = { q: q || undefined, limit: 20 };
  const { data, isFetching } = useQuery({
    queryKey: queryKeys.school.students.options(params),
    queryFn: () => fetchStudentOptions(params),
    enabled: open && !value,
  });

  if (value) {
    return (
      <div className="flex h-9 items-center justify-between gap-2 rounded-md bg-muted/70 px-3 text-sm">
        <span className="truncate" id={id}>
          {value.full_name} <span className="text-muted-foreground">· {value.student_number}</span>
        </span>
        {!disabled && (
          <button
            type="button"
            aria-label="Choose another student"
            title="Choose another student"
            onClick={() => {
              onChange(null);
              setText("");
              setOpen(true);
            }}
            className="rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="size-3.5" aria-hidden="true" />
          </button>
        )}
      </div>
    );
  }

  const rows = data ?? [];
  return (
    <div className="relative">
      <input
        id={id}
        type="search"
        value={text}
        disabled={disabled}
        maxLength={FEE_LIMITS.search}
        placeholder="Search by name or student number…"
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        className="h-9 w-full rounded-md border border-transparent bg-muted/70 px-3 text-sm placeholder:text-muted-foreground/70 focus:border-ring focus:bg-card focus:outline-none focus:ring-1 focus:ring-ring"
      />
      {open && (
        <ul
          role="listbox"
          className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-md border border-border bg-card py-1 shadow-lg"
        >
          {rows.map((s) => (
            <li key={s.id}>
              <button
                type="button"
                role="option"
                aria-selected={false}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => {
                  onChange({ id: s.id, student_number: s.student_number, full_name: s.full_name });
                  setOpen(false);
                }}
                className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm hover:bg-muted"
              >
                <span className="truncate">{s.full_name}</span>
                <span className="shrink-0 text-xs text-muted-foreground">
                  {s.student_number}
                  {s.current_class ? ` · ${s.current_class}` : ""}
                </span>
              </button>
            </li>
          ))}
          {rows.length === 0 && (
            <li className="px-3 py-1.5 text-sm text-muted-foreground">
              {isFetching || data === undefined ? "Searching…" : "No students match."}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
