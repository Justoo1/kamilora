"use client";

import { useState, type ReactNode } from "react";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { isRichTextEmpty } from "@/lib/rich-text";
import type { VersionCreateInput } from "@/lib/sop-tracker";

type SectionKey = keyof Omit<VersionCreateInput, "reason_for_change">;

const SECTIONS: { key: SectionKey; label: string; required?: boolean }[] = [
  { key: "content", label: "Purpose & Scope", required: true },
  { key: "definitions", label: "Definitions" },
  { key: "safety", label: "Safety" },
  { key: "equipment_and_materials", label: "Equipment & Materials" },
  { key: "references", label: "References" },
  { key: "attachments_appendices", label: "Attachments & Appendices" },
];

type SectionState = Record<SectionKey, string>;

const EMPTY: SectionState = {
  content: "",
  definitions: "<p>N/A</p>",
  safety: "<p>N/A</p>",
  equipment_and_materials: "<p>N/A</p>",
  references: "<p>N/A</p>",
  attachments_appendices: "<p>N/A</p>",
};

/** Coerce an empty editor to a benign non-empty value (the API requires each
 * section to be a non-empty string; an empty TipTap doc renders as "N/A"). */
function coerce(html: string): string {
  return isRichTextEmpty(html) ? "<p>N/A</p>" : html;
}

/**
 * The shared compose form for a new version: 6 rich-text sections + an optional
 * change reason. Used by both "New SOP" and "New revision" pages. The `header`
 * slot lets the New SOP page inject the document name/type fields above.
 */
export function VersionComposer({
  initial,
  reasonInitial = "",
  header,
  submitLabel,
  submitting,
  error,
  onSubmit,
  onCancel,
}: {
  initial?: Partial<SectionState>;
  reasonInitial?: string;
  header?: ReactNode;
  submitLabel: string;
  submitting: boolean;
  error?: string | null;
  onSubmit: (values: VersionCreateInput) => void;
  onCancel: () => void;
}) {
  const [sections, setSections] = useState<SectionState>({ ...EMPTY, ...initial });
  const [reason, setReason] = useState(reasonInitial);
  const [localError, setLocalError] = useState<string | null>(null);

  function update(key: SectionKey, html: string) {
    setSections((prev) => ({ ...prev, [key]: html }));
  }

  function submit() {
    if (isRichTextEmpty(sections.content)) {
      setLocalError("Purpose & Scope is required.");
      return;
    }
    setLocalError(null);
    onSubmit({
      content: coerce(sections.content),
      definitions: coerce(sections.definitions),
      safety: coerce(sections.safety),
      equipment_and_materials: coerce(sections.equipment_and_materials),
      references: coerce(sections.references),
      attachments_appendices: coerce(sections.attachments_appendices),
      reason_for_change: reason.trim() || undefined,
    });
  }

  return (
    <div className="space-y-5 max-w-4xl">
      {header}

      {SECTIONS.map((s) => (
        <div key={s.key} className="space-y-1.5">
          <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            {s.label}
            {s.required && <span className="text-destructive"> *</span>}
          </label>
          <RichTextEditor
            value={sections[s.key]}
            onChange={(html) => update(s.key, html)}
            disabled={submitting}
            minHeightClass="min-h-[6rem]"
            placeholder={s.required ? "Describe the purpose and scope…" : "Optional"}
          />
        </div>
      ))}

      <div className="space-y-1.5">
        <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Reason for change
        </label>
        <textarea
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          disabled={submitting}
          rows={2}
          placeholder="e.g. Biennial review, no changes"
          className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
        />
      </div>

      {(error || localError) && (
        <p className="text-sm text-destructive">{error || localError}</p>
      )}

      <div className="flex justify-end gap-2 sticky bottom-0 bg-background/80 backdrop-blur py-3 -mx-4 px-4 border-t border-border">
        <Button variant="outline" size="sm" onClick={onCancel} disabled={submitting}>
          Cancel
        </Button>
        <Button size="sm" onClick={submit} disabled={submitting}>
          {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
          {submitLabel}
        </Button>
      </div>
    </div>
  );
}
