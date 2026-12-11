"use client";

/**
 * The comment bank: sentences the class teacher and the head can put on a
 * term report, each for a range of averages (both ends included). "Fill
 * comments" on a class's term reports picks, for each student, an active
 * comment whose range holds their average. One tab per kind; search, sort
 * and the tab live in the URL. Adding and editing happen in a dialog.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pencil, Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { sanitizeDecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  CheckField,
  ErpInput,
  ErpSelect,
  ErpTextarea,
  Field,
  FilterCheck,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  TabRow,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import {
  COMMENT_KINDS,
  COMMENT_KIND_LABELS,
  EXM_LIMITS,
  createCommentTemplate,
  deleteCommentTemplate,
  formatMark,
  listCommentTemplates,
  updateCommentTemplate,
  type CommentKind,
  type CommentTemplate,
  type CommentTemplateInput,
} from "@/lib/exams";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = {
  kind: "class_teacher",
  q: "",
  inactive: false,
  sort: "",
  dir: "asc" as SortDir,
};

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

interface Draft {
  kind: CommentKind;
  min_average: string;
  max_average: string;
  body: string;
  is_active: boolean;
}

/** "70 – 79.99", a template's range of averages. */
export const rangeText = (t: { min_average: number; max_average: number }) =>
  `${formatMark(t.min_average)} – ${formatMark(t.max_average)}`;

const draftFrom = (t: CommentTemplate | null, kind: CommentKind): Draft =>
  t
    ? {
        kind: t.kind,
        min_average: formatMark(t.min_average),
        max_average: formatMark(t.max_average),
        body: t.body,
        is_active: t.is_active,
      }
    : { kind, min_average: "", max_average: "", body: "", is_active: true };

/** Every problem with a draft at once, in the API's field names. */
export function templateProblems(d: Draft): FieldErrors {
  const out: FieldErrors = {};
  const check = (field: "min_average" | "max_average", label: string) => {
    const raw = d[field].trim();
    if (!raw) out[field] = `${label} is required.`;
    else if (Number.isNaN(Number(raw))) out[field] = `${label} must be a number.`;
    else if (Number(raw) > 100) out[field] = `${label} must be 100 or less.`;
  };
  check("min_average", "Lowest average");
  check("max_average", "Highest average");
  if (!out.min_average && !out.max_average && Number(d.max_average) < Number(d.min_average)) {
    out.max_average = "Highest average must be at least the lowest average.";
  }
  if (!d.body.trim()) out.body = "Comment is required.";
  return out;
}

function TemplateDialog({
  template,
  kind,
  onClose,
}: {
  /** null = a new template. */
  template: CommentTemplate | null;
  kind: CommentKind;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const initial = useMemo(() => draftFrom(template, kind), [template, kind]);
  const [draft, setDraft] = useState<Draft>(initial);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const dirty = JSON.stringify(draft) !== JSON.stringify(initial);

  const mutation = useMutation({
    mutationFn: () => {
      const body: CommentTemplateInput = {
        kind: draft.kind,
        min_average: Number(draft.min_average),
        max_average: Number(draft.max_average),
        body: draft.body.trim(),
        is_active: draft.is_active,
      };
      return template ? updateCommentTemplate(template.id, body) : createCommentTemplate(body);
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["exams", "comment-templates"] });
      toast("Saved");
      onClose();
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the comment."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const patch = (p: Partial<Draft>, field: string) => {
    setDraft((d) => ({ ...d, ...p }));
    setErrors((prev) => clearField(prev, field));
  };

  const save = (e: React.FormEvent) => {
    e.preventDefault();
    const next = templateProblems(draft);
    setErrors(next);
    setFormError(null);
    if (Object.keys(next).length) return;
    mutation.mutate();
  };

  return (
    <>
      <Modal
        open
        title={template ? "Edit comment" : "New comment"}
        onClose={() => guard(onClose)}
        maxWidth="max-w-lg"
      >
        <form onSubmit={save} className="flex flex-col gap-4">
          {formError && (
            <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {formError}
            </div>
          )}
          <Field label="For" required>
            <ErpSelect
              value={draft.kind}
              onChange={(e) => patch({ kind: e.target.value as CommentKind }, "kind")}
            >
              {COMMENT_KINDS.map((k) => (
                <option key={k} value={k}>
                  {COMMENT_KIND_LABELS[k]}
                </option>
              ))}
            </ErpSelect>
            <FieldError message={errors.kind} />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Lowest average" required>
              <ErpInput
                inputMode="decimal"
                value={draft.min_average}
                placeholder="70"
                onChange={(e) =>
                  patch(
                    { min_average: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) },
                    "min_average",
                  )
                }
              />
              <FieldError message={errors.min_average} />
            </Field>
            <Field label="Highest average" required>
              <ErpInput
                inputMode="decimal"
                value={draft.max_average}
                placeholder="79.99"
                onChange={(e) =>
                  patch(
                    { max_average: sanitizeDecimalInput(e.target.value, { decimalPlaces: 2 }) },
                    "max_average",
                  )
                }
              />
              <FieldError message={errors.max_average} />
            </Field>
          </div>
          <Field label="Comment" required>
            <ErpTextarea
              rows={4}
              value={draft.body}
              maxLength={EXM_LIMITS.comment}
              autoFocus
              onChange={(e) => patch({ body: e.target.value }, "body")}
            />
            <p className="text-right text-xs tabular-nums text-muted-foreground">
              {draft.body.length} / {EXM_LIMITS.comment}
            </p>
            <FieldError message={errors.body} />
          </Field>
          <CheckField
            label="Active"
            help="Inactive comments are kept but never picked when filling comments."
            checked={draft.is_active}
            onChange={(v) => patch({ is_active: v }, "is_active")}
          />
          <div className="flex justify-end gap-2">
            <GhostButton onClick={() => guard(onClose)}>Cancel</GhostButton>
            <PrimaryButton
              type="submit"
              disabled={mutation.isPending || (template !== null && !dirty)}
              title={template !== null && !dirty ? "Nothing has changed yet" : undefined}
            >
              {mutation.isPending ? "Saving…" : "Save"}
            </PrimaryButton>
          </div>
        </form>
      </Modal>
      {dialog}
    </>
  );
}

function CommentBankInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("exams").has("configure");
  const kind: CommentKind = (COMMENT_KINDS as string[]).includes(filters.kind)
    ? (filters.kind as CommentKind)
    : "class_teacher";

  /** undefined = closed, null = new, else the template being edited. Keyed
   *  by `editorKey` so the dialog starts afresh every time it opens. */
  const [editing, setEditing] = useState<CommentTemplate | null | undefined>(undefined);
  const [editorKey, setEditorKey] = useState(0);
  const [toDelete, setToDelete] = useState<CommentTemplate | null>(null);

  const { data: templates, error } = useQuery({
    queryKey: queryKeys.exams.commentTemplates({ include_inactive: true }),
    queryFn: () => listCommentTemplates({ include_inactive: true }),
  });

  const counts = useMemo(() => {
    const out: Record<CommentKind, number> = { class_teacher: 0, head: 0 };
    for (const t of templates ?? []) if (t.is_active || filters.inactive) out[t.kind] += 1;
    return out;
  }, [templates, filters.inactive]);

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    const matched = (templates ?? []).filter(
      (t) =>
        t.kind === kind &&
        (filters.inactive || t.is_active) &&
        (!q || t.body.toLowerCase().includes(q)),
    );
    if (!filters.sort) {
      // Highest averages first, as a report reads from the top.
      return [...matched].sort((a, b) => b.max_average - a.max_average || b.min_average - a.min_average);
    }
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      min_average: (t) => t.min_average,
      max_average: (t) => t.max_average,
      body: (t) => t.body,
      is_active: (t) => t.is_active,
    });
  }, [templates, kind, filters.q, filters.inactive, filters.sort, filters.dir]);

  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteCommentTemplate(id),
    onSuccess: () => {
      setToDelete(null);
      queryClient.invalidateQueries({ queryKey: ["exams", "comment-templates"] });
      toast("Deleted");
    },
  });

  const open = (t: CommentTemplate | null) => {
    setEditorKey((k) => k + 1);
    setEditing(t);
  };

  return (
    <>
      <ListPage
        title="Comment bank"
        crumbs={[{ label: "Exams", href: "/exams" }]}
        actions={
          canConfigure ? (
            <PrimaryButton onClick={() => open(null)}>New Comment</PrimaryButton>
          ) : undefined
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search comments…"
              aria-label="Search comments"
              maxLength={EXM_LIMITS.search}
              value={filters.q}
              onChange={(e) => setFilters({ q: e.target.value })}
            />
            <FilterCheck
              label="Show inactive"
              checked={filters.inactive}
              onChange={(v) => setFilters({ inactive: v })}
            />
          </>
        }
      >
        <TabRow
          tabs={COMMENT_KINDS.map((k) => ({
            key: k,
            label: `${COMMENT_KIND_LABELS[k]} (${counts[k]})`,
          }))}
          value={kind}
          onChange={(k) => setFilters({ kind: k })}
        />
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the comment bank.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          &quot;Fill comments&quot; on a class&apos;s term reports gives each student an active{" "}
          {COMMENT_KIND_LABELS[kind].toLowerCase()} comment whose range holds their average. Where
          several fit, they are shared out in turn.
        </p>
        <ListTable
          minWidth="min-w-[760px]"
          head={
            <>
              <SortableTh field="min_average" state={sortState} onSort={onSort}>
                Averages
              </SortableTh>
              <SortableTh field="body" state={sortState} onSort={onSort}>
                Comment
              </SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>
                Status
              </SortableTh>
              <Th className="w-0">
                <span className="sr-only">Actions</span>
              </Th>
            </>
          }
        >
          {rows.map((t) => (
            <Tr key={t.id}>
              <Td className="whitespace-nowrap tabular-nums">{rangeText(t)}</Td>
              <Td className="max-w-[40rem]">
                <p className="line-clamp-2" title={t.body}>
                  {t.body}
                </p>
              </Td>
              <Td>
                {t.is_active ? (
                  <StatusPill tone="good">Active</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Inactive</StatusPill>
                )}
              </Td>
              <Td>
                {canConfigure && (
                  <div className="flex items-center justify-end gap-1">
                    <button
                      type="button"
                      aria-label={`Edit the comment for ${rangeText(t)}`}
                      title="Edit"
                      onClick={() => open(t)}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete the comment for ${rangeText(t)}`}
                      title="Delete"
                      onClick={() => {
                        deleteMutation.reset();
                        setToDelete(t);
                      }}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                )}
              </Td>
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={4} align="center">
                <span className="text-muted-foreground">
                  {templates === undefined && !error
                    ? "Loading comments…"
                    : filters.q
                      ? "No comment matches this search."
                      : `No ${COMMENT_KIND_LABELS[kind].toLowerCase()} comments yet.`}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      {editing !== undefined && (
        <TemplateDialog
          key={editorKey}
          template={editing}
          kind={kind}
          onClose={() => setEditing(undefined)}
        />
      )}
      <ConfirmDialog
        open={toDelete !== null}
        title="Delete this comment?"
        message={
          toDelete ? (
            <>
              &quot;{toDelete.body}&quot; ({rangeText(toDelete)}) is removed from the bank. Reports
              it was already put on keep their text.
            </>
          ) : null
        }
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
    </>
  );
}

export function CommentBank() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <CommentBankInner />
    </PermissionGate>
  );
}
