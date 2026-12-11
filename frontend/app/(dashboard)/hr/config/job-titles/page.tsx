"use client";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";

import { useState, useEffect, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Search, Plus, Pencil, Trash2, AlertCircle, Loader2, Tag, Scale } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import {
  getJobTitles,
  createJobTitle,
  updateJobTitle,
  deleteJobTitle,
  fetchAllPages,
  bulkDeleteEach,
  getHrSettings,
  updateHrSettings,
  JOB_DESCRIPTION_SECTIONS,
  JOB_DESCRIPTION_SECTION_MAX,
  type JobDescriptionSectionKey,
  type JobTitle,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";
import { SortHeader } from "@/components/shared/SortHeader";
import { useUrlFilters } from "@/lib/use-url-filters";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  BulkDeleteControl,
  ListPager,
  RowCheckbox,
  SelectAllCheckbox,
  pageSlice,
} from "@/components/hr/ListKit";

/** Matches hr_job_titles.name (String(255)). */
const NAME_MAX = 255;
/** Matches JOB_TITLE_DESCRIPTION_MAX in hr/schemas.py. */
const DESCRIPTION_MAX = 255;

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir, page: 1 };

const hasJobDescription = (jt: JobTitle) => JOB_DESCRIPTION_SECTIONS.some(({ key }) => !!jt[key]);

const SORT_ACCESSORS = {
  name: (r: JobTitle) => r.name,
  description: (r: JobTitle) => r.description,
  job_description: (r: JobTitle) => (hasJobDescription(r) ? 1 : 0),
};

// ── Job Title Modal ───────────────────────────────────────────────────────────

function sectionsOf(jt?: JobTitle | null): Record<JobDescriptionSectionKey, string> {
  return Object.fromEntries(
    JOB_DESCRIPTION_SECTIONS.map(({ key }) => [key, jt?.[key] ?? ""]),
  ) as Record<JobDescriptionSectionKey, string>;
}

function JobTitleModal({
  open,
  onClose,
  initial,
  onSaved,
  companyStatement,
}: {
  open: boolean;
  onClose: () => void;
  initial?: JobTitle | null;
  onSaved: () => void;
  /** The company-wide Equal Opportunity Statement this title prints when its own is blank. */
  companyStatement: string | null;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [description, setDescription] = useState(initial?.description ?? "");
  const [sections, setSections] = useState(() => sectionsOf(initial));
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setDescription(initial?.description ?? "");
      setSections(sectionsOf(initial));
      setError(null);
      setFieldErrors({});
    }
  }, [open, initial]);

  const baseline = sectionsOf(initial);
  const dirty =
    open &&
    (name !== (initial?.name ?? "") ||
      description !== (initial?.description ?? "") ||
      JOB_DESCRIPTION_SECTIONS.some(({ key }) => sections[key] !== baseline[key]));
  const { guard, dialog } = useUnsavedChanges(dirty && !submitting);

  async function handleSubmit() {
    if (!name.trim()) { setFieldErrors({ name: "Name is required." }); return; }
    setSubmitting(true);
    setError(null);
    setFieldErrors({});
    const payload = {
      name: name.trim(),
      description: description.trim() || null,
      ...Object.fromEntries(
        JOB_DESCRIPTION_SECTIONS.map(({ key }) => [key, sections[key].trim() || null]),
      ),
    };
    try {
      await (initial ? updateJobTitle(initial.id, payload) : createJobTitle(payload));
      toast("Saved");
      onSaved();
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setError(formErrorFrom(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => guard(onClose)}
      title={initial ? "Edit Job Title" : "New Job Title"}
      maxWidth="max-w-2xl"
    >
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            value={name}
            onChange={(e) => { setName(e.target.value); setFieldErrors((f) => clearField(f, "name")); }}
            placeholder="e.g. Senior Research Scientist"
            disabled={submitting}
            maxLength={NAME_MAX}
            aria-invalid={!!fieldErrors.name}
            autoFocus
          />
          {fieldErrors.name && <p className="text-[11px] text-destructive">{fieldErrors.name}</p>}
        </div>
        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">Description</label>
          <Input
            value={description}
            onChange={(e) => { setDescription(e.target.value); setFieldErrors((f) => clearField(f, "description")); }}
            placeholder="Optional"
            disabled={submitting}
            maxLength={DESCRIPTION_MAX}
            aria-invalid={!!fieldErrors.description}
          />
          {fieldErrors.description && <p className="text-[11px] text-destructive">{fieldErrors.description}</p>}
        </div>

        <div className="space-y-3 border-t border-border pt-4">
          <div>
            <p className="text-xs font-semibold text-foreground">Job Description</p>
            <p className="mt-0.5 text-[11px] text-muted-foreground">
              Every employee with this job title shows and prints this job description.
              Changing it means those employees&apos; signed job descriptions must be signed again.
            </p>
          </div>
          {JOB_DESCRIPTION_SECTIONS.map(({ key, label }) => (
            <div key={key} className="space-y-1.5">
              <label htmlFor={`jt-${key}`} className="text-xs font-medium text-muted-foreground">
                {label}
              </label>
              <textarea
                id={`jt-${key}`}
                value={sections[key]}
                onChange={(e) => {
                  const value = e.target.value;
                  setSections((s) => ({ ...s, [key]: value }));
                  setFieldErrors((f) => clearField(f, key));
                }}
                rows={key === "essential_functions" ? 6 : 3}
                placeholder={key === "equal_opportunity_statement" ? companyStatement ?? undefined : undefined}
                maxLength={JOB_DESCRIPTION_SECTION_MAX}
                disabled={submitting}
                aria-invalid={!!fieldErrors[key]}
                className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-ring"
              />
              {key === "equal_opportunity_statement" && (
                <p className="text-[11px] text-muted-foreground">
                  {companyStatement
                    ? "Leave blank to print the company-wide statement (shown greyed above)."
                    : "Leave blank to print the company-wide statement — none is set yet."}
                </p>
              )}
              {fieldErrors[key] && <p className="text-[11px] text-destructive">{fieldErrors[key]}</p>}
            </div>
          ))}
        </div>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={() => guard(onClose)} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting || (!!initial && !dirty)}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save Changes" : "Create"}
          </Button>
        </div>
      </div>
      {dialog}
    </Modal>
  );
}

// ── Company-wide Equal Opportunity Statement ─────────────────────────────────

function CompanyStatementModal({
  open,
  onClose,
  current,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  current: string | null;
  onSaved: () => void;
}) {
  const [text, setText] = useState(current ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setText(current ?? "");
      setError(null);
    }
  }, [open, current]);

  const dirty = open && text !== (current ?? "");
  const { guard, dialog } = useUnsavedChanges(dirty && !submitting);

  async function handleSubmit() {
    setSubmitting(true);
    setError(null);
    try {
      await updateHrSettings({ equal_opportunity_statement: text.trim() || null });
      toast("Saved");
      onSaved();
    } catch (err) {
      setError(
        fieldErrorsFrom(err).equal_opportunity_statement ??
          formErrorFrom(err, "Couldn't save the statement."),
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={() => guard(onClose)}
      title="Equal Opportunity Statement"
      maxWidth="max-w-2xl"
    >
      <div className="space-y-4">
        <p className="text-xs text-muted-foreground">
          The company-wide statement printed at the end of every job description. A job title
          with its own Equal Opportunity Statement prints that instead. Changing it means
          signed job descriptions that print it must be signed again.
        </p>
        <div className="space-y-1.5">
          <label htmlFor="company-eos" className="text-xs font-medium text-muted-foreground">
            Statement
          </label>
          <textarea
            id="company-eos"
            value={text}
            onChange={(e) => { setText(e.target.value); setError(null); }}
            rows={6}
            maxLength={JOB_DESCRIPTION_SECTION_MAX}
            disabled={submitting}
            aria-invalid={!!error}
            placeholder="e.g. We are an equal opportunity employer…"
            className="w-full resize-y rounded-lg border border-input bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-2 focus:ring-ring"
          />
          {error && <p className="text-[11px] text-destructive">{error}</p>}
        </div>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={() => guard(onClose)} disabled={submitting}>Cancel</Button>
          <Button size="sm" onClick={handleSubmit} disabled={submitting || !dirty}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Save
          </Button>
        </div>
      </div>
      {dialog}
    </Modal>
  );
}

// ── Delete Confirm Modal ──────────────────────────────────────────────────────

function DeleteModal({
  open,
  onClose,
  item,
  onDeleted,
}: {
  open: boolean;
  onClose: () => void;
  item: JobTitle | null;
  onDeleted: () => void;
}) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (open) setError(null); }, [open]);

  async function handleDelete() {
    if (!item) return;
    setDeleting(true);
    try {
      await deleteJobTitle(item.id);
      onDeleted();
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't delete. Please try again."));
    } finally {
      setDeleting(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Delete Job Title">
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}
        <p className="text-sm text-muted-foreground">
          Delete <span className="font-semibold text-foreground">{item?.name}</span>? This cannot be undone.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={deleting}>Cancel</Button>
          <Button
            size="sm"
            className="bg-destructive hover:bg-destructive/90"
            onClick={handleDelete}
            disabled={deleting}
          >
            {deleting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            Delete
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ── Skeleton ──────────────────────────────────────────────────────────────────

function SkeletonRow() {
  return (
    <tr className="border-b border-border animate-pulse">
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-40" /></td>
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-56" /></td>
      <td className="px-4 py-3"><div className="h-3.5 bg-muted rounded w-12" /></td>
      <td className="px-4 py-3"><div className="h-7 bg-muted rounded w-16 ml-auto" /></td>
    </tr>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function JobTitlesPage() {
  return (
    <PermissionGate appId="hr_configuration" action="read" fallback={<AccessDenied />}>
      <JobTitlesPageContent />
    </PermissionGate>
  );
}

function JobTitlesPageContent() {
  const { canCreate, canUpdate, canDelete } = useAppPermissions("hr_configuration");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const qc = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const search = filters.q;
  const sortState = { sort: filters.sort, dir: filters.dir };
  const onSort = (field: string) => setFilters({ ...nextSort(sortState, field), page: 1 });

  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<JobTitle | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<JobTitle | null>(null);
  const [showStatement, setShowStatement] = useState(false);

  const { data: settings } = useQuery({
    queryKey: queryKeys.hr.settings(),
    queryFn: getHrSettings,
    staleTime: 5 * 60 * 1000,
  });
  const companyStatement = settings?.equal_opportunity_statement ?? null;

  const { data: titles = [], isLoading: loading, error: queryError } = useQuery({
    queryKey: queryKeys.hr.jobTitles(),
    queryFn: () => fetchAllPages((p) => getJobTitles({ page: p, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const error = queryError ? (queryError instanceof Error ? queryError.message : "Failed to load job titles.") : null;

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matched = q
      ? titles.filter(
          (t) =>
            t.name.toLowerCase().includes(q) ||
            (t.description ?? "").toLowerCase().includes(q),
        )
      : titles;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, SORT_ACCESSORS);
  }, [titles, search, filters.sort, filters.dir]);

  // Paged on the client — the API returns these small config lists whole.
  const paged = pageSlice(filtered, filters.page);
  const pageIds = paged.rows.map((r) => r.id);

  function handleSaved() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.jobTitles() });
    setShowCreate(false);
    setEditTarget(null);
  }

  function handleDeleted() {
    qc.invalidateQueries({ queryKey: queryKeys.hr.jobTitles() });
    setDeleteTarget(null);
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Configuration</span>
          <span>/</span>
          <span>Job Titles</span>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {canUpdate && (
            <Button
              size="sm"
              variant="outline"
              className="h-8 gap-1.5 text-xs"
              onClick={() => setShowStatement(true)}
              title="The company-wide statement printed on every job description"
            >
              <Scale className="size-3.5" />
              Equal Opportunity Statement
            </Button>
          )}
          {canCreate && (
            <Button size="sm" className="h-8 gap-1.5 text-xs" onClick={() => setShowCreate(true)}>
              <Plus className="size-3.5" />
              New Job Title
            </Button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-auto px-6 py-5">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        <div className="flex items-center justify-between gap-4 mb-4">
          <div className="relative max-w-xs w-full">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground pointer-events-none" />
            <Input
              value={search}
              onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
              placeholder="Search titles…"
              className="pl-8 h-8 text-xs"
            />
          </div>
          <div className="flex items-center gap-3">
          <BulkDeleteControl
            appId="hr_configuration"
            selectedCount={selected.size}
            noun={"job titles"}
            onDelete={() => bulkDeleteEach([...selected], deleteJobTitle)}
            onDone={(outcome) => {
              setSelected(new Set(outcome.failed.map((f) => f.id)));
              qc.invalidateQueries({ queryKey: queryKeys.hr.jobTitles() });
              if (outcome.deleted.length > 0) toast(`${outcome.deleted.length} deleted`);
            }}
          />
          {!loading && (
            <p className="text-xs text-muted-foreground shrink-0">
              {filtered.length} of {titles.length}
            </p>
          )}
          </div>
        </div>

        <div className="rounded-xl border border-border overflow-hidden">
          <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40">
                {canDelete && (
                  <th className="w-8 px-4 py-2.5">
                    <SelectAllCheckbox ids={pageIds} selected={selected} onChange={setSelected} />
                  </th>
                )}
                <th aria-sort={ariaSort("name", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="name" state={sortState} onSort={onSort}>Title</SortHeader>
                </th>
                <th aria-sort={ariaSort("description", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="description" state={sortState} onSort={onSort}>Description</SortHeader>
                </th>
                <th aria-sort={ariaSort("job_description", sortState)} className="text-left px-4 py-2.5 text-xs font-semibold text-muted-foreground">
                  <SortHeader field="job_description" state={sortState} onSort={onSort}>Job Description</SortHeader>
                </th>
                <th className="px-4 py-2.5" />
              </tr>
            </thead>
            <tbody>
              {loading
                ? Array.from({ length: 6 }).map((_, i) => <SkeletonRow key={i} />)
                : paged.rows.map((jt) => (
                    <tr
                      key={jt.id}
                      className="border-b border-border last:border-0 hover:bg-muted/30 transition-colors"
                    >
                      {canDelete && (
                        <td className="px-4 py-3">
                          <RowCheckbox id={jt.id} label={jt.name} selected={selected} onChange={setSelected} />
                        </td>
                      )}
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2.5">
                          <div className="flex items-center justify-center size-7 rounded-lg bg-primary/10 shrink-0">
                            <Tag className="size-3.5 text-primary" />
                          </div>
                          <p className="font-medium text-foreground truncate max-w-[14rem] sm:max-w-xs" title={jt.name}>
                            {jt.name}
                          </p>
                        </div>
                      </td>
                      <td className="px-4 py-3 text-muted-foreground text-xs">
                        {jt.description ? (
                          <p className="truncate max-w-[12rem] sm:max-w-sm" title={jt.description}>
                            {jt.description}
                          </p>
                        ) : (
                          <span className="text-muted-foreground/40">—</span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {hasJobDescription(jt) ? (
                          <span className="rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300">
                            Set
                          </span>
                        ) : (
                          <span className="text-muted-foreground/60">Not set</span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="ghost" size="sm" className="h-7 w-7 p-0"
                            onClick={() => setEditTarget(jt)} title="Edit" aria-label={`Edit ${jt.name}`}
                          >
                            <Pencil className="size-3.5" />
                          </Button>
                          <Button
                            variant="ghost" size="sm"
                            className="h-7 w-7 p-0 hover:text-destructive hover:bg-destructive/5"
                            onClick={() => setDeleteTarget(jt)} title="Delete" aria-label={`Delete ${jt.name}`}
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))
              }
            </tbody>
          </table>
          </div>

          {!loading && filtered.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <Tag className="size-10 text-primary/20" />
              <p className="text-sm font-medium text-foreground">
                {search ? `No results for "${search}"` : "No job titles yet."}
              </p>
            </div>
          )}
        </div>
        {!loading && (
          <ListPager page={paged.page} total={paged.total} onPage={(p) => setFilters({ page: p })} />
        )}
      </div>

      <JobTitleModal
        open={showCreate || editTarget !== null}
        onClose={() => { setShowCreate(false); setEditTarget(null); }}
        initial={editTarget}
        onSaved={handleSaved}
        companyStatement={companyStatement}
      />
      <CompanyStatementModal
        open={showStatement}
        onClose={() => setShowStatement(false)}
        current={companyStatement}
        onSaved={() => {
          qc.invalidateQueries({ queryKey: queryKeys.hr.settings() });
          setShowStatement(false);
        }}
      />
      <DeleteModal
        open={deleteTarget !== null}
        onClose={() => setDeleteTarget(null)}
        item={deleteTarget}
        onDeleted={handleDeleted}
      />
    </div>
  );
}
