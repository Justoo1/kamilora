"use client";

import { useMutation } from "@tanstack/react-query";

import { AlertTriangle, CheckCircle2, Loader2, ScanSearch } from "lucide-react";

import { getRecordCheck } from "@/lib/ai-assistant";
import { formErrorFrom } from "@/lib/api-errors";
import { isAppEnabledForRegion } from "@/lib/apps-registry";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useAuth } from "@/context/auth-context";

/**
 * "Check for gaps" inside a signature dialog: the AI Assistant's
 * deterministic pre-sign checks on the record being signed — required or
 * narrative fields left empty, end before start, a "happened" date in the
 * future, a due date passed while open. Advisory only: it never blocks the
 * signature, and "nothing found" is not "ready to sign" — the signer decides.
 * Hidden for users without the assistant.
 */
export function PreSignCheck({
  record,
}: {
  record: { module: string; entity: string; recordId: string };
}) {
  const { state } = useAuth();
  const perms = useAppPermissions("ai_assistant");
  const check = useMutation({ mutationFn: () => getRecordCheck(record) });

  const regionEnabled =
    state.status !== "authenticated" ||
    isAppEnabledForRegion("ai-assistant", state.user.enabled_apps);
  if (!perms.canRead || !regionEnabled) return null;

  return (
    <div className="rounded-lg border border-border bg-muted/20 px-3 py-2">
      {!check.data && (
        <button
          type="button"
          onClick={() => check.mutate()}
          disabled={check.isPending}
          className="flex items-center gap-1.5 text-xs font-medium text-primary hover:underline disabled:opacity-60"
        >
          {check.isPending ? (
            <Loader2 className="size-3.5 animate-spin" aria-hidden />
          ) : (
            <ScanSearch className="size-3.5" aria-hidden />
          )}
          Check this record for gaps first
        </button>
      )}
      {check.error && (
        <p className="text-xs text-destructive">
          {formErrorFrom(check.error, "The check couldn't run.")}
        </p>
      )}
      {check.data &&
        (check.data.findings.length === 0 ? (
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <CheckCircle2 className="size-3.5 text-emerald-600" aria-hidden />
            The automatic checks found nothing. You decide whether it is ready to sign.
          </p>
        ) : (
          <div className="flex flex-col gap-1">
            <p className="flex items-center gap-1.5 text-xs font-medium text-amber-700 dark:text-amber-400">
              <AlertTriangle className="size-3.5" aria-hidden />
              {check.data.findings.length} thing
              {check.data.findings.length === 1 ? "" : "s"} to look at before signing:
            </p>
            <ul className="list-disc pl-5 text-xs text-foreground">
              {check.data.findings.map((f) => (
                <li key={`${f.rule}-${f.field}`}>{f.message}</li>
              ))}
            </ul>
          </div>
        ))}
    </div>
  );
}
