"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Loader2, Save } from "lucide-react";

import { Button } from "@/components/ui/button";
import { SettingsSection } from "@/components/settings/SettingsSection";
import {
  type ProviderId,
  type ProviderInfo,
  getAssistantSettings,
  updateAssistantSettings,
} from "@/lib/ai-assistant";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { cn } from "@/lib/utils";

/** "" = the deployment default. */
type Choice = ProviderId | "";

/**
 * Settings → Technical → AI Assistant: which model every conversation in the
 * company uses. Users have no choice of their own. A model can be chosen only
 * when it is configured on this server (its key or address is set); the
 * green dot is a live check that it answers.
 */
export default function AssistantSettingsPage() {
  const qc = useQueryClient();
  const { data: settings, isLoading, error: loadError } = useQuery({
    queryKey: queryKeys.aiAssistant.settings(),
    queryFn: getAssistantSettings,
  });
  const saved: Choice = settings?.provider ?? "";
  const [choice, setChoice] = useState<Choice | null>(null);
  const current: Choice = choice ?? saved;
  const dirty = choice !== null && choice !== saved;
  const { dialog } = useUnsavedChanges(dirty);

  const save = useMutation({
    mutationFn: () => updateAssistantSettings({ provider: current || null }),
    onSuccess: (next) => {
      qc.setQueryData(queryKeys.aiAssistant.settings(), next);
      setChoice(null);
      toast("Saved");
    },
  });

  if (isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }
  if (loadError || !settings) {
    return (
      <p className="p-6 text-sm text-destructive">
        {formErrorFrom(loadError, "Could not load the AI Assistant settings.")}
      </p>
    );
  }

  const defaultInfo = settings.providers.find((p) => p.id === settings.default_provider);
  const saveError = save.error ? formErrorFrom(save.error, "Could not save.") : null;

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Technical</span>
          <span>/</span>
          <span>AI Assistant</span>
        </nav>
        <div className="flex items-center gap-2">
          {saveError && <p className="text-xs text-destructive">{saveError}</p>}
          <Button
            size="sm"
            onClick={() => save.mutate()}
            disabled={!dirty || save.isPending}
            title={dirty ? undefined : "Nothing to save"}
            className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-white"
          >
            {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <Save className="size-3.5" />}
            Save Changes
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 sm:px-6 py-5 space-y-3 max-w-3xl">
        <SettingsSection
          icon={Bot}
          title="Model"
          description="The model every AI Assistant conversation in this company uses. People can't change it themselves."
        >
          <fieldset className="flex flex-col gap-2 py-3.5">
            <legend className="sr-only">Model</legend>
            <ModelOption
              value=""
              current={current}
              onPick={setChoice}
              label={`Server default${defaultInfo ? ` — ${defaultInfo.label}` : ""}`}
              hint="Follows this server's configuration, including its fallbacks when the default is down."
              info={defaultInfo}
            />
            {settings.providers.map((p) => (
              <ModelOption
                key={p.id}
                value={p.id as ProviderId}
                current={current}
                onPick={setChoice}
                label={p.label}
                hint={
                  p.available
                    ? p.model
                      ? `Model: ${p.model}. Only this one is used — no fallback.`
                      : "Only this one is used — no fallback."
                    : "Not configured on this server."
                }
                info={p}
                disabled={!p.available}
              />
            ))}
          </fieldset>
        </SettingsSection>
      </div>
      {dialog}
    </div>
  );
}

function ModelOption({
  value,
  current,
  onPick,
  label,
  hint,
  info,
  disabled = false,
}: {
  value: Choice;
  current: Choice;
  onPick: (value: Choice) => void;
  label: string;
  hint: string;
  info?: ProviderInfo;
  disabled?: boolean;
}) {
  const id = `model-${value || "default"}`;
  return (
    <label
      htmlFor={id}
      className={cn(
        "flex items-start gap-3 rounded-lg border px-3 py-2.5 transition-colors",
        current === value ? "border-primary bg-primary/5" : "border-border",
        disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer hover:bg-muted/30",
      )}
      title={disabled ? "Set this provider's key or address on the server to use it." : undefined}
    >
      <input
        id={id}
        type="radio"
        name="model"
        checked={current === value}
        disabled={disabled}
        onChange={() => onPick(value)}
        className="mt-0.5 accent-primary"
      />
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2 text-sm font-medium text-foreground">
          {label}
          {info?.available && (
            <span
              className={cn(
                "size-2 rounded-full",
                info.healthy === true
                  ? "bg-emerald-500"
                  : info.healthy === false
                    ? "bg-destructive"
                    : "bg-muted-foreground/40",
              )}
              title={
                info.healthy === true
                  ? "Answering"
                  : info.healthy === false
                    ? "Not answering right now"
                    : "Not checked"
              }
              aria-label={
                info.healthy === true
                  ? "Answering"
                  : info.healthy === false
                    ? "Not answering right now"
                    : "Not checked"
              }
            />
          )}
        </span>
        <span className="block text-xs text-muted-foreground">{hint}</span>
      </span>
    </label>
  );
}
