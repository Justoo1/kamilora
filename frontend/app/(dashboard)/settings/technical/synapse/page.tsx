"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { BellRing, Loader2, Save, ShieldCheck, Sparkles, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  SettingsRow,
  SettingsSection,
  SettingsSwitch,
} from "@/components/settings/SettingsSection";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  REMINDER_MINUTES,
  RETENTION_DAYS,
  type SynapseAdminSettings,
  channelTitle,
  fetchAdminSettings,
  fetchLegalHolds,
  updateAdminSettings,
} from "@/lib/synapse";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

type Draft = {
  retentionOn: boolean;
  retentionDays: string;
  remindersOn: boolean;
  reminderMinutes: string;
  aiOn: boolean;
};

const DEFAULT_DAYS = "365";
const DEFAULT_MINUTES = "60";

function draftFrom(s: SynapseAdminSettings): Draft {
  return {
    retentionOn: s.message_retention_days != null,
    retentionDays: String(s.message_retention_days ?? DEFAULT_DAYS),
    remindersOn: s.reply_reminder_minutes != null,
    reminderMinutes: String(s.reply_reminder_minutes ?? DEFAULT_MINUTES),
    aiOn: s.ai_catchup_enabled,
  };
}

const whole = (text: string) => (/^\d+$/.test(text.trim()) ? Number(text.trim()) : null);

function validate(d: Draft): FieldErrors {
  const errors: FieldErrors = {};
  const check = (
    on: boolean,
    text: string,
    field: string,
    label: string,
    { min, max }: { min: number; max: number },
    unit: string,
  ) => {
    if (!on) return;
    const n = whole(text);
    if (n == null) errors[field] = `${label} must be a whole number.`;
    else if (n < min || n > max)
      errors[field] = `${label} must be between ${min} and ${max.toLocaleString("en-US")} ${unit}.`;
  };
  check(d.retentionOn, d.retentionDays, "message_retention_days", "Auto-delete period", RETENTION_DAYS, "days");
  check(d.remindersOn, d.reminderMinutes, "reply_reminder_minutes", "Reminder delay", REMINDER_MINUTES, "minutes");
  return errors;
}

/** What to send: only what changed. A switched-off period is sent as null. */
function changesOf(d: Draft, s: SynapseAdminSettings) {
  const out: Partial<Pick<SynapseAdminSettings, "message_retention_days" | "reply_reminder_minutes" | "ai_catchup_enabled">> = {};
  const days = d.retentionOn ? whole(d.retentionDays) : null;
  if (!(d.retentionOn && days == null) && days !== s.message_retention_days) out.message_retention_days = days;
  const minutes = d.remindersOn ? whole(d.reminderMinutes) : null;
  if (!(d.remindersOn && minutes == null) && minutes !== s.reply_reminder_minutes) out.reply_reminder_minutes = minutes;
  if (d.aiOn !== s.ai_catchup_enabled) out.ai_catchup_enabled = d.aiOn;
  // A box holding something that isn't a number still counts as a change, so
  // Save stays enabled and validation can say what's wrong.
  if (d.retentionOn && days == null) out.message_retention_days = NaN;
  if (d.remindersOn && minutes == null) out.reply_reminder_minutes = NaN;
  return out;
}

/** Settings → Technical → Synapse: everything an administrator sets up for
 *  Synapse in one place (ADR 0001 D12, D14). */
export default function SynapseSettingsPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state } = useAuth();
  const { formatDateTime } = useSettings();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const { data: server, isLoading } = useQuery({
    queryKey: queryKeys.settings.synapseAdmin(),
    queryFn: fetchAdminSettings,
    enabled: isAdmin,
  });
  const { data: holds = [] } = useQuery({
    queryKey: queryKeys.settings.synapseLegalHolds(),
    queryFn: fetchLegalHolds,
    enabled: isAdmin,
  });

  const [draft, setDraft] = useState<Draft | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (server) setDraft(draftFrom(server));
  }, [server]);

  const changes = useMemo(() => (draft && server ? changesOf(draft, server) : {}), [draft, server]);
  const dirty = Object.keys(changes).length > 0;
  const { dialog } = useUnsavedChanges(dirty);

  if (!isAdmin || isLoading || !server || !draft) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }

  const set = (patch: Partial<Draft>, field?: string) => {
    setDraft({ ...draft, ...patch });
    if (field) setErrors((prev) => clearField(prev, field));
    setFormError(null);
  };

  const save = async () => {
    const found = validate(draft);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) return;
    setSaving(true);
    try {
      const saved = await updateAdminSettings(changes);
      qc.setQueryData(queryKeys.settings.synapseAdmin(), saved);
      qc.invalidateQueries({ queryKey: queryKeys.synapse.features() });
      setDraft(draftFrom(saved));
      setErrors({});
      toast("Saved");
    } catch (err) {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    } finally {
      setSaving(false);
    }
  };

  const numberBox = (
    field: "message_retention_days" | "reply_reminder_minutes",
    value: string,
    onChange: (v: string) => void,
    bounds: { min: number; max: number },
    unit: string,
    disabled: boolean,
  ) => (
    <>
      <Input
        id={field}
        type="number"
        inputMode="numeric"
        min={bounds.min}
        max={bounds.max}
        step={1}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        aria-invalid={errors[field] ? true : undefined}
        className="h-9 w-24 text-right text-sm tabular-nums bg-muted/30"
      />
      <span className="w-14 text-sm text-muted-foreground">{unit}</span>
    </>
  );

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Technical</span>
          <span>/</span>
          <span>Synapse</span>
        </nav>
        <div className="flex items-center gap-2">
          {formError && <p className="text-xs text-destructive">{formError}</p>}
          <Button
            size="sm"
            onClick={save}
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
        <SettingsSection
          icon={Trash2}
          title="Message retention"
          description="Delete old chat messages automatically"
        >
          <SettingsRow
            label="Auto-delete old messages"
            htmlFor="message_retention_days"
            error={errors.message_retention_days}
            hint="Messages older than this are permanently deleted every night, with their files and edit history. Channels on legal hold are never auto-deleted. Off keeps messages forever."
          >
            <SettingsSwitch
              checked={draft.retentionOn}
              onChange={(on) => set({ retentionOn: on }, "message_retention_days")}
              aria-label="Auto-delete old messages"
            />
            {numberBox(
              "message_retention_days",
              draft.retentionDays,
              (v) => set({ retentionDays: v }, "message_retention_days"),
              RETENTION_DAYS,
              "days",
              !draft.retentionOn,
            )}
          </SettingsRow>
          <div className="py-3.5">
            <div className="flex items-center gap-2 text-sm font-medium text-foreground">
              <ShieldCheck className="size-4 text-muted-foreground" aria-hidden="true" />
              Channels on legal hold
              <span className="text-xs font-normal text-muted-foreground">
                — kept regardless of the period above
              </span>
            </div>
            {holds.length === 0 ? (
              <p className="mt-2 text-xs text-muted-foreground">
                None. A Synapse administrator places a hold from a channel&apos;s header; GLP study
                channels are held automatically.
              </p>
            ) : (
              <ul className="mt-2 divide-y divide-border rounded-lg border border-border">
                {holds.map((h) => (
                  <li key={h.channel_id} className="flex items-center gap-3 px-3 py-2 text-xs">
                    <Link
                      href={`/synapse/channels/${h.channel_id}`}
                      className="min-w-0 flex-1 truncate font-medium text-primary hover:underline"
                      title={h.legal_hold.reason}
                    >
                      {channelTitle({
                        name: h.channel_name,
                        channel_type: h.channel_type,
                        counterpart: null,
                      })}
                    </Link>
                    <span className="min-w-0 flex-1 truncate text-muted-foreground" title={h.legal_hold.reason}>
                      {h.legal_hold.reason}
                    </span>
                    <span className="shrink-0 text-muted-foreground">
                      {formatDateTime(h.legal_hold.placed_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </SettingsSection>

        <SettingsSection
          icon={BellRing}
          title="Reminder emails"
          description="Nudge people about messages they haven't read"
        >
          <SettingsRow
            label="Email unread messages after"
            htmlFor="reply_reminder_minutes"
            error={errors.reply_reminder_minutes}
            hint="Emails someone who hasn't read or replied to a message within this time. Muted chats never send reminders. Sent only while Synapse unread message reminders are on in Settings → Technical → Email Configuration."
          >
            <SettingsSwitch
              checked={draft.remindersOn}
              onChange={(on) => set({ remindersOn: on }, "reply_reminder_minutes")}
              aria-label="Reminder emails"
            />
            {numberBox(
              "reply_reminder_minutes",
              draft.reminderMinutes,
              (v) => set({ reminderMinutes: v }, "reply_reminder_minutes"),
              REMINDER_MINUTES,
              "minutes",
              !draft.remindersOn,
            )}
          </SettingsRow>
        </SettingsSection>

        {/* Only where the AI module is on for this region (FEATURE_AI_ASSISTANT +
            the region's app list); otherwise there's nothing to switch on. */}
        {server.ai_available && (
          <SettingsSection
            icon={Sparkles}
            title="AI features"
            description="Off by default — chat text is sent to the AI provider"
          >
            <SettingsRow
              label="AI catch-up"
              hint="Adds a “Catch me up” button to chats: it summarises the messages a person hasn't read, with action items and unanswered questions. Only people with AI Assistant access see it. The summary isn't stored. The general AI Assistant still can't read chats."
            >
              <SettingsSwitch
                checked={draft.aiOn}
                onChange={(on) => set({ aiOn: on }, "ai_catchup_enabled")}
                aria-label="AI catch-up"
              />
            </SettingsRow>
            {errors.ai_catchup_enabled && (
              <p className="pb-2 text-right text-xs text-destructive" role="alert">
                {errors.ai_catchup_enabled}
              </p>
            )}
            <p className="pb-3.5 text-xs text-muted-foreground">
              When on, a chat&apos;s unread messages (up to 300), or its last 100 when nothing is
              unread, are sent to this region&apos;s AI provider ({server.ai_provider ?? "configured provider"})
              each time someone asks for a catch-up.
            </p>
          </SettingsSection>
        )}
      </div>
      {dialog}
    </div>
  );
}
