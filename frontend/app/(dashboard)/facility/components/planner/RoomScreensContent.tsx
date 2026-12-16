"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AlertCircle, Ban, ChevronLeft, ChevronRight, Loader2, Plus, Search } from "lucide-react";

import { getRooms } from "@/lib/facility";
import {
  ROOM_SCREEN_STATUS_LABELS,
  createRoomScreen,
  listRoomScreens,
  newRoomScreenCode,
  revokeRoomScreens,
  type RoomScreen,
} from "@/lib/facility-planner";
import { queryKeys } from "@/lib/query-keys";

import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { SortHeader } from "@/components/shared/SortHeader";
import { useSettings } from "@/context/settings-context";

import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { ariaSort, nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { useUrlFilters } from "@/lib/use-url-filters";

import { BUTTON_PRIMARY, BUTTON_SECONDARY, BUTTON_SMALL, Pill, inputCls } from "./parts";
import { PRODUCT_NAME } from "@/lib/product";

// Room screens: tablets enrolled to one room each. A screen holds no Kamilora login,
// only a device key that reads that room's tasks for today and records
// check-ins; people record with their phone (QR code) or their room PIN.

const PAGE_SIZE = 25;
const FILTER_DEFAULTS = { q: "", sort: "name", dir: "asc" as SortDir, page: "1" };
const TONES = { waiting: "amber", code_expired: "slate", enrolled: "emerald", revoked: "red" } as const;
const th = "px-4 py-2.5 text-left text-xs font-medium text-muted-foreground uppercase tracking-wide whitespace-nowrap";

export function RoomScreensContent() {
  const qc = useQueryClient();
  const { formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const sortState = { sort: filters.sort, dir: filters.dir };
  const page = Math.max(1, Number(filters.page) || 1);
  const [creating, setCreating] = useState(false);
  const [code, setCode] = useState<{ name: string; room: string; code: string } | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [confirm, setConfirm] = useState(false);
  const { data, isLoading, error } = useQuery({ queryKey: queryKeys.facility.roomScreens(), queryFn: listRoomScreens });
  const rows = useMemo(() => {
    const t = filters.q.trim().toLowerCase();
    const filtered = (data ?? []).filter((s) => !t || `${s.name} ${s.room_name}`.toLowerCase().includes(t));
    return sortRows(filtered, sortState, {
      name: (s) => s.name,
      room: (s) => s.room_name,
      status: (s) => ROOM_SCREEN_STATUS_LABELS[s.status],
      seen: (s) => s.last_seen_at ?? "",
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, filters.q, filters.sort, filters.dir]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const shown = rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const selectable = shown.filter((s) => s.status !== "revoked").map((s) => s.id);
  const onSort = (field: string) => {
    const next = nextSort(sortState, field);
    setFilters({ sort: next.sort, dir: next.dir, page: "1" });
  };
  const refresh = () => void qc.invalidateQueries({ queryKey: queryKeys.facility.roomScreens() });
  const revoke = useMutation({
    mutationFn: () => revokeRoomScreens(selected),
    onSuccess: (r) => {
      refresh();
      setSelected([]);
      setConfirm(false);
      toast(`${r.revoked} room screen${r.revoked === 1 ? "" : "s"} revoked.`);
    },
  });
  const reissue = useMutation({
    mutationFn: (s: RoomScreen) => newRoomScreenCode(s.id),
    onSuccess: (r) => {
      refresh();
      setCode({ name: r.screen.name, room: r.screen.room_name, code: r.code });
    },
    onError: (e) => toast(formErrorFrom(e, "Couldn't make a new code.") ?? "Couldn't make a new code.", "error"),
  });

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div className="min-w-0">
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Room screens</h1>
        </div>
        <PermissionGate appId="facility" action="manage_config">
          <div className="flex flex-wrap items-center gap-2">
            {selected.length ? (
              <button type="button" className={BUTTON_SECONDARY} onClick={() => setConfirm(true)}>
                <Ban className="size-3.5" /> Revoke ({selected.length})
              </button>
            ) : null}
            <button type="button" className={BUTTON_PRIMARY} onClick={() => setCreating(true)}>
              <Plus className="size-3.5" /> New room screen
            </button>
          </div>
        </PermissionGate>
      </div>
      <div className="flex-1 min-h-0 overflow-auto">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center px-4 py-3 border-b border-border bg-card/30">
          <div className="relative flex-1 min-w-[180px]">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
            <input
              type="text"
              aria-label="Search room screens"
              placeholder="Screen or room"
              maxLength={100}
              value={filters.q}
              onChange={(e) => setFilters({ q: e.target.value, page: "1" })}
              className="w-full rounded-lg border border-border bg-card pl-8 pr-3 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
            />
          </div>
        </div>
        <p className="px-4 py-3 text-xs text-muted-foreground">
          A room screen is a tablet that shows a room&apos;s planned tasks for today. It has no {PRODUCT_NAME}{" "}login: it is enrolled
          with a one-time code and can only show that room&apos;s tasks and record them. People record with their own
          phone (the QR code on the screen) or their room PIN, never their e-signature PIN.
        </p>
        {error ? (
          <div className="mx-4 mb-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formErrorFrom(error, "Couldn't load the room screens.")}
          </div>
        ) : null}
        <div className="mx-4 mb-4 rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <th className="w-8 px-3 py-2.5">
                    <PermissionGate appId="facility" action="manage_config">
                      <input
                        type="checkbox"
                        aria-label="Select the room screens on this page"
                        disabled={!selectable.length}
                        checked={selectable.length > 0 && selectable.every((id) => selected.includes(id))}
                        onChange={(e) =>
                          setSelected(
                            e.target.checked
                              ? [...new Set([...selected, ...selectable])]
                              : selected.filter((id) => !selectable.includes(id)),
                          )
                        }
                      />
                    </PermissionGate>
                  </th>
                  {(
                    [
                      ["name", "Screen"],
                      ["room", "Room"],
                      ["status", "Status"],
                      ["seen", "Last seen"],
                    ] as const
                  ).map(([field, label]) => (
                    <th key={field} aria-sort={ariaSort(field, sortState)} className={th}>
                      <SortHeader field={field} state={sortState} onSort={onSort}>
                        {label}
                      </SortHeader>
                    </th>
                  ))}
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody>
                {isLoading
                  ? Array.from({ length: 3 }).map((_, i) => (
                      <tr key={i} className="border-b border-border animate-pulse">
                        <td className="px-4 py-3" colSpan={6}>
                          <div className="h-3 bg-muted rounded w-48" />
                        </td>
                      </tr>
                    ))
                  : shown.map((s) => (
                      <tr key={s.id} className="border-b border-border last:border-0 hover:bg-muted/20">
                        <td className="px-3 py-3">
                          {s.status !== "revoked" ? (
                            <PermissionGate appId="facility" action="manage_config">
                              <input
                                type="checkbox"
                                aria-label={`Select ${s.name}`}
                                checked={selected.includes(s.id)}
                                onChange={(e) =>
                                  setSelected(e.target.checked ? [...selected, s.id] : selected.filter((x) => x !== s.id))
                                }
                              />
                            </PermissionGate>
                          ) : null}
                        </td>
                        <td className="px-4 py-3 max-w-[220px] truncate" title={s.name}>
                          {s.name}
                        </td>
                        <td className="px-4 py-3 max-w-[200px] truncate" title={s.room_name}>
                          {s.room_name}
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          <Pill tone={TONES[s.status]}>{ROOM_SCREEN_STATUS_LABELS[s.status]}</Pill>
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-xs text-muted-foreground">
                          {s.last_seen_at ? formatDateTime(s.last_seen_at) : "Never"}
                        </td>
                        <td className="px-4 py-3 text-right">
                          {s.status !== "revoked" ? (
                            <PermissionGate appId="facility" action="manage_config">
                              <button
                                type="button"
                                className={BUTTON_SMALL}
                                disabled={reissue.isPending}
                                title="A new one-time code; a tablet enrolled before must enrol again"
                                onClick={() => reissue.mutate(s)}
                              >
                                New code
                              </button>
                            </PermissionGate>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                {!isLoading && shown.length === 0 ? (
                  <tr>
                    <td className="px-4 py-10 text-center text-sm text-muted-foreground" colSpan={6}>
                      {data?.length ? "No room screen matches." : "No room screens yet."}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          {!isLoading && rows.length ? (
            <div className="flex items-center justify-between px-4 py-3 text-xs text-muted-foreground border-t border-border">
              <span>
                Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, rows.length)} of {rows.length}
                {filters.q ? " (filtered)" : ""}
              </span>
              {pages > 1 ? (
                <div className="flex items-center gap-1">
                  <button type="button" aria-label="Previous page" title="Previous page" disabled={page <= 1} onClick={() => setFilters({ page: String(page - 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                    <ChevronLeft className="size-3.5" />
                  </button>
                  <span className="px-2">
                    {page} / {pages}
                  </span>
                  <button type="button" aria-label="Next page" title="Next page" disabled={page >= pages} onClick={() => setFilters({ page: String(page + 1) })} className="flex items-center justify-center size-7 rounded-md border border-border hover:bg-muted/50 disabled:opacity-40">
                    <ChevronRight className="size-3.5" />
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
      {creating ? (
        <NewScreenDialog
          onClose={() => setCreating(false)}
          onMade={(c) => {
            setCreating(false);
            refresh();
            setCode(c);
          }}
        />
      ) : null}
      {code ? <CodeDialog {...code} onClose={() => setCode(null)} /> : null}
      <ConfirmDialog
        open={confirm}
        title="Revoke room screens?"
        message={`${selected.length} room screen${selected.length === 1 ? "" : "s"} will stop working at once. A revoked screen can't be used again; make a new one to replace it.`}
        confirmLabel="Revoke"
        destructive
        pending={revoke.isPending}
        error={revoke.error}
        onConfirm={() => revoke.mutate()}
        onCancel={() => {
          setConfirm(false);
          revoke.reset();
        }}
      />
    </div>
  );
}

function NewScreenDialog({
  onClose,
  onMade,
}: {
  onClose: () => void;
  onMade: (c: { name: string; room: string; code: string }) => void;
}) {
  const [room, setRoom] = useState("");
  const [name, setName] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const { guard, dialog } = useUnsavedChanges(!!(room || name.trim()));
  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list({}),
    queryFn: () => getRooms(),
    staleTime: 5 * 60 * 1000,
  });
  const save = useMutation({
    mutationFn: () => createRoomScreen({ room_id: room, name: name.trim() || null }),
    onSuccess: (r) => onMade({ name: r.screen.name, room: r.screen.room_name, code: r.code }),
    onError: (e) => {
      const f = fieldErrorsFrom(e);
      setErrors(f);
      setFormError(Object.keys(f).length ? null : formErrorFrom(e, "Couldn't make the room screen."));
    },
  });
  function submit() {
    if (!room) {
      setErrors({ room_id: "Room is required." });
      return;
    }
    save.mutate();
  }
  return (
    <Modal open onClose={() => guard(onClose)} title="New room screen">
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Room
          <SearchableSelect
            value={room}
            onChange={(v) => {
              setRoom(v);
              setErrors(clearField(errors, "room_id"));
            }}
            options={rooms.filter((r) => r.is_active !== false).map((r) => ({ value: r.id, label: r.name }))}
            placeholder="Choose a room"
          />
          {errors.room_id ? <span className="text-destructive">{errors.room_id}</span> : null}
        </div>
        <label className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          Name (optional)
          <input
            type="text"
            aria-label="Name"
            className={inputCls}
            maxLength={120}
            value={name}
            placeholder="The room's name"
            onChange={(e) => {
              setName(e.target.value);
              setErrors(clearField(errors, "name"));
            }}
          />
          {errors.name ? <span className="text-destructive">{errors.name}</span> : null}
        </label>
        {formError ? <p className="text-sm text-destructive">{formError}</p> : null}
      </div>
      <div className="mt-5 flex justify-end gap-2">
        <button type="button" className={BUTTON_SECONDARY} onClick={() => guard(onClose)}>
          Cancel
        </button>
        <button type="button" className={BUTTON_PRIMARY} disabled={save.isPending} onClick={submit}>
          {save.isPending ? <Loader2 className="size-3.5 animate-spin" /> : null}
          Make the screen
        </button>
      </div>
      {dialog}
    </Modal>
  );
}

function CodeDialog({ name, room, code, onClose }: { name: string; room: string; code: string; onClose: () => void }) {
  const url = typeof window !== "undefined" ? `${window.location.origin}/room-screen` : "/room-screen";
  return (
    <Modal open onClose={onClose} title={`Enrol ${name}`}>
      <div className="flex flex-col gap-4 text-sm">
        <p>
          On the tablet in <strong>{room}</strong>, open <strong className="break-all">{url}</strong> and enter this code:
        </p>
        <p className="rounded-lg border border-border bg-muted/40 py-4 text-center font-mono text-3xl font-semibold tracking-[0.2em]">
          {code}
        </p>
        <p className="text-xs text-muted-foreground">
          It works once, for 15 minutes, and isn&apos;t shown again. Lost it? Use New code on the screen&apos;s row.
        </p>
      </div>
      <div className="mt-5 flex justify-end">
        <button type="button" className={BUTTON_PRIMARY} onClick={onClose}>
          Done
        </button>
      </div>
    </Modal>
  );
}
