"use client";

import { useState } from "react";
import { Download, Loader2 } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import type { OfflineScope } from "@/lib/offline/types";
import { downloadAndReport, downloadErrorText } from "./download";
import type { HomeReport } from "./format";
import { Banner } from "./parts";
import { ScopeChoice } from "./ScopeChoice";

/** "Download again": pick the scope again and replace what the device keeps. */
export function DownloadAgain({
  current,
  disabledReason,
  onDone,
}: {
  current: OfflineScope;
  /** Why it can't run now, or null. */
  disabledReason: string | null;
  onDone: (report: HomeReport) => void;
}) {
  const [open, setOpen] = useState(false);
  const [scope, setScope] = useState<OfflineScope>(current);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function openDialog() {
    setScope(current);
    setError(null);
    setOpen(true);
  }

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const report = await downloadAndReport(scope);
      setOpen(false);
      onDone(report);
    } catch (err) {
      setError(downloadErrorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={openDialog}
        disabled={disabledReason !== null}
        title={disabledReason ?? undefined}
      >
        <Download className="size-3.5" aria-hidden="true" />
        Download again
      </Button>
      <Modal open={open} onClose={() => !busy && setOpen(false)} title="Download again">
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Replaces the classes, students, registers and score sheets this device keeps. Changes waiting to be
            sent are kept.
          </p>
          <ScopeChoice name="again-scope" value={scope} onChange={setScope} disabled={busy} />
          {error && <Banner tone="error">{error}</Banner>}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </Button>
            <Button onClick={() => void run()} disabled={busy}>
              {busy && <Loader2 className="size-4 animate-spin" aria-hidden="true" />}
              {busy ? "Downloading…" : "Download"}
            </Button>
          </div>
        </div>
      </Modal>
    </>
  );
}
