"use client";

/**
 * The template form's Variables panel (Nii, 2026-10-16): the variables the
 * Word file asks for, in three columns (2026-10-17) — the variable, the field
 * it shows, and that field's value for the record. The Value column only
 * shows once there is a record to read: with none picked it would be a dash
 * on every row (Nii, 2026-10-17: "its not looking good").
 *
 * Built for the people who write the templates, who know what each word is
 * for but are not technical (Nii, 2026-10-17: "make it very easy … and that
 * doesnt mean showing everything"):
 *
 * - It opens on what needs attention: the variables the document cannot fill
 *   as written — a name of the file's own (`{{Client_Name}}`) or one with a
 *   space or symbol (`{{MSA Date}}`). The ones that already match fold into
 *   one line, shown on request.
 * - Words a list fills for each of its items (`{{co.name}}` inside a list)
 *   are not shown: there is nothing to decide about them.
 * - Under each variable, the sentence it sits in in the document, so whoever
 *   wrote it recognises it at once.
 * - Plain words, and few of them (Nii, 2026-10-17: "trim away all the fats …
 *   letting the user focus on resolving the issue at hand").
 *
 * Save waits until each one is answered. A close name is preselected and
 * marked Suggested. The values are the record's, as the export would print
 * them; the stored Word file is never changed.
 */

import { useState } from "react";
import { AlertTriangle, Check, ChevronDown, ChevronRight, X } from "lucide-react";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import type { FieldInfo } from "@/lib/document-management";

/** The select's value for "Leave empty" ("" is the empty select). */
const LEAVE_EMPTY = "__leave_empty__";

const BASE_NAME = /^[A-Za-z_]\w*/;

/** The Value column: what the record prints for a field. */
function Value({ text, loading }: { text: string | undefined; loading: boolean }) {
  if (loading) return <span className="text-muted-foreground">…</span>;
  if (text === undefined) return <span className="text-muted-foreground">—</span>;
  if (text === "") return <em className="text-muted-foreground">blank</em>;
  return (
    <span className="line-clamp-3 break-words" title={text}>
      {text}
    </span>
  );
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** The sentence a variable sits in, the variable itself in bold. */
function Snippet({ text, tag }: { text: string; tag: string }) {
  const name = escapeRegExp(tag);
  const pattern = new RegExp(
    `(\\{\\{\\s*(?:(?:p|r|tr|tc)\\s+)?${name}\\s*\\}\\}|\\{%[^%]*?\\bin\\s+${name}(?=[\\s%|-])[^%]*?%\\})`,
  );
  const parts = text.split(pattern);
  return (
    <p className="col-span-full pl-5 text-[12px] italic text-muted-foreground" data-testid="snippet">
      {"“"}
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <strong key={i} className="font-semibold not-italic text-foreground">
            {part}
          </strong>
        ) : (
          <span key={i}>{part}</span>
        ),
      )}
      {"”"}
    </p>
  );
}

/** Variable, Field, Value: the field (a picker, for one to choose) gets the
 *  most room. Without a record, Variable and Field only. */
const COLUMNS_WITH_VALUES = "grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_minmax(0,1fr)] items-start gap-x-3 gap-y-1";
const COLUMNS_NO_VALUES = "grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] items-start gap-x-3 gap-y-1";

const HEADING = "text-[11px] font-semibold uppercase tracking-wide text-muted-foreground";

export function VariablesPanel({
  tags,
  open,
  loopSources,
  fields,
  tagMap,
  suggested,
  snippets,
  knownFields,
  onMap,
  values,
  withValues,
  valuesNote,
  readOnly,
  onClose,
  valuesFrom,
}: {
  /** Every variable in the file, in order. */
  tags: string[];
  /** The ones needing attention: unknown names, then tags that do not parse. */
  open: string[];
  loopSources: string[];
  fields: FieldInfo[];
  /** tag → field key, or "" for Leave empty; a tag not in it is unanswered. */
  tagMap: Record<string, string>;
  /** Tags whose current answer is the preselected suggestion. */
  suggested: Set<string>;
  /** tag → the text around its first use in the file. */
  snippets: Record<string, string>;
  /** Matching tag → its field, from the file check; without one, a tag's
   *  field is found by its name. */
  knownFields?: Record<string, { key: string; label: string }>;
  onMap: (tag: string, key: string | null) => void;
  /** The record's values by field key; null until they are read. */
  values: Record<string, string> | null;
  /** A record is picked and can be read: the Value column shows. */
  withValues: boolean;
  /** Why the record's values cannot be shown (a refusal), if they cannot. */
  valuesNote: string | null;
  readOnly: boolean;
  onClose: () => void;
  /** The Preview with picker, on a default (it has no Record to read). */
  valuesFrom?: React.ReactNode;
}) {
  const byKey = new Map(fields.map((f) => [f.key, f]));
  // The field a matching variable shows: as the file check found it
  // (numbered fields included), else by its name among the document's fields.
  const fieldOf = (tag: string): { key: string; label: string } | undefined => {
    if (knownFields) return knownFields[tag];
    const field = byKey.get(tag.match(BASE_NAME)?.[0] ?? tag);
    return field ? { key: field.key, label: field.label } : undefined;
  };
  const unanswered = open.filter((t) => !(t in tagMap));
  // Those that match, less the words a list fills for each of its items.
  const matching = tags.filter((t) => !open.includes(t) && fieldOf(t));
  // Folded while anything needs attention, open when nothing does, unless
  // the person has chosen.
  const [shownByChoice, setShownByChoice] = useState<boolean | null>(null);
  const showMatching = shownByChoice ?? open.length === 0;
  const COLUMNS = withValues ? COLUMNS_WITH_VALUES : COLUMNS_NO_VALUES;
  const loading = withValues && values === null;

  const summary =
    open.length === 0
      ? `All ${matching.length} match`
      : unanswered.length > 0
        ? `${unanswered.length} to resolve`
        : "All resolved";

  return (
    <aside
      aria-label="Variables"
      className="flex flex-col gap-3 rounded-lg border border-border bg-muted/20 p-4 md:sticky md:top-4 md:max-h-[calc(100vh-9rem)] md:self-start"
    >
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Variables</h3>
          <p
            className={unanswered.length > 0 ? "text-[12px] text-amber-700" : "text-[12px] text-muted-foreground"}
            role="status"
          >
            {summary}
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close variables"
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      {valuesFrom}
      {valuesNote && <p className="text-[12px] text-muted-foreground">{valuesNote}</p>}

      <div className={`${COLUMNS} border-b border-border pb-1.5 ${HEADING}`}>
        <span>Variable</span>
        <span>Field</span>
        {withValues && <span>Value</span>}
      </div>
      <div className="flex min-h-0 flex-col overflow-y-auto">
        {open.length > 0 && (
          <>
            <ul className="flex flex-col divide-y divide-border">
              {open.map((tag, i) => {
                const loop = loopSources.includes(tag);
                const options = [
                  { value: LEAVE_EMPTY, label: "Leave empty" },
                  ...fields
                    .filter((f) => (loop ? f.kind === "list" : f.kind !== "list"))
                    .map((f) => ({ value: f.key, label: f.label })),
                ];
                const answer = tagMap[tag];
                const id = `dm-map-${i}`;
                return (
                  <li key={tag} className={`${COLUMNS} py-2`}>
                    <label htmlFor={id} className="flex min-w-0 items-start gap-2 pt-2 text-[13px]">
                      {answer === undefined ? (
                        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                      ) : (
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                      )}
                      <span className="min-w-0">
                        <code className="break-all text-[12px]">{loop ? `List: ${tag}` : `{{${tag}}}`}</code>
                        {suggested.has(tag) && <span className="block text-[11px] text-sky-700">Suggested</span>}
                      </span>
                    </label>
                    <div className="min-w-0">
                      <SearchableSelect
                        id={id}
                        value={answer === undefined ? "" : answer === "" ? LEAVE_EMPTY : answer}
                        onChange={(v) => onMap(tag, v === LEAVE_EMPTY ? "" : v || null)}
                        options={options}
                        placeholder="Choose a field"
                        searchPlaceholder="Search fields…"
                        disabled={readOnly}
                      />
                    </div>
                    {withValues && (
                      <p className="min-w-0 pt-2 text-[12px]">
                        {answer === "" ? (
                          <span className="text-muted-foreground">Empty</span>
                        ) : answer === undefined ? null : (
                          <Value text={values?.[answer]} loading={loading} />
                        )}
                      </p>
                    )}
                    {snippets[tag] && <Snippet text={snippets[tag]} tag={tag} />}
                  </li>
                );
              })}
            </ul>
          </>
        )}

        {matching.length > 0 && (
          <div className={open.length > 0 ? "mt-2 border-t border-border pt-2" : ""}>
            {open.length > 0 && (
              <button
                type="button"
                onClick={() => setShownByChoice(!showMatching)}
                aria-expanded={showMatching}
                className="flex items-center gap-1 text-[12px] font-medium text-primary hover:underline"
              >
                {showMatching ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                {`${showMatching ? "Hide" : "Show"} ${matching.length} that ${matching.length === 1 ? "matches" : "match"}`}
              </button>
            )}
            {showMatching && (
              <ul className="flex flex-col divide-y divide-border">
                {matching.map((tag) => {
                  const field = fieldOf(tag)!;
                  return (
                    <li key={tag} className={`${COLUMNS} py-2`}>
                      <p className="flex min-w-0 items-start gap-2 text-[13px]">
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" />
                        <code className="min-w-0 break-all text-[12px]">
                          {loopSources.includes(tag) || byKey.get(field.key)?.kind === "list"
                            ? `List: ${tag}`
                            : `{{${tag}}}`}
                        </code>
                      </p>
                      <p className="min-w-0 text-[13px]">{field.label}</p>
                      {withValues && (
                        <p className="min-w-0 text-[12px]">
                          <Value text={values?.[field.key]} loading={loading} />
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
