"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { BellOff, Loader2, Lock, Mail, Save } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  SettingsRow,
  SettingsSection,
  SettingsSwitch,
} from "@/components/settings/SettingsSection";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  getEmailSettings,
  updateEmailSettings,
  type EmailKindSetting,
  type EmailSettings,
} from "@/lib/email-settings";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

type Draft = Record<string, boolean>;

function draftFrom(s: EmailSettings): Draft {
  return Object.fromEntries(s.kinds.map((k) => [k.key, k.enabled]));
}

/** What to send: only the kinds whose switch moved. */
function changesOf(draft: Draft, s: EmailSettings): Draft {
  const out: Draft = {};
  for (const k of s.kinds) if (draft[k.key] !== k.enabled) out[k.key] = draft[k.key];
  return out;
}

/** The kinds grouped by app, in the server's order. */
function byArea(kinds: EmailKindSetting[]): [string, EmailKindSetting[]][] {
  const groups = new Map<string, EmailKindSetting[]>();
  for (const k of kinds) groups.set(k.area, [...(groups.get(k.area) ?? []), k]);
  return [...groups.entries()];
}

/** Settings → Technical → Email Configuration: which notification emails the
 *  platform sends. Sign-in emails always go. */
export default function EmailConfigurationPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state } = useAuth();
  const { formatDateTime } = useSettings();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const { data: server, isLoading } = useQuery({
    queryKey: queryKeys.settings.emailSettings(),
    queryFn: getEmailSettings,
    enabled: isAdmin,
  });

  const [draft, setDraft] = useState<Draft | null>(null);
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

  const setAll = (on: boolean) => {
    setDraft(Object.fromEntries(server.kinds.map((k) => [k.key, on])));
    setFormError(null);
  };
  const allOn = server.kinds.every((k) => draft[k.key]);
  const allOff = server.kinds.every((k) => !draft[k.key]);

  const save = async () => {
    setFormError(null);
    setSaving(true);
    try {
      const saved = await updateEmailSettings(changes);
      qc.setQueryData(queryKeys.settings.emailSettings(), saved);
      setDraft(draftFrom(saved));
      toast("Saved");
    } catch (err) {
      setFormError(formErrorFrom(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Technical</span>
          <span>/</span>
          <span>Email Configuration</span>
        </nav>
        <div className="flex flex-wrap items-center gap-2">
          {formError && <p className="text-xs text-destructive">{formError}</p>}
          <Button
            size="sm"
            variant="outline"
            onClick={() => setAll(false)}
            disabled={allOff}
            title={allOff ? "Every notification email is already off" : undefined}
            className="h-8 gap-1.5 text-xs"
          >
            <BellOff className="size-3.5" />
            Turn all off
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => setAll(true)}
            disabled={allOn}
            title={allOn ? "Every notification email is already on" : undefined}
            className="h-8 gap-1.5 text-xs"
          >
            <Mail className="size-3.5" />
            Turn all on
          </Button>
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
          icon={Lock}
          title="Always sent"
          description="These can't be turned off — people need them to sign in"
        >
          <p className="py-3.5 text-sm text-muted-foreground">
            Account activation, password reset, and sign-in and verification codes. Emails a
            person writes and sends themselves, such as a quotation to a customer, also go.
          </p>
        </SettingsSection>

        {byArea(server.kinds).map(([area, kinds]) => (
          <SettingsSection key={area} icon={Mail} title={area}>
            {kinds.map((k) => (
              <SettingsRow key={k.key} label={k.label} hint={k.description}>
                <span className="text-xs text-muted-foreground">
                  {draft[k.key] ? "On" : "Off"}
                </span>
                <SettingsSwitch
                  checked={draft[k.key]}
                  onChange={(on) => {
                    setDraft({ ...draft, [k.key]: on });
                    setFormError(null);
                  }}
                  aria-label={`${area}: ${k.label}`}
                />
              </SettingsRow>
            ))}
          </SettingsSection>
        ))}

        <p className="px-1 text-xs text-muted-foreground">
          An email nobody has switched here follows this server&apos;s default:{" "}
          {server.default_enabled ? "on" : "off"}. In-app notifications are not affected.
        </p>
        {server.updated_by_name && server.updated_at && (
          <p className="px-1 text-xs text-muted-foreground">
            Last changed by {server.updated_by_name}, {formatDateTime(server.updated_at)}
          </p>
        )}
      </div>
      {dialog}
    </div>
  );
}
