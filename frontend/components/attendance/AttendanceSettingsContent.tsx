"use client";

/**
 * Attendance settings (Phase 13): how the school takes the register. Once a
 * day, by lesson, or both. Changing it rewrites nothing already taken; the
 * change is kept on the settings' history (Chatter tracks the mode).
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { FormSection, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import {
  ATTENDANCE_MODES,
  ATTENDANCE_MODE_HELP,
  ATTENDANCE_MODE_LABELS,
  SETTINGS_RES_MODEL,
  fetchAttendanceSettings,
  saveAttendanceSettings,
  type AttendanceMode,
} from "@/lib/attendance";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";

function AttendanceSettingsInner() {
  const queryClient = useQueryClient();
  const { data, error, isLoading } = useQuery({
    queryKey: queryKeys.attendance.settings(),
    queryFn: fetchAttendanceSettings,
  });
  // What the reader picked; null = the saved mode.
  const [picked, setPicked] = useState<AttendanceMode | null>(null);
  const mode = picked ?? data?.mode ?? null;
  const dirty = Boolean(data && mode && mode !== data.mode);
  const { guard, dialog } = useUnsavedChanges(dirty);

  const mutation = useMutation({
    mutationFn: (next: AttendanceMode) => saveAttendanceSettings({ mode: next }),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.attendance.settings(), saved);
      setPicked(null);
      // The board, sheets and lessons all read the mode.
      queryClient.invalidateQueries({ queryKey: queryKeys.attendance.all() });
      refreshChatter(SETTINGS_RES_MODEL, saved.id);
      toast("Saved");
    },
  });

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={[{ label: "Attendance", href: "/attendance" }]}
        title="Attendance settings"
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {error && !data ? (
          <div className="m-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the settings.")}
          </div>
        ) : isLoading || !data || !mode ? (
          <div className="p-6">
            <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
          </div>
        ) : (
          <div className="max-w-3xl space-y-6 px-6 py-6">
            <FormSection heading="Taking the register" columns={1}>
              <fieldset className="space-y-2">
                <legend className="sr-only">How the school takes the register</legend>
                {ATTENDANCE_MODES.map((m) => (
                  <label
                    key={m}
                    className={cn(
                      "flex cursor-pointer gap-3 rounded-lg border px-4 py-3",
                      mode === m ? "border-primary bg-primary/5" : "border-border",
                    )}
                  >
                    <input
                      type="radio"
                      name="attendance-mode"
                      value={m}
                      checked={mode === m}
                      onChange={() => {
                        mutation.reset();
                        setPicked(m);
                      }}
                      className="mt-1"
                    />
                    <span>
                      <span className="block text-sm font-medium text-foreground">
                        {ATTENDANCE_MODE_LABELS[m]}
                      </span>
                      <span className="block text-sm text-muted-foreground">
                        {ATTENDANCE_MODE_HELP[m]}
                      </span>
                    </span>
                  </label>
                ))}
              </fieldset>
              <p className="text-sm text-muted-foreground">
                Changing this rewrites nothing already taken. A lesson register is taken by the
                lesson&apos;s teacher, or by an Attendance Manager.
              </p>
              {mutation.error && (
                <p role="alert" className="text-sm text-destructive">
                  {formErrorFrom(mutation.error, "Couldn't save the settings.")}
                </p>
              )}
              <div className="flex flex-wrap gap-2">
                <PrimaryButton
                  onClick={() => mode && mutation.mutate(mode)}
                  disabled={!dirty || mutation.isPending}
                  title={!dirty ? "Nothing has changed yet" : undefined}
                >
                  {mutation.isPending ? "Saving…" : "Save"}
                </PrimaryButton>
                <GhostButton
                  onClick={() =>
                    guard(() => {
                      mutation.reset();
                      setPicked(null);
                    })
                  }
                  disabled={!dirty}
                  title={!dirty ? "Nothing has changed yet" : undefined}
                >
                  Discard
                </GhostButton>
              </div>
            </FormSection>
            <div className="border-t border-border pt-5">
              <Chatter resModel={SETTINGS_RES_MODEL} resId={data.id} />
            </div>
          </div>
        )}
      </div>
      {dialog}
    </div>
  );
}

export function AttendanceSettingsContent() {
  return (
    <PermissionGate appId="attendance" action="configure" fallback={<AccessDenied />}>
      <AttendanceSettingsInner />
    </PermissionGate>
  );
}
