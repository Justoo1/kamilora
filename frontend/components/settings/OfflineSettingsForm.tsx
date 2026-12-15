"use client";

/**
 * Settings → Technical → Offline use: whether this organisation's people may
 * set a device up to work with no connection, and how many days a device may
 * go without syncing before it deletes what it downloaded.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CloudOff, Loader2, Save } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SettingsRow, SettingsSection, SettingsSwitch } from "@/components/settings/SettingsSection";
import { useAuth } from "@/context/auth-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { getOfflineSettings, setOfflineSettings, type OfflineSettings } from "@/lib/offline/sync";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

// The same bounds as CompanyOfflineSettings in backend company/schemas.py.
export const MIN_DAYS = 1;
export const MAX_DAYS = 90;
const DAYS = "offline_max_days";
// The backend's 422 handler names the field after its key; the messages here
// are word for word the same, so the person reads one wording either way.
const DAYS_LABEL = "Days a device may go without syncing";

type Draft = { allowed: boolean; days: string };

const draftFrom = (s: OfflineSettings): Draft => ({ allowed: s.offline_allowed, days: String(s.offline_max_days) });

export function validateOfflineDraft(draft: Draft): FieldErrors {
  const text = draft.days.trim();
  if (!text) return { [DAYS]: `${DAYS_LABEL} is required.` };
  if (!/^-?\d+$/.test(text)) {
    return { [DAYS]: /^-?\d*\.\d+$/.test(text) ? `${DAYS_LABEL} must be a whole number.` : `${DAYS_LABEL} must be a number.` };
  }
  const days = Number(text);
  if (days < MIN_DAYS) return { [DAYS]: `${DAYS_LABEL} must be ${MIN_DAYS} or more.` };
  if (days > MAX_DAYS) return { [DAYS]: `${DAYS_LABEL} must be ${MAX_DAYS} or less.` };
  return {};
}

export function OfflineSettingsForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state } = useAuth();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const { data: server, isLoading, isError, refetch } = useQuery({
    queryKey: queryKeys.settings.offline(),
    queryFn: getOfflineSettings,
    enabled: isAdmin,
  });

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirmOff, setConfirmOff] = useState(false);
  const [confirmError, setConfirmError] = useState<unknown>(null);

  // The form starts from what the server holds, and again after each save.
  useEffect(() => {
    if (server) setDraft(draftFrom(server));
  }, [server]);

  const dirty =
    !!draft &&
    !!server &&
    (draft.allowed !== server.offline_allowed || draft.days.trim() !== String(server.offline_max_days));
  const { dialog } = useUnsavedChanges(dirty && !saving);

  if (isAdmin && isError) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
        <p>Couldn&apos;t load the offline settings.</p>
        <Button variant="outline" size="sm" onClick={() => void refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  if (!isAdmin || isLoading || !server || !draft) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }

  const turningOff = server.offline_allowed && !draft.allowed;

  const commit = async () => {
    const body: OfflineSettings = { offline_allowed: draft.allowed, offline_max_days: Number(draft.days.trim()) };
    const saved = await setOfflineSettings(body);
    qc.setQueryData(queryKeys.settings.offline(), saved);
    setDraft(draftFrom(saved));
    setErrors({});
    setFormError(null);
    setConfirmOff(false);
    toast("Saved");
  };

  const handleSave = async () => {
    const found = validateOfflineDraft(draft);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length) return;
    if (turningOff) {
      setConfirmError(null);
      setConfirmOff(true);
      return;
    }
    setSaving(true);
    try {
      await commit();
    } catch (err) {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    } finally {
      setSaving(false);
    }
  };

  const handleConfirm = async () => {
    setSaving(true);
    try {
      await commit();
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      if (Object.keys(fields).length) {
        setErrors(fields);
        setConfirmOff(false);
      } else {
        setConfirmError(err);
      }
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-border bg-card/50 px-6 py-3">
        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
          <span className="font-medium text-foreground">Settings</span>
          <span>/</span>
          <span>Technical</span>
          <span>/</span>
          <span className="truncate">Offline Use</span>
        </nav>
        <div className="flex flex-wrap items-center gap-2">
          {formError && <p className="text-xs text-destructive">{formError}</p>}
          <Button
            size="sm"
            onClick={() => void handleSave()}
            disabled={!dirty || saving}
            title={dirty ? undefined : "Nothing to save"}
            className="h-8 gap-1.5 text-xs"
          >
            {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
            Save Changes
          </Button>
        </div>
      </div>

      <div className="max-w-3xl flex-1 space-y-3 overflow-auto px-4 py-5 sm:px-6">
        <SettingsSection
          icon={CloudOff}
          title="Offline use"
          description="Take registers, enter scores and look up students and classes with no connection."
        >
          <SettingsRow
            label="Allow working offline"
            hint="People set a device up on the Offline page while connected. What it keeps is encrypted under a PIN they choose."
          >
            <SettingsSwitch
              checked={draft.allowed}
              onChange={(on) => {
                setDraft({ ...draft, allowed: on });
                setFormError(null);
              }}
              aria-label="Allow working offline"
            />
          </SettingsRow>
          <SettingsRow
            label={DAYS_LABEL}
            htmlFor={DAYS}
            error={errors[DAYS]}
            hint={`A device that goes longer than this without syncing deletes what it downloaded the next time it is unlocked. Changes waiting to be sent are kept. ${MIN_DAYS} to ${MAX_DAYS} days.`}
          >
            <Input
              id={DAYS}
              type="number"
              inputMode="numeric"
              min={MIN_DAYS}
              max={MAX_DAYS}
              step={1}
              maxLength={2}
              value={draft.days}
              onChange={(e) => {
                setDraft({ ...draft, days: e.target.value });
                setErrors((prev) => clearField(prev, DAYS));
                setFormError(null);
              }}
              aria-invalid={errors[DAYS] ? true : undefined}
              className="h-9 w-20 bg-muted/30 text-right text-sm tabular-nums"
            />
            <span className="text-sm text-muted-foreground">days</span>
          </SettingsRow>
        </SettingsSection>

        <p className="px-1 text-xs text-muted-foreground">
          Turning working offline off deletes the downloaded data on each device the next time it connects.
          Changes already waiting on a device are still sent.
        </p>
        {turningOff && (
          <p role="status" className="px-1 text-xs font-medium text-amber-700 dark:text-amber-400">
            Saving turns working offline off for everyone in your organisation.
          </p>
        )}
      </div>

      <ConfirmDialog
        open={confirmOff}
        title="Turn off working offline?"
        message="Each device set up for offline use deletes what it downloaded the next time it connects, and no new device can be set up. Changes already waiting on a device are still sent."
        confirmLabel="Turn off"
        destructive
        pending={saving}
        error={confirmError}
        onConfirm={() => void handleConfirm()}
        onCancel={() => setConfirmOff(false)}
      />
      {dialog}
    </div>
  );
}
