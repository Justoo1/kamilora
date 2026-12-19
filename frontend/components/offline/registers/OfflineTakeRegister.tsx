"use client";

/**
 * Take or correct a register on this device
 * (`/offline/registers/take?class=<id>&date=<YYYY-MM-DD>`).
 *
 * The register is kept on the device (encrypted) and sent when the device
 * is connected. When the server sent it back, this is where it is settled:
 * changed by someone else (pick yours or theirs per student), the class
 * changed (mark the new students), or refused (correct it and save again).
 * "Discard from this device" drops what is waiting to be sent.
 */

import { useCallback, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { GhostButton, PageHeader, StatusPill } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { useSettings } from "@/context/settings-context";
import {
  NEEDS_ATTENTION,
  OUTBOX_STATE_LABELS,
  discardEntry,
  registerEntryId,
  type OutboxSummary,
} from "@/lib/offline/outbox";
import {
  BY_LESSON,
  WEEKDAY_LABELS,
  attendanceMode,
  dayProblem,
  registerWindow,
  termOn,
  todayIn,
  weekdayOf,
  windowProblem,
} from "@/lib/offline/roster";
import type { AttendanceBundle, OfflineClass, RegisterChange, SchoolBundle } from "@/lib/offline/types";
import { keepRegister } from "@/lib/offline/sync";
import { useOfflineBundle, useOutboxEntry } from "@/lib/offline/use-bundle";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import {
  DeviceLoading,
  DeviceNotice,
  DeviceReadError,
  NothingDownloaded,
} from "@/components/offline/school/common";

import { ConflictResolver } from "./ConflictResolver";
import { RegisterEditor } from "./RegisterEditor";
import { RosterResolver } from "./RosterResolver";

const DAY = /^\d{4}-\d{2}-\d{2}$/;

export function Frame({
  title,
  date,
  status,
  children,
}: {
  title: string;
  date?: string;
  status?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-h-0 flex-col">
      <PageHeader
        crumbs={[
          { label: "Offline", href: "/offline" },
          { label: "Registers", href: date ? `/offline/registers?date=${date}` : "/offline/registers" },
        ]}
        title={title}
        status={status}
      />
      {children}
    </div>
  );
}

export function DeviceBanner({
  summary,
  problem,
  onDiscard,
}: {
  summary: OutboxSummary | null;
  problem: string | undefined;
  onDiscard: () => void;
}) {
  const { formatDateTime } = useSettings();
  return (
    <div
      role="status"
      data-testid="device-banner"
      className="mx-6 mt-4 flex flex-wrap items-start justify-between gap-3 rounded-lg border border-blue-500/30 bg-blue-500/5 px-4 py-3 text-sm text-foreground"
    >
      <div className="min-w-0 space-y-1">
        <p>
          Registers taken here are saved on this device and sent automatically when you&apos;re
          connected.
        </p>
        {summary && (
          <p>
            Saved on this device {formatDateTime(summary.updatedAt)} ·{" "}
            <span className="font-medium">{OUTBOX_STATE_LABELS[summary.state]}</span>
          </p>
        )}
        {summary?.state === "refused" && problem && (
          <p className="text-destructive">
            Not accepted: {problem} Correct the register and save it again to send it again.
          </p>
        )}
        {summary?.state === "waiting_network" && problem && (
          <p className="text-muted-foreground">{problem}</p>
        )}
      </div>
      {summary && <GhostButton onClick={onDiscard}>Discard from this device</GhostButton>}
    </div>
  );
}

function TakeRegister({
  school,
  attendance,
  cls,
  date,
}: {
  school: SchoolBundle;
  attendance: AttendanceBundle;
  cls: OfflineClass;
  date: string;
}) {
  const { formatDate, formatDateTime } = useSettings();
  const entryId = registerEntryId(cls.id, date);
  const entry = useOutboxEntry<RegisterChange>(entryId);
  const [dirty, setDirty] = useState(false);
  const { dialog } = useUnsavedChanges(dirty);
  const [discardOpen, setDiscardOpen] = useState(false);
  const [discarding, setDiscarding] = useState(false);
  const [discardError, setDiscardError] = useState<string | null>(null);
  const onDirtyChange = useCallback((d: boolean) => setDirty(d), []);

  const queued = entry.data;
  const saved =
    attendance.registers.find((r) => r.class_id === cls.id && r.date === date) ?? null;

  // The editor starts again from what the device holds whenever that changes
  // (saved, sent, settled, discarded), but never under unsaved changes.
  const stamp = `${queued?.summary.updatedAt ?? ""}|${queued?.summary.state ?? ""}|${saved?.updated_at ?? ""}|${saved ? "s" : ""}`;
  const [shown, setShown] = useState({ stamp, version: 0 });
  if (!dirty && shown.stamp !== stamp) setShown({ stamp, version: shown.version + 1 });

  const today = todayIn(school.time_zone);
  const mode = attendanceMode(attendance);
  // By lesson, the server works the day's register out from the lessons and
  // refuses one taken by hand.
  const problem =
    dayProblem(school, date, today, formatDate) ??
    windowProblem(registerWindow(school, attendance, today), date, formatDate) ??
    (mode === "lesson" ? BY_LESSON : null);
  const term = termOn(school, date);
  const state = queued?.summary.state ?? null;

  const discard = async () => {
    setDiscarding(true);
    setDiscardError(null);
    try {
      await discardEntry(entryId);
      setDirty(false);
      setDiscardOpen(false);
      toast("Discarded from this device");
    } catch (err) {
      setDiscardError(err instanceof Error ? err.message : "Couldn't discard the register.");
    } finally {
      setDiscarding(false);
    }
  };

  const pill = queued ? (
    NEEDS_ATTENTION.has(queued.summary.state) ? (
      <StatusPill tone="warn">Needs attention</StatusPill>
    ) : (
      <StatusPill tone="info">Saved on this device</StatusPill>
    )
  ) : saved ? (
    <StatusPill tone="good">Taken</StatusPill>
  ) : (
    <StatusPill tone="neutral">Not taken</StatusPill>
  );

  let body: React.ReactNode;
  if (entry.loading) body = <DeviceLoading />;
  else if (entry.error) body = <DeviceReadError message={entry.error} />;
  else if (queued && state === "conflict" && queued.change.server) {
    body = (
      <ConflictResolver
        key={shown.version}
        entryId={entryId}
        change={queued.change}
        server={queued.change.server}
        keepTheirs={keepRegister}
        school={school}
        attendance={attendance}
        onDirtyChange={onDirtyChange}
        onDone={() => setDirty(false)}
      />
    );
  } else if (queued && state === "roster_changed") {
    body = (
      <RosterResolver
        key={shown.version}
        entryId={entryId}
        change={queued.change}
        school={school}
        attendance={attendance}
        onDirtyChange={onDirtyChange}
        onDone={() => setDirty(false)}
      />
    );
  } else {
    body = (
      <>
        {problem && (
          <div
            role="status"
            data-testid="day-problem"
            className="mx-6 mt-4 rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-sm text-amber-800 dark:text-amber-300"
          >
            {problem}
          </div>
        )}
        <RegisterEditor
          key={shown.version}
          school={school}
          attendance={attendance}
          cls={cls}
          date={date}
          saved={saved}
          queued={queued ? { state: queued.summary.state, change: queued.change } : null}
          problem={problem}
          onDirtyChange={onDirtyChange}
        />
      </>
    );
  }

  return (
    <Frame title={`Register · ${cls.name}`} date={date} status={pill}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-6 pt-4 text-sm">
        <span className="font-medium text-foreground">
          {WEEKDAY_LABELS[weekdayOf(date)]}, {formatDate(date)}
        </span>
        {term && <span className="text-muted-foreground">{term.name}</span>}
        {saved?.taken_at && (
          <span className="text-muted-foreground">
            Taken by {saved.taken_by ?? "someone"} on {formatDateTime(saved.taken_at)}
          </span>
        )}
        {mode !== "daily" && (
          <Link
            href={`/offline/registers?date=${date}&class=${encodeURIComponent(cls.id)}`}
            className="font-medium text-primary underline-offset-2 hover:underline"
          >
            This class&apos;s lessons
          </Link>
        )}
      </div>
      <DeviceBanner
        summary={queued?.summary ?? null}
        problem={queued?.change.problem}
        onDiscard={() => {
          setDiscardError(null);
          setDiscardOpen(true);
        }}
      />
      {body}
      <ConfirmDialog
        open={discardOpen}
        title="Discard this register from the device?"
        message={
          <>
            The marks saved on this device for {cls.name} on {formatDate(date)}{" "}haven&apos;t been sent
            and will be lost.{" "}
            {saved
              ? "The register stays as it was last downloaded."
              : "The register stays not taken."}
          </>
        }
        confirmLabel="Discard"
        destructive
        pending={discarding}
        error={discardError}
        onConfirm={discard}
        onCancel={() => setDiscardOpen(false)}
      />
      {dialog}
    </Frame>
  );
}

export function OfflineTakeRegister() {
  const params = useSearchParams();
  const classId = params.get("class") ?? "";
  const dateParam = params.get("date") ?? "";
  const school = useOfflineBundle("school");
  const attendance = useOfflineBundle("attendance");

  if (school.loading || attendance.loading) {
    return (
      <Frame title="Take register">
        <DeviceLoading />
      </Frame>
    );
  }
  if (school.error || attendance.error) {
    return (
      <Frame title="Take register">
        <DeviceReadError message={(school.error ?? attendance.error)!} />
      </Frame>
    );
  }
  if (!school.data) {
    return (
      <Frame title="Take register">
        <NothingDownloaded />
      </Frame>
    );
  }
  if (!attendance.data) {
    return (
      <Frame title="Take register">
        <DeviceNotice title="Registers weren't downloaded to this device">
          Your account has no access to Attendance, so this device can&apos;t take registers.
        </DeviceNotice>
      </Frame>
    );
  }
  const cls = school.data.classes.find((c) => c.id === classId);
  if (!cls) {
    return (
      <Frame title="Take register">
        <RecordNotFound listHref="/offline/registers" listLabel="Registers" what="class" />
      </Frame>
    );
  }
  if (!attendance.data.class_ids.includes(cls.id)) {
    return (
      <Frame title={`Register · ${cls.name}`}>
        <DeviceNotice title={`Registers for ${cls.name} weren't downloaded to this device`}>
          Only the classes downloaded with their registers can be taken here.
        </DeviceNotice>
      </Frame>
    );
  }
  const date = DAY.test(dateParam) ? dateParam : todayIn(school.data.time_zone);
  return (
    <TakeRegister
      key={`${cls.id}-${date}`}
      school={school.data}
      attendance={attendance.data}
      cls={cls}
      date={date}
    />
  );
}
