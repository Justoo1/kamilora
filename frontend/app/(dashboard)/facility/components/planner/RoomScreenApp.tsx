"use client";

import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Delete, Loader2, MonitorSmartphone, X } from "lucide-react";

import {
  checkInOnScreen,
  enrolScreen,
  getScreenAgenda,
  storeKey,
  storedKey,
  type RoomScreenAgenda,
  type RoomScreenTask,
} from "@/lib/room-screen";

import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { useSettings } from "@/context/settings-context";

import { ApiError } from "@/lib/api-client";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { cn } from "@/lib/utils";
import { PRODUCT_NAME } from "@/lib/product";

// The room screen tablet (room_screens.py on the server says why it is built
// this way): enrolled with a one-time code, no Kamilora login. People record a task
// with their own phone (the QR code) or, without one, their room PIN on a
// shuffled keypad. Never the e-signature PIN.

const AGENDA_KEY = ["room-screen", "agenda"] as const;
const IDLE_MS = 60_000;

const subscribeNothing = () => () => {};

export function RoomScreenApp() {
  // The device key lives in this tablet's storage; read it once in the browser.
  const inBrowser = useSyncExternalStore(subscribeNothing, () => true, () => false);
  const [changed, setKey] = useState<string | null | undefined>(undefined);
  const key = changed !== undefined ? changed : inBrowser ? storedKey() : null;
  if (!inBrowser) return null;
  return key ? (
    <Agenda
      onLost={() => {
        storeKey(null);
        setKey(null);
      }}
    />
  ) : (
    <Enrol
      onDone={(k) => {
        storeKey(k);
        setKey(k);
      }}
    />
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return <div className="min-h-screen bg-background text-foreground">{children}</div>;
}

function Enrol({ onDone }: { onDone: (key: string) => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const enrol = useMutation({
    mutationFn: () => enrolScreen(code),
    onSuccess: (r) => onDone(r.token),
    onError: (e) => setError(fieldErrorsFrom(e).code ?? formErrorFrom(e, "Couldn't enrol this tablet.")),
  });
  return (
    <Shell>
      <div className="mx-auto flex max-w-md flex-col gap-5 px-6 py-20">
        <MonitorSmartphone className="size-10 text-primary" />
        <div>
          <h1 className="text-xl font-semibold">Set up this room screen</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Enter the code from Facility → Configuration → Room Screens. It works once, for 15 minutes.
          </p>
        </div>
        <input
          aria-label="Enrolment code"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          maxLength={11}
          className="rounded-lg border border-border bg-card px-4 py-3 text-center font-mono text-2xl tracking-[0.2em] uppercase focus:outline-none focus:ring-2 focus:ring-primary"
          placeholder="XXXXX-XXXXX"
          value={code}
          onChange={(e) => {
            setCode(e.target.value.toUpperCase());
            setError(null);
          }}
        />
        {error ? <p className="text-sm text-destructive">{error}</p> : null}
        <button
          type="button"
          className="flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-3 text-sm font-medium text-primary-foreground disabled:opacity-50"
          disabled={code.replace(/[^A-Z0-9]/g, "").length !== 10 || enrol.isPending}
          onClick={() => enrol.mutate()}
        >
          {enrol.isPending ? <Loader2 className="size-4 animate-spin" /> : null}
          Enrol this tablet
        </button>
      </div>
    </Shell>
  );
}

function Agenda({ onLost }: { onLost: () => void }) {
  const { formatDate } = useSettings();
  const [recording, setRecording] = useState<RoomScreenTask | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const { data, error, isLoading } = useQuery({
    queryKey: AGENDA_KEY,
    queryFn: getScreenAgenda,
    refetchInterval: 60_000,
    retry: (n, e) => !(e instanceof ApiError && e.status === 403) && n < 3,
  });
  useEffect(() => {
    if (error instanceof ApiError && error.status === 403) onLost();
  }, [error, onLost]);
  useEffect(() => {
    if (!done) return;
    const t = setTimeout(() => setDone(null), 6000);
    return () => clearTimeout(t);
  }, [done]);

  return (
    <Shell>
      <div className="flex flex-col gap-4 p-5 lg:flex-row">
        <div className="flex-1 min-w-0 flex flex-col gap-4">
          <div className="flex flex-wrap items-end justify-between gap-2">
            <div className="min-w-0">
              <p className="text-xs text-muted-foreground">{data?.screen}</p>
              <h1 className="truncate text-2xl font-semibold" title={data?.room_name}>
                {data?.room_name ?? "Room screen"}
              </h1>
            </div>
            {data ? <p className="text-sm text-muted-foreground">{formatDate(data.date)}</p> : null}
          </div>
          {done ? (
            <p className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm text-emerald-900 dark:bg-emerald-950 dark:text-emerald-100">
              {done}
            </p>
          ) : null}
          {error && !(error instanceof ApiError && error.status === 403) ? (
            <p className="text-sm text-destructive">{formErrorFrom(error, "Couldn't load today's tasks.")}</p>
          ) : null}
          {isLoading ? <div className="h-40 animate-pulse rounded-xl border border-border bg-card" /> : null}
          {data && data.tasks.length === 0 ? (
            <p className="rounded-xl border border-border bg-card px-4 py-10 text-center text-muted-foreground">
              No planned tasks in this room today.
            </p>
          ) : null}
          <ul className="flex flex-col gap-3">
            {(data?.tasks ?? []).map((t) => (
              <li key={t.task_id} className="rounded-xl border border-border bg-card p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-mono text-sm text-muted-foreground">
                      {t.start}–{t.end}
                    </p>
                    <p className="text-lg font-medium truncate" title={t.title}>
                      {t.title}
                    </p>
                    <p className="text-sm text-muted-foreground truncate">
                      {t.people.map((p) => p.name).join(", ") || "Nobody planned"}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-2">
                    <span className="rounded-full bg-muted px-3 py-1 text-xs font-medium">{t.state_label}</span>
                    {t.open && t.people.length ? (
                      <button
                        type="button"
                        className="rounded-lg border border-border px-4 py-2 text-sm font-medium hover:bg-muted/50"
                        onClick={() => setRecording(t)}
                      >
                        Record with room PIN
                      </button>
                    ) : null}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        </div>
        {data ? (
          <aside className="lg:w-72 shrink-0 rounded-xl border border-border bg-white p-4 text-center text-gray-900">
            <div className="mx-auto w-fit" dangerouslySetInnerHTML={{ __html: data.qr_svg }} />
            <p className="mt-3 text-sm font-medium">Scan with your phone</p>
            <p className="text-xs text-gray-600">
              Opens your tasks in this room in {PRODUCT_NAME}, signed in as you. The safest way to record.
            </p>
          </aside>
        ) : null}
      </div>
      {recording && data ? (
        <RecordDialog
          key={recording.task_id}
          task={recording}
          agenda={data}
          onClose={() => setRecording(null)}
          onDone={(msg) => {
            setRecording(null);
            setDone(msg);
          }}
        />
      ) : null}
    </Shell>
  );
}

function shuffledDigits(): string[] {
  const d = "0123456789".split("");
  const r = new Uint32Array(d.length);
  crypto.getRandomValues(r);
  for (let i = d.length - 1; i > 0; i--) {
    const j = r[i] % (i + 1);
    [d[i], d[j]] = [d[j], d[i]];
  }
  return d;
}

function RecordDialog({
  task,
  agenda,
  onClose,
  onDone,
}: {
  task: RoomScreenTask;
  agenda: RoomScreenAgenda;
  onClose: () => void;
  onDone: (msg: string) => void;
}) {
  const qc = useQueryClient();
  const [person, setPerson] = useState("");
  const [action, setAction] = useState("");
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState<string | null>(null);
  const digits = useMemo(() => shuffledDigits(), []);
  const idle = useRef<ReturnType<typeof setTimeout> | null>(null);
  // A half-entered PIN never stays on a shared screen.
  const touch = () => {
    if (idle.current) clearTimeout(idle.current);
    idle.current = setTimeout(onClose, IDLE_MS);
  };
  useEffect(() => {
    touch();
    return () => {
      if (idle.current) clearTimeout(idle.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const save = useMutation({
    mutationFn: () =>
      checkInOnScreen({
        task_id: task.task_id,
        user_id: person,
        pin,
        action,
        reason: action === "not_done" ? reason : null,
        note: note.trim() || null,
      }),
    onSuccess: (r) => {
      void qc.invalidateQueries({ queryKey: AGENDA_KEY });
      const label = agenda.actions.find((a) => a.code === action)?.label ?? action;
      onDone(`Recorded: ${label} for ${task.title}, by ${r.name}.`);
    },
    onError: (e) => {
      setPin("");
      const f = fieldErrorsFrom(e);
      setError(f.pin ?? f.user_id ?? f.reason ?? f.note ?? formErrorFrom(e, "Couldn't record it."));
    },
  });
  const chosen = task.people.find((p) => p.user_id === person);
  const missing = !person
    ? "Choose your name."
    : !action
      ? "Choose what to record."
      : action === "not_done" && !reason
        ? "Choose why it couldn't be done."
        : pin.length !== 6
          ? "Enter your 6-digit room PIN."
          : null;
  const press = (d: string) => {
    touch();
    setError(null);
    setPin((p) => (p.length < 6 ? p + d : p));
  };

  return (
    <Modal open onClose={onClose} title={task.title} maxWidth="max-w-xl">
      <div className="flex flex-col gap-4" onPointerDown={touch}>
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium text-muted-foreground">Who are you?</p>
          <div className="flex flex-wrap gap-2">
            {task.people.map((p) => (
              <button
                key={p.user_id}
                type="button"
                disabled={!p.has_pin}
                title={p.has_pin ? undefined : "No room PIN yet: scan the QR code with your phone, or set a PIN on My Tasks."}
                onClick={() => {
                  setPerson(p.user_id);
                  setPin("");
                  setError(null);
                }}
                className={cn(
                  "rounded-lg border px-3 py-2 text-sm disabled:opacity-40",
                  person === p.user_id ? "border-primary bg-primary/10 font-medium" : "border-border",
                )}
              >
                {p.name}
              </button>
            ))}
          </div>
        </div>
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium text-muted-foreground">Record</p>
          <div className="flex flex-wrap gap-2">
            {agenda.actions.map((a) => (
              <button
                key={a.code}
                type="button"
                onClick={() => setAction(a.code)}
                className={cn(
                  "rounded-lg border px-3 py-2 text-sm",
                  action === a.code ? "border-primary bg-primary/10 font-medium" : "border-border",
                )}
              >
                {a.label}
              </button>
            ))}
          </div>
          {action === "not_done" ? (
            <div className="flex flex-col gap-2">
              <SearchableSelect
                value={reason}
                onChange={setReason}
                options={agenda.not_done_reasons.map((r) => ({ value: r.code, label: r.label }))}
                placeholder="Why couldn't it be done?"
              />
              <input
                aria-label="Note"
                maxLength={1000}
                className="rounded-lg border border-border bg-card px-3 py-2 text-sm"
                placeholder="Note (needed for Other)"
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
            </div>
          ) : null}
        </div>
        {chosen ? (
          <div className="flex flex-col items-center gap-3">
            <p className="text-xs font-medium text-muted-foreground">Room PIN for {chosen.name} (not your e-signature PIN)</p>
            <div className="flex gap-2" aria-label={`${pin.length} of 6 digits entered`}>
              {Array.from({ length: 6 }).map((_, i) => (
                <span key={i} className={cn("size-3 rounded-full border border-foreground/40", i < pin.length && "bg-foreground")} />
              ))}
            </div>
            <div className="grid grid-cols-3 gap-2">
              {digits.slice(0, 9).map((d) => (
                <button key={d} type="button" className="size-14 rounded-lg border border-border text-xl font-medium hover:bg-muted/50" onClick={() => press(d)}>
                  {d}
                </button>
              ))}
              <button type="button" aria-label="Clear" title="Clear" className="size-14 rounded-lg border border-border hover:bg-muted/50" onClick={() => setPin("")}>
                <X className="mx-auto size-5" />
              </button>
              <button type="button" className="size-14 rounded-lg border border-border text-xl font-medium hover:bg-muted/50" onClick={() => press(digits[9])}>
                {digits[9]}
              </button>
              <button type="button" aria-label="Delete a digit" title="Delete a digit" className="size-14 rounded-lg border border-border hover:bg-muted/50" onClick={() => setPin((p) => p.slice(0, -1))}>
                <Delete className="mx-auto size-5" />
              </button>
            </div>
          </div>
        ) : null}
        {error ? <p className="text-center text-sm text-destructive">{error}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className="rounded-lg border border-border px-4 py-2 text-sm" onClick={onClose}>
          Cancel
        </button>
        <button
          type="button"
          className="flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
          disabled={!!missing || save.isPending}
          title={missing ?? undefined}
          onClick={() => save.mutate()}
        >
          {save.isPending ? <Loader2 className="size-4 animate-spin" /> : null}
          Record
        </button>
      </div>
    </Modal>
  );
}
