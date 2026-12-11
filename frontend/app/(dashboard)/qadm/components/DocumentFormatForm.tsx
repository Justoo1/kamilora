"use client";

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  createDocumentFormat,
  getDocumentFormatTypes,
  getDocumentFormatType,
  searchDocumentOwners,
} from "@/lib/qadm";
import { fetchStudy } from "@/lib/study-radar";
import { getPartner } from "@/lib/partners";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers } from "./qadm-hooks";
import { QadmStudyCombobox, type StudyRef } from "./QadmStudyCombobox";

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

export function DocumentFormatForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state: authState } = useAuth();
  const currentUserName =
    authState.status === "authenticated"
      ? (authState.user.full_name ?? authState.user.email)
      : "—";

  const [study, setStudy] = useState<StudyRef | null>(null);
  const [formatTypeId, setFormatTypeId] = useState("");
  const [dmOwnerId, setDmOwnerId] = useState("");
  const [qaOwnerId, setQaOwnerId] = useState("");
  const [sdOwnerId, setSdOwnerId] = useState("");
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(new Set());
  const [tasksInitializedForType, setTasksInitializedForType] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [formatTypeError, setFormatTypeError] = useState<string | null>(null);
  const { settings, formatDate } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const { userName: directoryName } = useQadmUsers();

  const { data: formatTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.documentFormatTypes.list(false),
    queryFn: () => getDocumentFormatTypes(false),
    staleTime: 5 * 60 * 1000,
  });

  // Full detail (incl. task templates + standard time frame) for whichever
  // format type is currently selected — the list query above is deliberately
  // narrow, so this is a second fetch rather than a field already in hand.
  const { data: formatType } = useQuery({
    queryKey: queryKeys.qadm.documentFormatTypes.detail(formatTypeId),
    queryFn: () => getDocumentFormatType(formatTypeId),
    enabled: !!formatTypeId,
  });

  const activeTemplates = useMemo(
    () => (formatType?.tasks ?? []).filter((t) => t.is_active).sort((a, b) => a.sequence - b.sequence),
    [formatType],
  );

  // Pre-check every template for the newly selected format type — mirrors
  // legacy's defaults, but the user can still uncheck any before saving
  // instead of every active template being forced onto the record. Reset
  // during render (not an effect) the moment a *different* format type's
  // data arrives, keyed by id so switching back to a cached type re-fires.
  if (formatType && formatType.id !== tasksInitializedForType) {
    setTasksInitializedForType(formatType.id);
    setSelectedTaskIds(new Set(activeTemplates.map((t) => t.id)));
  } else if (!formatType && tasksInitializedForType !== null) {
    setTasksInitializedForType(null);
    setSelectedTaskIds(new Set());
  }

  // Same rule as the API: company "today" + the type's time frame.
  const suggestedDueDate = useMemo(() => {
    if (!formatType) return null;
    const [y, m, d] = today.split("-").map(Number);
    const due = new Date(Date.UTC(y, m - 1, d + formatType.standard_time_frame_days));
    return formatDate(due.toISOString().slice(0, 10));
  }, [formatType, today, formatDate]);

  // Study Director/Coordinator/Client/GLP are derived from the linked
  // Study, not entered here — same reasoning as the detail page.
  const { data: study_detail } = useQuery({
    queryKey: queryKeys.studyRadar.studies.detail(study?.id ?? ""),
    queryFn: () => fetchStudy(study!.id),
    enabled: !!study,
    retry: false,
  });

  const { data: client } = useQuery({
    queryKey: queryKeys.partners.detail(study_detail?.client_id ?? ""),
    queryFn: () => getPartner(study_detail!.client_id as string),
    enabled: !!study_detail?.client_id,
    retry: false,
  });

  // DM/QA/SD Owner options are narrowed to who actually holds that review
  // permission — see lib/qadm.ts::searchDocumentOwners.
  const { data: dmOwnerOptions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentOwners("dm"),
    queryFn: () => searchDocumentOwners("dm"),
    staleTime: 5 * 60 * 1000,
  });
  const { data: qaOwnerOptions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentOwners("qa"),
    queryFn: () => searchDocumentOwners("qa"),
    staleTime: 5 * 60 * 1000,
  });
  const { data: sdOwnerOptions = [] } = useQuery({
    queryKey: queryKeys.qadm.documentOwners("sd"),
    queryFn: () => searchDocumentOwners("sd"),
    staleTime: 5 * 60 * 1000,
  });

  const userName = (id: string | null | undefined) => directoryName(id, "—");

  const { mutate: save, isPending: saving, isSuccess: saved } = useMutation({
    mutationFn: () =>
      createDocumentFormat({
        study_id: study?.id ?? null,
        format_type_id: formatTypeId,
        dm_owner_id: dmOwnerId || null,
        qa_owner_id: qaOwnerId || null,
        sd_owner_id: sdOwnerId || null,
        task_template_ids: Array.from(selectedTaskIds),
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.documentFormats.all() });
      toast(`${created.production_number} created`);
      router.push(`/qadm/document-formats/${created.id}`);
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setFormatTypeError(fields.format_type_id ?? null);
      setFormError(formErrorFrom(err));
    },
  });

  const dirty = !!formatTypeId || !!study || !!dmOwnerId || !!qaOwnerId || !!sdOwnerId;
  const { guard, dialog } = useUnsavedChanges(dirty && !saving && !saved);
  const ownerOptions = (list: { id: string; full_name: string | null; email: string }[]) => [
    { value: "", label: "Unassigned" },
    ...list.map((u) => ({ value: u.id, label: u.full_name || u.email })),
  ];

  function toggleTask(taskId: string) {
    // Required tasks always come with the record — the API adds them back
    // regardless (QADM-BUG-01), so the box can't be unchecked here either.
    if (activeTemplates.find((t) => t.id === taskId)?.is_required) return;
    setSelectedTaskIds((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      return next;
    });
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!formatTypeId) {
      setFormatTypeError("Format type is required.");
      return;
    }
    if (formatType && activeTemplates.length === 0) {
      setFormatTypeError(
        `'${formatType.name}' has no checklist tasks. Add tasks to this format type first.`,
      );
      return;
    }
    setFormatTypeError(null);
    setFormError(null);
    save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      <QadmDetailHeader
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Document Formats", href: "/qadm/document-formats" },
        ]}
        title="New Document Format"
        actions={
          <>
            <button
              type="button"
              onClick={() => guard(() => router.back())}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </>
        }
      />

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {formError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        )}

        <SectionCard title="Document Scope">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Format Type" required>
              <SearchableSelect
                value={formatTypeId}
                onChange={(v) => {
                  setFormatTypeId(v);
                  setFormatTypeError(null);
                }}
                options={formatTypes.map((ft) => ({ value: ft.id, label: ft.name }))}
                placeholder="Select a format type…"
              />
              {formatTypeError && <p className="text-xs text-destructive">{formatTypeError}</p>}
              {formatTypes.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No format types configured yet — add one under Configuration ▸ Document Format
                  Types.
                </p>
              )}
            </Field>

            <Field label="Study">
              <QadmStudyCombobox value={study} onChange={setStudy} />
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Timeline &amp; Context">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">Date Created</p>
              <p className="text-foreground">{formatDate(today)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Due Date</p>
              <p className="text-foreground">
                {suggestedDueDate ?? "Select a format type to compute"}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Created By</p>
              <p className="text-foreground">{currentUserName}</p>
            </div>
            {study_detail && (
              <>
                <div>
                  <p className="text-xs text-muted-foreground">Client</p>
                  <p className="text-foreground">{client?.name ?? "—"}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Study Director</p>
                  <p className="text-foreground">{userName(study_detail.study_director_id)}</p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Study Coordinator</p>
                  <p className="text-foreground">
                    {userName(study_detail.study_coordinator_id)}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">GLP</p>
                  <p className="text-foreground">{study_detail.is_glp ? "Yes" : "No"}</p>
                </div>
              </>
            )}
          </div>
        </SectionCard>

        {formatTypeId && (
          <SectionCard title="Checklist Tasks">
            <div className="py-3 flex flex-col gap-1">
              {activeTemplates.length === 0 ? (
                <p className="py-1 text-sm text-destructive">
                  This format type has no checklist tasks, so a record can&apos;t be created from
                  it. Add tasks under Configuration ▸ Document Format Types first.
                </p>
              ) : (
                <>
                  <p className="text-xs text-muted-foreground pb-1">
                    Pre-checked from this format type&apos;s defaults — uncheck optional tasks
                    this record doesn&apos;t need. Required tasks (*) always apply.
                  </p>
                  {activeTemplates.map((t) => (
                    <label
                      key={t.id}
                      className="flex items-center gap-2 py-1.5 text-sm text-foreground cursor-pointer"
                    >
                      <input
                        type="checkbox"
                        checked={t.is_required || selectedTaskIds.has(t.id)}
                        disabled={t.is_required}
                        title={t.is_required ? "Required tasks always apply." : undefined}
                        onChange={() => toggleTask(t.id)}
                        className="size-3.5 rounded border-border"
                      />
                      {t.name}
                      {t.is_required && (
                        <span className="text-destructive" title="Required">
                          *
                        </span>
                      )}
                    </label>
                  ))}
                </>
              )}
            </div>
          </SectionCard>
        )}

        <SectionCard title="Owners">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-3 gap-4">
            <Field label="DM Owner">
              <SearchableSelect
                value={dmOwnerId}
                onChange={setDmOwnerId}
                options={ownerOptions(dmOwnerOptions)}
                placeholder="Unassigned"
              />
              <p className="text-[11px] text-muted-foreground">
                Only people who hold the DM review permission are listed.
              </p>
              {dmOwnerOptions.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No one holds the Document Management review permission yet.
                </p>
              )}
            </Field>

            <Field label="QA Owner">
              <SearchableSelect
                value={qaOwnerId}
                onChange={setQaOwnerId}
                options={ownerOptions(qaOwnerOptions)}
                placeholder="Unassigned"
              />
              <p className="text-[11px] text-muted-foreground">
                Only people who hold the QA review permission are listed.
              </p>
              {qaOwnerOptions.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No one holds the Quality Assurance review permission yet.
                </p>
              )}
            </Field>

            <Field label="SD Owner">
              <SearchableSelect
                value={sdOwnerId}
                onChange={setSdOwnerId}
                options={ownerOptions(sdOwnerOptions)}
                placeholder="Unassigned"
              />
              <p className="text-[11px] text-muted-foreground">
                Only people who hold the SD review permission are listed.
              </p>
              {sdOwnerOptions.length === 0 && (
                <p className="text-xs text-muted-foreground">
                  No one holds the Study Director review permission yet.
                </p>
              )}
            </Field>
          </div>
        </SectionCard>
      </div>
      {dialog}
    </form>
  );
}
