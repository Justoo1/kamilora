"use client";

import { Palette, Plus, Trash2 } from "lucide-react";

/** A colour-scheme row while the reservation it belongs to does not exist yet.
 * `_key` is a client-side identity for React, exactly as `LineItem._key` is. */
export interface ColorRow {
  _key: string;
  study_number: string;
  color: string;
}

/** Legacy's picker defaulted to nothing in particular; a mid blue reads well on
 * both scheduler chip themes and is a valid `#RRGGBB` the backend will accept. */
export const DEFAULT_STUDY_COLOR = "#3b82f6";

export function newColorRow(studyNumber: string): ColorRow {
  return {
    _key: crypto.randomUUID(),
    study_number: studyNumber,
    color: DEFAULT_STUDY_COLOR,
  };
}

const inputClass =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/**
 * Draft colour-scheme rows for the *create* form. The reservation has no id yet,
 * so nothing can be posted here — the parent form saves these rows immediately
 * after `createReservation` returns (see `ReservationFormContent`).
 *
 * Study number is pre-filled from the reservation's own but stays editable: the
 * backend looks colours up by study number as text, company-wide, so colouring a
 * related study from here is legitimate.
 */
export function ColorSchemeEditor({
  rows,
  onChange,
  defaultStudyNumber,
}: {
  rows: ColorRow[];
  onChange: (rows: ColorRow[]) => void;
  defaultStudyNumber: string;
}) {
  function updateRow(key: string, patch: Partial<ColorRow>) {
    onChange(rows.map((r) => (r._key === key ? { ...r, ...patch } : r)));
  }

  return (
    <div className="flex flex-col gap-2">
      {rows.length === 0 && (
        <p className="text-xs text-muted-foreground">
          Give this study a colour to tint its blocks on the Scheduled view.
        </p>
      )}

      {rows.map((row) => (
        <div key={row._key} className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={row.study_number}
            onChange={(e) => updateRow(row._key, { study_number: e.target.value })}
            placeholder="Study number"
            className={`${inputClass} flex-1 min-w-[140px]`}
          />
          <input
            type="color"
            value={row.color}
            onChange={(e) => updateRow(row._key, { color: e.target.value })}
            aria-label="Study colour"
            className="size-8 shrink-0 cursor-pointer rounded-lg border border-border bg-background p-0.5"
          />
          <span className="font-mono text-xs uppercase text-muted-foreground">
            {row.color}
          </span>
          <button
            type="button"
            onClick={() => onChange(rows.filter((r) => r._key !== row._key))}
            className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
          >
            <Trash2 className="size-3.5" />
          </button>
        </div>
      ))}

      <button
        type="button"
        onClick={() => onChange([...rows, newColorRow(defaultStudyNumber)])}
        className="flex items-center gap-1.5 self-start rounded-lg border border-dashed border-border px-3 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground hover:border-foreground/30 transition-colors"
      >
        <Plus className="size-3.5" />
        Add Colour
      </button>
    </div>
  );
}

/** Read-only swatch + study number, shared by the form's draft rows and the
 * detail page's saved list so the two read identically. */
export function ColorSwatch({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-2 text-sm text-foreground">
      <span
        style={{ backgroundColor: color }}
        className="size-4 shrink-0 rounded border border-border"
      />
      <Palette className="size-3.5 shrink-0 text-muted-foreground" />
      {label}
    </span>
  );
}
