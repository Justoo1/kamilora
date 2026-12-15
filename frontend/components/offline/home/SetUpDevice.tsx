"use client";

/**
 * The Offline home on a device that isn't set up yet (signed in, online):
 * what working offline gives, whether the organisation allows it, and the
 * form that sets the device up under a PIN and downloads.
 */

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { clearField, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { MAX_PIN_LENGTH, MIN_PIN_LENGTH, pinProblem, setUpDevice } from "@/lib/offline/device";
import { getOfflineSettings } from "@/lib/offline/sync";
import type { OfflineScope } from "@/lib/offline/types";
import { queryKeys } from "@/lib/query-keys";
import { downloadAndReport, downloadErrorText } from "./download";
import { plural, type HomeReport } from "./format";
import { Banner, FieldError, INPUT_CLASS, Section, Spinner } from "./parts";
import { ScopeChoice } from "./ScopeChoice";

type Phase = "idle" | "securing" | "downloading";

/** Every problem with the two PIN boxes, all at once. */
export function validatePins(pin: string, confirm: string): FieldErrors {
  const errors: FieldErrors = {};
  const problem = pinProblem(pin);
  if (problem) errors.pin = problem;
  if (!confirm) errors.confirm = "Confirm PIN is required.";
  else if (confirm !== pin) errors.confirm = "The two PINs don't match.";
  return errors;
}

export function SetUpDevice({
  user,
  onStart,
  onFinish,
}: {
  user: { id: string; name: string };
  /** The set-up has begun: keep this form on screen until onFinish. */
  onStart: () => void;
  /** Done (report) or failed before the device was set up (null). */
  onFinish: (report: HomeReport | null) => void;
}) {
  const settings = useQuery({
    queryKey: queryKeys.settings.offline(),
    queryFn: getOfflineSettings,
  });
  const [scope, setScope] = useState<OfflineScope>("mine");
  const [pin, setPin] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const busy = phase !== "idle";

  if (settings.isLoading) return <Spinner />;
  if (settings.isError || !settings.data) {
    return (
      <div className="space-y-3">
        <Banner tone="error">Couldn&apos;t check whether your organisation allows working offline.</Banner>
        <Button variant="outline" size="sm" onClick={() => void settings.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  if (!settings.data.offline_allowed) {
    return (
      <Section title="Working offline is turned off" id="offline-off">
        <p className="text-sm text-muted-foreground">
          Your organisation has turned off working offline, so this device can&apos;t be set up for it.
          Ask an administrator if you need it.
        </p>
      </Section>
    );
  }
  const maxDays = settings.data.offline_max_days;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const found = validatePins(pin, confirm);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length) return;
    onStart();
    setPhase("securing");
    try {
      await setUpDevice({ userId: user.id, userName: user.name, companyId: null, pin, scope, maxDays });
    } catch (err) {
      setPhase("idle");
      setFormError(formErrorFrom(err, "Couldn't set this device up. Please try again."));
      onFinish(null);
      return;
    }
    setPhase("downloading");
    let report: HomeReport;
    try {
      report = await downloadAndReport(scope);
      report = { ...report, text: `This device is ready to work offline. ${report.text}` };
    } catch (err) {
      report = {
        tone: "error",
        text: `This device is set up, but the download failed: ${downloadErrorText(err)} Use "Download again" to try once more.`,
        details: [],
      };
    }
    setPhase("idle");
    setPin("");
    setConfirm("");
    onFinish(report);
  }

  return (
    <div className="space-y-4">
      <Section title="What working offline gives you" id="offline-about">
        <div className="space-y-3 text-sm text-muted-foreground">
          <p>Set this device up while you&apos;re connected, and you can keep working when the connection drops:</p>
          <ul className="list-disc space-y-1 pl-5">
            <li>take registers;</li>
            <li>enter scores;</li>
            <li>look up students and classes.</li>
          </ul>
          <p>What you do offline is kept on this device and sent when the connection is back.</p>
          <ul className="list-disc space-y-1 pl-5">
            <li>Everything is encrypted on this device under a PIN you choose.</li>
            <li>Ten wrong PINs in a row delete everything it keeps.</li>
            <li>Signing out deletes the downloads. Changes not yet sent stay until they are sent.</li>
            <li>
              If the device goes more than {plural(maxDays, "day", "days")} without syncing, the downloads are
              deleted.
            </li>
          </ul>
          <p>Only set up a device you alone use.</p>
        </div>
      </Section>

      <Section title="Set up this device" id="offline-setup">
        <form onSubmit={submit} noValidate className="max-w-md space-y-4" aria-label="Set up this device">
          {formError && <Banner tone="error">{formError}</Banner>}
          <ScopeChoice name="setup-scope" value={scope} onChange={setScope} disabled={busy} />
          <div>
            <label htmlFor="setup-pin" className="block text-sm font-medium text-foreground">
              PIN
            </label>
            <p id="setup-pin-hint" className="text-xs text-muted-foreground">
              At least {MIN_PIN_LENGTH} characters. Letters are allowed: a phrase is harder to guess.
            </p>
            <input
              id="setup-pin"
              type="password"
              autoComplete="new-password"
              maxLength={MAX_PIN_LENGTH}
              value={pin}
              disabled={busy}
              onChange={(e) => {
                setPin(e.target.value);
                setErrors((prev) => clearField(prev, "pin"));
              }}
              aria-invalid={errors.pin ? true : undefined}
              aria-describedby={errors.pin ? "setup-pin-hint setup-pin-error" : "setup-pin-hint"}
              className={INPUT_CLASS}
            />
            {errors.pin && <FieldError id="setup-pin-error">{errors.pin}</FieldError>}
          </div>
          <div>
            <label htmlFor="setup-confirm" className="block text-sm font-medium text-foreground">
              Confirm PIN
            </label>
            <input
              id="setup-confirm"
              type="password"
              autoComplete="new-password"
              maxLength={MAX_PIN_LENGTH}
              value={confirm}
              disabled={busy}
              onChange={(e) => {
                setConfirm(e.target.value);
                setErrors((prev) => clearField(prev, "confirm"));
              }}
              aria-invalid={errors.confirm ? true : undefined}
              aria-describedby={errors.confirm ? "setup-confirm-error" : undefined}
              className={INPUT_CLASS}
            />
            {errors.confirm && <FieldError id="setup-confirm-error">{errors.confirm}</FieldError>}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button type="submit" disabled={busy}>
              {busy && <Loader2 className="size-4 animate-spin" aria-hidden="true" />}
              {phase === "securing"
                ? "Securing this device…"
                : phase === "downloading"
                  ? "Downloading…"
                  : "Set up and download"}
            </Button>
            {busy && (
              <span role="status" className="text-xs text-muted-foreground">
                {phase === "securing"
                  ? "Encrypting this device's storage under your PIN."
                  : "Downloading what this device keeps. This can take a minute."}
              </span>
            )}
          </div>
        </form>
      </Section>
    </div>
  );
}
