"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, RotateCcw, Save, Timer } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import {
  SettingsRow,
  SettingsSection,
  SettingsSwitch,
} from "@/components/settings/SettingsSection";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  getSessionSettings,
  previewSessionSettings,
  updateSessionSettings,
  type SessionLimitField,
  type SessionLimitValues,
  type SessionSettings,
  type SessionSettingsPreview,
  type SessionSettingsUpdate,
} from "@/lib/session-settings";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { PRODUCT_NAME } from "@/lib/product";

// Bounds — the same as SessionSettingsUpdate in backend auth/schemas.py.
const BOUNDS: Record<SessionLimitField, { min: number; max: number; unit: string }> = {
  idle_timeout_minutes: { min: 5, max: 1440, unit: "minutes" },
  idle_warning_seconds: { min: 10, max: 600, unit: "seconds" },
  max_session_hours: { min: 1, max: 720, unit: "hours" },
};

const LABELS: Record<SessionLimitField, string> = {
  idle_timeout_minutes: "Idle timeout",
  idle_warning_seconds: "Idle warning",
  max_session_hours: "Maximum session",
};

// What a switch turns back on to when the field has no number of its own
// (its default is "off").
const ON_FALLBACK = { idle_timeout_minutes: 30, max_session_hours: 24 };

const FIELDS: SessionLimitField[] = [
  "idle_timeout_minutes",
  "idle_warning_seconds",
  "max_session_hours",
];

type Draft = {
  idleOn: boolean;
  maxOn: boolean;
  text: Record<SessionLimitField, string>;
};

function draftFrom(values: SessionLimitValues, defaults: SessionLimitValues): Draft {
  const shown = (field: "idle_timeout_minutes" | "max_session_hours") =>
    String(values[field] || defaults[field] || ON_FALLBACK[field]);
  return {
    idleOn: values.idle_timeout_minutes > 0,
    maxOn: values.max_session_hours > 0,
    text: {
      idle_timeout_minutes: shown("idle_timeout_minutes"),
      idle_warning_seconds: String(values.idle_warning_seconds),
      max_session_hours: shown("max_session_hours"),
    },
  };
}

function whole(text: string): number | null {
  return /^\d+$/.test(text.trim()) ? Number(text.trim()) : null;
}

/** The value each field would save: 0 for a switch that is off. NaN when the
 *  box holds something that is not a whole number. */
function valuesOf(draft: Draft): Record<SessionLimitField, number> {
  const num = (field: SessionLimitField) => whole(draft.text[field]) ?? Number.NaN;
  return {
    idle_timeout_minutes: draft.idleOn ? num("idle_timeout_minutes") : 0,
    idle_warning_seconds: num("idle_warning_seconds"),
    max_session_hours: draft.maxOn ? num("max_session_hours") : 0,
  };
}

function validate(draft: Draft): FieldErrors {
  const values = valuesOf(draft);
  const errors: FieldErrors = {};
  const inRange = (field: SessionLimitField) => {
    const { min, max, unit } = BOUNDS[field];
    const value = values[field];
    if (Number.isNaN(value)) {
      errors[field] = `${LABELS[field]} must be a whole number.`;
    } else if (value < min || value > max) {
      errors[field] = `${LABELS[field]} must be between ${min.toLocaleString("en-US")} and ${max.toLocaleString("en-US")} ${unit}.`;
    }
  };
  if (draft.idleOn) {
    inRange("idle_timeout_minutes");
    inRange("idle_warning_seconds");
    if (
      !errors.idle_timeout_minutes &&
      !errors.idle_warning_seconds &&
      values.idle_warning_seconds >= values.idle_timeout_minutes * 60
    ) {
      errors.idle_warning_seconds = "Idle warning must be shorter than the idle timeout.";
    }
  }
  if (draft.maxOn) inRange("max_session_hours");
  return errors;
}

/** What to send: only fields that change, and a value equal to the default as
 *  null, so the field goes on following the environment. */
function changesOf(draft: Draft, server: SessionSettings): SessionSettingsUpdate {
  const values = valuesOf(draft);
  const update: SessionSettingsUpdate = {};
  for (const field of FIELDS) {
    // With the idle timeout off the warning does nothing; leave it as stored.
    if (field === "idle_warning_seconds" && !draft.idleOn) continue;
    const value = values[field];
    if (Number.isNaN(value)) continue;
    const next = value === server.defaults[field] ? null : value;
    const stored = server.customized.includes(field) ? server[field] : null;
    if (next !== stored) update[field] = next;
  }
  return update;
}

function plural(n: number, one: string, many: string) {
  return `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;
}

export default function SessionManagementPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state, refreshUser } = useAuth();
  const { formatDateTime } = useSettings();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const { data: server, isLoading } = useQuery({
    queryKey: queryKeys.settings.sessionLimits(),
    queryFn: getSessionSettings,
    enabled: isAdmin,
  });

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState<{
    preview: SessionSettingsPreview;
    update: SessionSettingsUpdate;
  } | null>(null);
  const [confirmError, setConfirmError] = useState<unknown>(null);

  // The form starts from what the server holds, and again after each save.
  useEffect(() => {
    if (server) setDraft(draftFrom(server, server.defaults));
  }, [server]);

  const update = useMemo(
    () => (draft && server ? changesOf(draft, server) : {}),
    [draft, server],
  );
  const dirty = Object.keys(update).length > 0;
  const { dialog } = useUnsavedChanges(dirty);

  if (!isAdmin || isLoading || !server || !draft) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }

  const values = valuesOf(draft);

  const setText = (field: SessionLimitField, text: string) => {
    setDraft({ ...draft, text: { ...draft.text, [field]: text } });
    setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };

  const setSwitch = (field: "idle_timeout_minutes" | "max_session_hours", on: boolean) => {
    const key = field === "idle_timeout_minutes" ? "idleOn" : "maxOn";
    const text = { ...draft.text };
    if (on && !whole(text[field])) {
      text[field] = String(server.defaults[field] || ON_FALLBACK[field]);
    }
    setDraft({ ...draft, [key]: on, text });
    setErrors((prev) =>
      clearField(field === "idle_timeout_minutes" ? clearField(prev, "idle_warning_seconds") : prev, field),
    );
    setFormError(null);
  };

  const resetField = (field: SessionLimitField) => {
    const fallback = server.defaults[field];
    if (field === "idle_warning_seconds") {
      setText(field, String(fallback));
      return;
    }
    const key = field === "idle_timeout_minutes" ? "idleOn" : "maxOn";
    setDraft({
      ...draft,
      [key]: fallback > 0,
      text: { ...draft.text, [field]: String(fallback || ON_FALLBACK[field]) },
    });
    setErrors((prev) => clearField(prev, field));
  };

  const commit = async (changes: SessionSettingsUpdate) => {
    const saved = await updateSessionSettings(changes);
    qc.setQueryData(queryKeys.settings.sessionLimits(), saved);
    setDraft(draftFrom(saved, saved.defaults));
    setErrors({});
    setConfirm(null);
    toast("Saved");
    // This tab applies the new limits at once; others at their next renewal.
    void refreshUser();
  };

  const showError = (err: unknown) => {
    setErrors(fieldErrorsFrom(err));
    setFormError(formErrorFrom(err));
  };

  const handleSave = async () => {
    const found = validate(draft);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) return;
    setSaving(true);
    try {
      const preview = await previewSessionSettings(update);
      if (preview.sessions_ending > 0) {
        setConfirmError(null);
        setConfirm({ preview, update });
        return;
      }
      await commit(update);
    } catch (err) {
      showError(err);
    } finally {
      setSaving(false);
    }
  };

  const handleConfirm = async () => {
    if (!confirm) return;
    setSaving(true);
    try {
      await commit(confirm.update);
    } catch (err) {
      setConfirmError(err);
    } finally {
      setSaving(false);
    }
  };

  const resetButton = (field: SessionLimitField) => {
    if (Number.isNaN(values[field]) || values[field] === server.defaults[field]) return null;
    const fallback = server.defaults[field];
    const shown = fallback === 0 ? "off" : plural(fallback, BOUNDS[field].unit.slice(0, -1), BOUNDS[field].unit);
    return (
      <button
        type="button"
        onClick={() => resetField(field)}
        aria-label={`Reset ${LABELS[field]} to the default (${shown})`}
        title={`Reset to the default (${shown})`}
        className="inline-flex size-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <RotateCcw className="size-3.5" aria-hidden="true" />
      </button>
    );
  };

  // Keeps the boxes in one column whether or not a row has a switch or ↺.
  const slot = "inline-flex w-9 justify-center";

  const numberBox = (field: SessionLimitField) => (
    <>
      <Input
        id={field}
        type="number"
        inputMode="numeric"
        min={BOUNDS[field].min}
        max={BOUNDS[field].max}
        step={1}
        value={draft.text[field]}
        onChange={(e) => setText(field, e.target.value)}
        aria-invalid={errors[field] ? true : undefined}
        className="h-9 w-20 text-right text-sm tabular-nums bg-muted/30"
      />
      <span className="w-14 text-sm text-muted-foreground">{BOUNDS[field].unit}</span>
      <span className="inline-flex w-7 justify-center">{resetButton(field)}</span>
    </>
  );

  const defaultOf = (field: SessionLimitField) => {
    const value = server.defaults[field];
    if (value === 0) return "off";
    return plural(value, BOUNDS[field].unit.slice(0, -1), BOUNDS[field].unit);
  };

  const preview = confirm?.preview;
  const n = preview?.sessions_ending ?? 0;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Technical</span>
          <span>/</span>
          <span>Session Management</span>
        </nav>
        <div className="flex items-center gap-2">
          {formError && <p className="text-xs text-destructive">{formError}</p>}
          <Button
            size="sm"
            onClick={handleSave}
            disabled={!dirty || saving}
            title={dirty ? undefined : "Nothing to save"}
            className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-white"
          >
            {saving ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
            Save Changes
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 sm:px-6 py-5 space-y-3 max-w-3xl">
        <SettingsSection icon={Timer} title="Session limits">
          <SettingsRow
            label="Idle timeout"
            htmlFor="idle_timeout_minutes"
            error={errors.idle_timeout_minutes}
            hint={`Signs a user out after this long with no keyboard, mouse or touch in any ${PRODUCT_NAME} tab. Default: ${defaultOf("idle_timeout_minutes")}.`}
          >
            <span className={slot}>
              <SettingsSwitch
                checked={draft.idleOn}
                onChange={(on) => setSwitch("idle_timeout_minutes", on)}
                aria-label="Idle timeout on"
              />
            </span>
            {draft.idleOn ? numberBox("idle_timeout_minutes") : <OffSlots />}
          </SettingsRow>

          {draft.idleOn && (
            <SettingsRow
              label="Idle warning"
              htmlFor="idle_warning_seconds"
              error={errors.idle_warning_seconds}
              hint={`How long the “Are you still there?” countdown shows before sign-out. Default: ${defaultOf("idle_warning_seconds")}.`}
            >
              <span className={slot} />
              {numberBox("idle_warning_seconds")}
            </SettingsRow>
          )}

          <SettingsRow
            label="Maximum session"
            htmlFor="max_session_hours"
            error={errors.max_session_hours}
            hint={`Signs a user out this long after they signed in, however active they are. Default: ${defaultOf("max_session_hours")}.`}
          >
            <span className={slot}>
              <SettingsSwitch
                checked={draft.maxOn}
                onChange={(on) => setSwitch("max_session_hours", on)}
                aria-label="Maximum session on"
              />
            </span>
            {draft.maxOn ? numberBox("max_session_hours") : <OffSlots />}
          </SettingsRow>
        </SettingsSection>

        {server.updated_by_name && server.updated_at && (
          <p className="px-1 text-xs text-muted-foreground">
            Last changed by {server.updated_by_name}, {formatDateTime(server.updated_at)}
          </p>
        )}
      </div>

      <ConfirmDialog
        open={confirm !== null}
        title={`End ${plural(n, "session", "sessions")}?`}
        message={`${plural(n, "signed-in session is", "signed-in sessions are")} past the new limits${preview?.includes_you ? ", including yours" : ""}. ${n === 1 ? "It ends" : "They end"} within ${plural(preview?.ends_within_minutes ?? 0, "minute", "minutes")}.`}
        confirmLabel={`Save and end ${plural(n, "session", "sessions")}`}
        destructive
        pending={saving}
        error={confirmError}
        onConfirm={handleConfirm}
        onCancel={() => setConfirm(null)}
      />
      {dialog}
    </div>
  );
}

/** Where the number, unit and ↺ sit when a switch is off, so the switches
 *  line up with the rows that have a box. */
function OffSlots() {
  return (
    <>
      <span className="w-20 text-right text-sm text-muted-foreground">Off</span>
      <span className="w-14" />
      <span className="w-7" />
    </>
  );
}
