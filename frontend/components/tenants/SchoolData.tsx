"use client";

/**
 * A school's data and who may look at it (Phase 15e): its exports (a zip of
 * a CSV file per table and every stored file), shared by Settings →
 * Subscription and the operator's school page, and the school's support
 * access switch.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, Eye, EyeOff, Loader2 } from "lucide-react";

import { GhostButton, PrimaryButton, StatusPill } from "@/components/erp";
import { saveBlob } from "@/components/exams/files";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  EXPORT_STATUS_LABELS,
  EXPORT_STATUS_TONES,
  fileSizeText,
  turnSupportOff,
  turnSupportOn,
  type MySubscription,
  type SchoolExport,
} from "@/lib/tenants";
import { toast } from "@/lib/toast";

// ── Exports ───────────────────────────────────────────────────────────────────

export function ExportList({
  exports,
  fetchFile,
  fileStem,
}: {
  exports: SchoolExport[];
  fetchFile: (exportId: string) => Promise<Blob>;
  /** The downloaded file's name before the date: "hilltop-academy". */
  fileStem: string;
}) {
  const { formatDateTime } = useSettings();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function download(row: SchoolExport) {
    setError(null);
    setBusy(row.id);
    try {
      const blob = await fetchFile(row.id);
      const day = (row.finished_at ?? row.created_at ?? "").slice(0, 10);
      saveBlob(blob, `${fileStem}-export-${day}.zip`);
    } catch (err) {
      setError(formErrorFrom(err, "Couldn't download the export."));
    } finally {
      setBusy(null);
    }
  }

  if (exports.length === 0) {
    return <p className="py-3 text-sm text-muted-foreground">No exports yet.</p>;
  }
  return (
    <div className="py-2">
      {error && (
        <p role="alert" className="pb-2 text-sm text-destructive">
          {error}
        </p>
      )}
      <ul className="divide-y divide-border">
        {exports.map((row) => (
          <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
            <div className="min-w-0">
              <p className="flex flex-wrap items-center gap-2 text-sm text-foreground">
                <StatusPill tone={EXPORT_STATUS_TONES[row.state]}>{EXPORT_STATUS_LABELS[row.state]}</StatusPill>
                {row.created_at ? formatDateTime(row.created_at) : ""}
                {row.size !== null && row.state === "ready" && (
                  <span className="text-xs text-muted-foreground">{fileSizeText(row.size)}</span>
                )}
              </p>
              <p className="text-xs text-muted-foreground">
                {row.requested_by_name ? `Asked for by ${row.requested_by_name}` : "Asked for"}
                {row.state === "ready" && row.expires_at ? ` · Can be downloaded until ${formatDateTime(row.expires_at)}` : ""}
                {row.state === "failed" ? " · Ask for a new one." : ""}
                {row.state === "queued" || row.state === "running" ? " · This page updates when it is ready." : ""}
              </p>
            </div>
            {row.can_download && (
              <GhostButton onClick={() => download(row)} disabled={busy !== null} title="Download the zip">
                {busy === row.id ? (
                  <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                ) : (
                  <Download className="size-4" aria-hidden="true" />
                )}
                Download
              </GhostButton>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ── Support access (the school's switch) ──────────────────────────────────────

export function SupportAccess({ sub }: { sub: MySubscription }) {
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const [confirming, setConfirming] = useState(false);
  const on = Boolean(sub.support_until);

  const change = useMutation({
    mutationFn: (turnOn: boolean) => (turnOn ? turnSupportOn() : turnSupportOff()),
    onSuccess: (data, turnOn) => {
      queryClient.setQueryData(queryKeys.tenants.my(), data);
      setConfirming(false);
      toast(turnOn ? "Support access on" : "Support access off");
    },
  });
  const closed = sub.state === "closed";

  return (
    <div className="space-y-2 py-3">
      <p className="flex items-center gap-2 text-sm text-foreground">
        {on ? (
          <Eye className="size-4 shrink-0 text-amber-600" aria-hidden="true" />
        ) : (
          <EyeOff className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        )}
        {on && sub.support_until ? `On until ${formatDateTime(sub.support_until)}.` : "Off."}
      </p>
      <p className="text-xs text-muted-foreground">
        When you ask for help, turn this on so the people who run the server can look at your school. They can only
        look, not change anything, and each visit is listed in History below.
      </p>
      {change.error && !confirming && (
        <p role="alert" className="text-sm text-destructive">
          {formErrorFrom(change.error, "Couldn't change support access.")}
        </p>
      )}
      <div className="flex flex-wrap gap-2 pt-1">
        {on ? (
          <GhostButton onClick={() => change.mutate(false)} disabled={change.isPending}>
            Turn off now
          </GhostButton>
        ) : (
          <PrimaryButton
            onClick={() => {
              change.reset();
              setConfirming(true);
            }}
            disabled={closed}
            title={closed ? "Your school is closed." : undefined}
          >
            Allow support access for 24 hours
          </PrimaryButton>
        )}
      </div>
      <ConfirmDialog
        open={confirming}
        title="Allow support access"
        message="For the next 24 hours the people who run the server can look at everything in your school, read-only. You can turn it off at any time."
        confirmLabel="Allow for 24 hours"
        pending={change.isPending}
        error={change.error ? formErrorFrom(change.error, "Couldn't turn support access on.") : null}
        onConfirm={() => change.mutate(true)}
        onCancel={() => setConfirming(false)}
      />
    </div>
  );
}
