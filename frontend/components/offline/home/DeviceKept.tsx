"use client";

/**
 * What an unlocked device keeps (scope, counts, sizes, when it downloaded and
 * last synced) and what can be done with it: download again, sync now, lock,
 * remove its data.
 */

import { useState } from "react";
import { Loader2, Lock, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSettings } from "@/context/settings-context";
import { syncOverdue, type BundleName, type DeviceProfile } from "@/lib/offline/device";
import { reportText, syncOutbox } from "@/lib/offline/sync";
import { useOfflineBundle } from "@/lib/offline/use-bundle";
import { toast } from "@/lib/toast";
import { DownloadAgain } from "./DownloadAgain";
import { BUNDLE_LABELS, formatBytes, plural, SCOPE_LABELS, type HomeReport } from "./format";
import { Banner, Section } from "./parts";
import { RemoveDeviceData } from "./RemoveDeviceData";

const BUNDLES: BundleName[] = ["school", "attendance", "exams"];
const NEEDS_CONNECTION = "Needs a connection";

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="truncate text-sm font-medium text-foreground">{children}</dd>
    </div>
  );
}

export function DeviceKept({
  profile,
  connected,
  userId,
  waiting,
  unsent,
  onLock,
  onReport,
}: {
  profile: DeviceProfile;
  /** Online and signed in: the server can be reached. */
  connected: boolean;
  /** The signed-in person, when there is a session. */
  userId: string | null;
  /** Changes waiting only for a connection. */
  waiting: number;
  /** Every change not sent yet. */
  unsent: number;
  onLock: () => void;
  onReport: (report: HomeReport) => void;
}) {
  const { formatDateTime } = useSettings();
  const school = useOfflineBundle("school");
  const exams = useOfflineBundle("exams");
  const [syncing, setSyncing] = useState(false);

  const loading = school.loading || exams.loading;
  const count = (n: number | undefined) => (loading ? "…" : (n ?? 0).toLocaleString("en-US"));
  const downloaded = profile.downloadedAt !== null;
  const overdue = !downloaded && syncOverdue(profile);

  const syncReason = !connected ? NEEDS_CONNECTION : waiting === 0 ? "Nothing waiting to sync" : null;

  async function syncNow() {
    if (!userId) return;
    setSyncing(true);
    try {
      const report = await syncOutbox(userId);
      const text = reportText(report);
      const tone = report.needAttention || report.stopped ? "warning" : "success";
      toast(text ?? "Nothing was sent.", text ? tone : "info");
    } catch {
      toast("Couldn't sync. Please try again.", "error");
    } finally {
      setSyncing(false);
    }
  }

  return (
    <Section
      title="What this device keeps"
      id="offline-kept"
      actions={
        <>
          <DownloadAgain
            current={profile.scope}
            disabledReason={connected ? null : NEEDS_CONNECTION}
            onDone={onReport}
          />
          <Button
            variant="outline"
            size="sm"
            onClick={() => void syncNow()}
            disabled={syncReason !== null || syncing}
            title={syncReason ?? undefined}
          >
            {syncing ? (
              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
            ) : (
              <RefreshCw className="size-3.5" aria-hidden="true" />
            )}
            {syncing ? "Syncing…" : "Sync now"}
          </Button>
          <Button variant="outline" size="sm" onClick={onLock}>
            <Lock className="size-3.5" aria-hidden="true" />
            Lock this device
          </Button>
          <RemoveDeviceData unsent={unsent} owner={profile.userName} mine />
        </>
      }
    >
      <div className="space-y-4">
        {!connected && (
          <p className="text-xs text-muted-foreground">
            Download again and Sync now need a connection and a signed-in session.
          </p>
        )}
        {connected && syncReason && (
          <p className="text-xs text-muted-foreground">Sync now: nothing is waiting to be sent.</p>
        )}
        {!downloaded && (
          <Banner tone="warning">
            {overdue
              ? `The downloads were deleted because this device went more than ${plural(profile.maxDays, "day", "days")} without syncing. Changes waiting to be sent are kept.`
              : "Nothing downloaded is kept on this device."}{" "}
            {connected ? "Use Download again to get them back." : "Download again once you're connected."}
          </Banner>
        )}
        {(school.error || exams.error) && <Banner tone="error">{school.error ?? exams.error}</Banner>}

        <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
          <Fact label="Kept for">{SCOPE_LABELS[profile.scope]}</Fact>
          <Fact label="Classes">{count(school.data?.classes.length)}</Fact>
          <Fact label="Students">{count(school.data?.students.length)}</Fact>
          <Fact label="Score sheets">{count(exams.data?.sheets.length)}</Fact>
          <Fact label="Downloaded">{profile.downloadedAt ? formatDateTime(profile.downloadedAt) : "Not downloaded"}</Fact>
          <Fact label="Last sync">{profile.lastSyncAt ? formatDateTime(profile.lastSyncAt) : "Never"}</Fact>
          <Fact label="Deleted after">{plural(profile.maxDays, "day", "days")} without a sync</Fact>
        </dl>

        <div>
          <h3 className="text-xs font-medium text-muted-foreground">Space used on this device</h3>
          <ul className="mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm text-foreground">
            {BUNDLES.map((name) => (
              <li key={name}>
                {BUNDLE_LABELS[name]}:{" "}
                <span className="font-medium tabular-nums">
                  {profile.sizes[name] !== undefined ? formatBytes(profile.sizes[name] ?? 0) : "Not downloaded"}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Section>
  );
}
