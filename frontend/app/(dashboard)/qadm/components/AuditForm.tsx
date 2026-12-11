"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  createAudit,
  getAuditTypes,
  getInLifeAuditTypes,
  QADM_LIMITS,
  AUDIT_PRIORITY_LABELS,
  type AuditPriority,
} from "@/lib/qadm";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";
import { useSettings } from "@/context/settings-context";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers } from "./qadm-hooks";
import { QadmStudyCombobox, type StudyRef } from "./QadmStudyCombobox";
import { QadmRoomCombobox } from "./QadmRoomCombobox";

function Field({
  label,
  required,
  error,
  children,
}: {
  label: string;
  required?: boolean;
  error?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </span>
      {children}
      {error && <p className="text-xs text-destructive">{error}</p>}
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

const AUDIT_PRIORITIES = Object.entries(AUDIT_PRIORITY_LABELS) as [AuditPriority, string][];

export function AuditForm() {
  const router = useRouter();
  const qc = useQueryClient();

  const { data: auditTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.auditTypes.list(false),
    queryFn: () => getAuditTypes(false),
    staleTime: 5 * 60 * 1000,
  });
  const { data: inLifeAuditTypes = [] } = useQuery({
    queryKey: queryKeys.qadm.inLifeAuditTypes.list(false),
    queryFn: () => getInLifeAuditTypes(false),
    staleTime: 5 * 60 * 1000,
  });

  const [auditType, setAuditType] = useState("");
  const [inLifeAuditType, setInLifeAuditType] = useState("");
  const [study, setStudy] = useState<StudyRef | null>(null);
  const [room, setRoom] = useState<{ id: string; name: string } | null>(null);
  const [scopeDescription, setScopeDescription] = useState("");
  const [leadAuditorId, setLeadAuditorId] = useState("");
  const [scheduledDate, setScheduledDate] = useState("");
  const [priority, setPriority] = useState<AuditPriority>("normal");
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [confirmPastDate, setConfirmPastDate] = useState(false);
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone);
  const { options: userOptions } = useQadmUsers();

  const selectedType = auditTypes.find((t) => t.code === (auditType || auditTypes[0]?.code));
  const isInLife = selectedType?.is_in_life ?? false;

  const { mutate: save, isPending: saving, isSuccess: saved } = useMutation({
    mutationFn: () =>
      createAudit({
        audit_type: auditType || auditTypes[0]?.code || "",
        in_life_audit_type: isInLife ? inLifeAuditType || null : null,
        study_id: isInLife ? null : (study?.id ?? null),
        room_id: isInLife ? (room?.id ?? null) : null,
        scope_description: scopeDescription.trim() || null,
        lead_auditor_id: leadAuditorId || null,
        scheduled_date: scheduledDate || null,
        priority,
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.all() });
      toast(`Audit ${created.audit_number} created`);
      router.push(`/qadm/audits/${created.id}`);
    },
    onError: (err) => {
      setConfirmPastDate(false);
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const dirty =
    !!auditType ||
    !!study ||
    !!room ||
    scopeDescription.trim() !== "" ||
    leadAuditorId !== "" ||
    scheduledDate !== "" ||
    priority !== "normal";
  const { guard, dialog } = useUnsavedChanges(dirty && !saving && !saved);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!auditType && !auditTypes[0]) {
      setFieldErrors({ audit_type: "Audit type is required." });
      return;
    }
    setFieldErrors({});
    setFormError(null);
    if (scheduledDate && scheduledDate < today) {
      setConfirmPastDate(true);
      return;
    }
    save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      <QadmDetailHeader
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Audits", href: "/qadm/audits" },
        ]}
        title="New Audit"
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

        <SectionCard title="Audit Scope">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Audit Type" required error={fieldErrors.audit_type}>
              <SearchableSelect
                value={auditType || auditTypes[0]?.code || ""}
                onChange={(v) => {
                  setAuditType(v);
                  setInLifeAuditType("");
                  setFieldErrors((er) => clearField(er, "audit_type"));
                }}
                options={auditTypes.map((t) => ({ value: t.code, label: t.name }))}
              />
            </Field>

            {isInLife ? (
              <Field label="Room">
                <QadmRoomCombobox value={room} onChange={setRoom} />
              </Field>
            ) : (
              <Field label="Study">
                <QadmStudyCombobox value={study} onChange={setStudy} />
              </Field>
            )}

            {isInLife && (
              <Field label="In-Life Audit Type" error={fieldErrors.in_life_audit_type}>
                <SearchableSelect
                  value={inLifeAuditType}
                  onChange={setInLifeAuditType}
                  options={[
                    { value: "", label: "Unspecified" },
                    ...inLifeAuditTypes.map((t) => ({ value: t.code, label: t.name })),
                  ]}
                  placeholder="Unspecified"
                />
              </Field>
            )}

            <Field label="Lead Auditor" error={fieldErrors.lead_auditor_id}>
              <SearchableSelect
                value={leadAuditorId}
                onChange={setLeadAuditorId}
                options={userOptions(leadAuditorId)}
                placeholder="Unassigned"
              />
            </Field>

            <Field label="Scheduled Date" error={fieldErrors.scheduled_date}>
              <input
                type="date"
                aria-label="Scheduled date"
                value={scheduledDate}
                onChange={(e) => setScheduledDate(e.target.value)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              />
              {scheduledDate && scheduledDate < today && (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  This date is in the past — the audit will show as overdue.
                </p>
              )}
            </Field>

            <Field label="Priority">
              <select
                aria-label="Priority"
                value={priority}
                onChange={(e) => setPriority(e.target.value as AuditPriority)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              >
                {AUDIT_PRIORITIES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>

            <div className="sm:col-span-2">
              <Field label="Scope Description" error={fieldErrors.scope_description}>
                <textarea
                  aria-label="Scope description"
                  value={scopeDescription}
                  maxLength={QADM_LIMITS.longText}
                  onChange={(e) => {
                    setScopeDescription(e.target.value);
                    setFieldErrors((er) => clearField(er, "scope_description"));
                  }}
                  rows={3}
                  placeholder="What this audit covers…"
                  className={cn(
                    "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground",
                    "placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary w-full",
                  )}
                />
              </Field>
            </div>
          </div>
        </SectionCard>
      </div>

      <ConfirmDialog
        open={confirmPastDate}
        title="Scheduled date is in the past"
        message="This audit will be overdue as soon as it is created. Save it anyway?"
        confirmLabel="Save anyway"
        destructive={false}
        pending={saving}
        onConfirm={() => save()}
        onCancel={() => setConfirmPastDate(false)}
      />
      {dialog}
    </form>
  );
}
