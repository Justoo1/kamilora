"use client";

/**
 * The Offline home (/offline), online and with no connection. It handles
 * every case itself rather than sitting behind OfflineGate: a browser that
 * can't keep data, a device not set up (the set-up form), a device kept for
 * someone else, a locked device (the PIN), and an unlocked one (what it
 * keeps, the queue and the sync log).
 */

import { useState } from "react";
import Link from "next/link";
import { useAuth } from "@/context/auth-context";
import { lockDevice } from "@/lib/offline/session";
import { useOfflineState } from "@/lib/offline/use-offline";
import { UnlockForm } from "./OfflineGate";
import { OFFLINE_NAV } from "./OfflineShell";
import { DeviceKept } from "./home/DeviceKept";
import { plural, type HomeReport } from "./home/format";
import { OtherUserDevice } from "./home/OtherUserDevice";
import { OutboxTable } from "./home/OutboxTable";
import { Banner, Section, Spinner } from "./home/parts";
import { SetUpDevice } from "./home/SetUpDevice";
import { SyncLog } from "./home/SyncLog";

function Page({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto w-full max-w-5xl space-y-4 px-4 py-6 sm:px-6">
      {/* The name the offline navigation and notices use for this page. */}
      <h1 className="text-lg font-semibold text-foreground">Offline home</h1>
      {children}
    </div>
  );
}

export function OfflineHome() {
  const { state, lockOffline } = useAuth();
  const offline = useOfflineState();
  // Kept on screen from the start of a set-up to its report, even once the
  // device has a profile (set up, still downloading).
  const [settingUp, setSettingUp] = useState(false);
  const [report, setReport] = useState<HomeReport | null>(null);

  const authenticated = state.status === "authenticated";
  const user =
    state.status === "authenticated"
      ? { id: state.user.id, name: state.user.full_name || state.user.email }
      : state.status === "offline"
        ? { id: state.user.id, name: state.user.name }
        : null;

  if (!offline.ready || !user) return <Spinner />;

  if (!offline.supported) {
    return (
      <Page>
        <Section title="Offline use isn't available here" id="offline-unsupported">
          <p className="text-sm text-muted-foreground">
            This browser can&apos;t keep data on the device (a private window, or an old browser). Use an
            ordinary window of an up-to-date browser to work offline.
          </p>
        </Section>
      </Page>
    );
  }

  const { profile } = offline;

  if (settingUp || (!profile && authenticated)) {
    return (
      <Page>
        <SetUpDevice
          user={user}
          onStart={() => {
            setReport(null);
            setSettingUp(true);
          }}
          onFinish={(done) => {
            setReport(done);
            setSettingUp(false);
          }}
        />
      </Page>
    );
  }

  if (!profile) {
    // No connection and nothing on the device (its data was just removed).
    return (
      <Page>
        <Section title="This device isn't set up for offline use" id="offline-not-set-up">
          <p className="text-sm text-muted-foreground">
            Connect and sign in to set it up again.
          </p>
        </Section>
      </Page>
    );
  }

  if (profile.userId !== user.id) {
    return (
      <Page>
        <OtherUserDevice profile={profile} waiting={offline.outbox.length} />
      </Page>
    );
  }

  if (!offline.unlocked) {
    return (
      <Page>
        <Section title="Device locked" id="offline-locked">
          <div className="space-y-3">
            {offline.outbox.length > 0 && (
              <p className="text-sm text-muted-foreground">
                {plural(offline.outbox.length, "change is", "changes are")} waiting on this device. Unlock it to
                see and send {offline.outbox.length === 1 ? "it" : "them"}.
              </p>
            )}
            <UnlockForm userName={profile.userName} />
          </div>
        </Section>
      </Page>
    );
  }

  const connected = authenticated && offline.online;
  return (
    <Page>
      {authenticated && (
        <nav aria-label="Offline pages" className="flex flex-wrap gap-2">
          {OFFLINE_NAV.filter((item) => item.href !== "/offline").map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="rounded-md border border-border px-3 py-1.5 text-sm text-foreground hover:bg-muted"
            >
              {item.label}
            </Link>
          ))}
        </nav>
      )}
      {report && (
        <Banner tone={report.tone} details={report.details} onDismiss={() => setReport(null)}>
          {report.text}
        </Banner>
      )}
      <DeviceKept
        profile={profile}
        connected={connected}
        userId={authenticated ? user.id : null}
        waiting={offline.waiting}
        unsent={offline.outbox.length}
        onLock={() => {
          setReport(null);
          if (state.status === "offline") lockOffline();
          else lockDevice();
        }}
        onReport={setReport}
      />
      <OutboxTable entries={offline.outbox} />
      <SyncLog />
    </Page>
  );
}
