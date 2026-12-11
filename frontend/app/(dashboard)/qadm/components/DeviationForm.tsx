"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import {
  createDeviation,
  QADM_LIMITS,
  DEVIATION_RECORD_TYPE_LABELS,
  type DeviationRecordType,
  type RoomLookupItem,
} from "@/lib/qadm";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { QadmDetailHeader } from "./QadmDetailHeader";
import { QadmStudyCombobox, type StudyRef } from "./QadmStudyCombobox";
import { QadmRoomCombobox } from "./QadmRoomCombobox";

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

export function DeviationForm() {
  const router = useRouter();
  const qc = useQueryClient();

  const [recordType, setRecordType] = useState<DeviationRecordType>("deviation");
  const [description, setDescription] = useState("");
  const [study, setStudy] = useState<StudyRef | null>(null);
  const [room, setRoom] = useState<RoomLookupItem | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [descriptionError, setDescriptionError] = useState<string | null>(null);

  const { mutate: save, isPending: saving, isSuccess: saved } = useMutation({
    mutationFn: () =>
      createDeviation({
        record_type: recordType,
        description: description.trim(),
        study_id: study?.id ?? null,
        room_id: room?.id ?? null,
      }),
    onSuccess: (created) => {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.deviations.all() });
      toast(`${created.deviation_number} created`);
      router.push(`/qadm/deviations/${created.id}`);
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      setDescriptionError(fields.description ?? null);
      setFormError(
        formErrorFrom(err) ??
          (Object.keys(fields).some((k) => k !== "description")
            ? Object.values(fields).join(" ")
            : null),
      );
    },
  });

  const dirty = description.trim() !== "" || !!study || !!room;
  const { guard, dialog } = useUnsavedChanges(dirty && !saving && !saved);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!description.trim()) {
      setDescriptionError("Description is required.");
      return;
    }
    setDescriptionError(null);
    setFormError(null);
    save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      <QadmDetailHeader
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Deviations", href: "/qadm/deviations" },
        ]}
        title="New Deviation / NCR"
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

        <SectionCard title="Record Type">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Type" required>
              <select
                aria-label="Record type"
                value={recordType}
                onChange={(e) => setRecordType(e.target.value as DeviationRecordType)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
              >
                {Object.entries(DEVIATION_RECORD_TYPE_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Context">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Study">
              <QadmStudyCombobox value={study} onChange={setStudy} />
            </Field>
            <Field label="Room">
              <QadmRoomCombobox value={room} onChange={setRoom} />
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Description">
          <div className="py-4 grid grid-cols-1 gap-4">
            <Field label="Description" required>
              <textarea
                aria-label="Description"
                value={description}
                maxLength={QADM_LIMITS.longText}
                onChange={(e) => {
                  setDescription(e.target.value);
                  setDescriptionError(null);
                }}
                rows={4}
                placeholder="Describe what happened…"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
              />
              {descriptionError && <p className="text-xs text-destructive">{descriptionError}</p>}
            </Field>
          </div>
        </SectionCard>
      </div>
      {dialog}
    </form>
  );
}
