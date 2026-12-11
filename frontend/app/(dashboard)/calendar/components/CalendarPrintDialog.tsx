"use client";

import { useState } from "react";
import { AlertCircle, Download, Printer } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { fetchCalendarEventsPdf } from "@/lib/calendar";

const fieldClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/**
 * Printable "Calendar Events" report — legacy parity for Odoo's
 * `calendar.print.wizard`. Lives on the Calendar side (not Facility's) since
 * it's a generic listing of any CalendarEvent, seeded with the currently
 * visible range but editable before generating.
 */
export function CalendarPrintDialog({
  open,
  onClose,
  initialDateFrom,
  initialDateTo,
  currentUserId,
}: {
  open: boolean;
  onClose: () => void;
  initialDateFrom: string;
  initialDateTo: string;
  currentUserId: string;
}) {
  const [dateFrom, setDateFrom] = useState(initialDateFrom);
  const [dateTo, setDateTo] = useState(initialDateTo);
  const [justMine, setJustMine] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  async function generate(inline: boolean) {
    setError(null);
    // All problems at once, under their fields (CB-01 / CB-18).
    const errors: FieldErrors = {};
    if (!dateFrom) errors.date_from = "From is required.";
    if (!dateTo) errors.date_to = "To is required.";
    if (dateFrom && dateTo && dateTo < dateFrom) {
      errors.date_to = "To must be on or after From.";
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;
    setBusy(true);
    try {
      const blob = await fetchCalendarEventsPdf(
        {
          date_from: dateFrom,
          date_to: dateTo,
          user_id: justMine ? currentUserId : undefined,
        },
        inline,
      );
      const url = URL.createObjectURL(blob);
      if (inline) {
        window.open(url, "_blank", "noopener");
      } else {
        const link = document.createElement("a");
        link.href = url;
        link.download = "calendar-events.pdf";
        link.click();
      }
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      setFieldErrors(fieldErrorsFrom(e));
      setError(formErrorFrom(e, "That report could not be generated."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Print Calendar">
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap gap-4">
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-muted-foreground">From</span>
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => {
                setDateFrom(e.target.value);
                setError(null);
                setFieldErrors((prev) => clearField(clearField(prev, "date_from"), "date_to"));
              }}
              aria-invalid={!!fieldErrors.date_from}
              className={fieldClass}
            />
            {fieldErrors.date_from && (
              <span role="alert" className="text-destructive">
                {fieldErrors.date_from}
              </span>
            )}
          </label>
          <label className="flex flex-col gap-1 text-xs">
            <span className="text-muted-foreground">To</span>
            <input
              type="date"
              value={dateTo}
              min={dateFrom || undefined}
              onChange={(e) => {
                setDateTo(e.target.value);
                setError(null);
                setFieldErrors((prev) => clearField(prev, "date_to"));
              }}
              aria-invalid={!!fieldErrors.date_to}
              className={fieldClass}
            />
            {fieldErrors.date_to && (
              <span role="alert" className="text-destructive">
                {fieldErrors.date_to}
              </span>
            )}
          </label>
        </div>

        <label className="flex items-center gap-2 text-xs text-foreground">
          <input
            type="checkbox"
            checked={justMine}
            onChange={(e) => setJustMine(e.target.checked)}
            className="size-3.5 rounded border-border"
          />
          Just my events (organizing or attending)
        </label>

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="mt-1 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => generate(false)}
            disabled={busy}
            className="flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
          >
            <Download className="size-3.5" />
            Download
          </button>
          <button
            type="button"
            onClick={() => generate(true)}
            disabled={busy}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            <Printer className="size-3.5" />
            {busy ? "Generating…" : "Open"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
