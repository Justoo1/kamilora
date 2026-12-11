"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  DndContext,
  PointerSensor,
  useDraggable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { AlertCircle, Link2, Loader2, LayoutGrid, Plus, Trash2 } from "lucide-react";

import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createRoomConnection,
  deleteRoomConnection,
  getFloorLayout,
  getFloors,
  updateRoomLayout,
  type ConnectionType,
  type FloorLayoutRoom,
  type RoomConnectionResponse,
  type RoomLayoutUpdate,
  type RoomStatus,
} from "@/lib/facility";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Modal } from "@/components/shared/Modal";
import { cn } from "@/lib/utils";

// ── Canvas geometry ──────────────────────────────────────────────────────────
// A fixed-size design surface rather than a responsive one: `layout_left/top`
// are absolute coordinates stored per room, so the canvas they are measured
// against has to be the same on every screen. Narrow viewports scroll it.

const CANVAS_W = 1400;
const CANVAS_H = 900;

const DEFAULT_W = 150;
const DEFAULT_H = 96;
const MIN_W = 80;
const MIN_H = 56;

/** Trailing debounce on the layout PATCH — a drag or a resize fires one request
 * once the pointer settles, never one per pointer-move frame (ERP-530). */
const SAVE_DEBOUNCE_MS = 400;

const STATUS_CLASSES: Record<RoomStatus, string> = {
  available: "border-emerald-500/60 bg-emerald-50/80 dark:bg-emerald-950/40",
  occupied: "border-amber-500/60 bg-amber-50/80 dark:bg-amber-950/40",
  maintenance: "border-border bg-muted/60",
};

/** Solid door, dashed hallway, dotted "just adjacent" — the three edge kinds
 * read apart at a glance without a legend colour. */
const CONNECTION_DASH: Record<ConnectionType, string | undefined> = {
  door: undefined,
  hallway: "8 5",
  adjacent: "2 5",
};

const CONNECTION_TYPES: { value: ConnectionType; label: string }[] = [
  { value: "door", label: "Door" },
  { value: "hallway", label: "Hallway" },
  { value: "adjacent", label: "Adjacent" },
];

const selectClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), max);
}

/** A room's stored placement, or null when it has never been placed — those go
 * to the "unplaced" panel instead of stacking invisibly at (0, 0). */
function serverBox(room: FloorLayoutRoom): Box | null {
  if (room.layout_left === null || room.layout_top === null) return null;
  return {
    left: Number(room.layout_left),
    top: Number(room.layout_top),
    width: room.layout_width === null ? DEFAULT_W : Number(room.layout_width),
    height: room.layout_height === null ? DEFAULT_H : Number(room.layout_height),
  };
}

// ── Page ─────────────────────────────────────────────────────────────────────

export function FloorPlanContent() {
  const perms = useAppPermissions("facility");
  // The backend gates every layout write on `manage_config` (not `update`) —
  // a floor plan is facility configuration, the same grant that guards the
  // Rooms/Floors admin screens. The read is `facility:read`, so every role
  // lands on the identical canvas with the editing affordances withheld.
  const canManage = perms.has("manage_config");

  const [selectedFloorId, setSelectedFloorId] = useState("");

  const { data: floors = [], isLoading: floorsLoading } = useQuery({
    queryKey: queryKeys.facility.floors(),
    queryFn: () => getFloors(),
    staleTime: 5 * 60 * 1000,
  });

  // Fall back to the first floor rather than syncing state in an effect.
  const floorId = selectedFloorId || floors[0]?.id || "";

  const {
    data: layout,
    isLoading: layoutLoading,
    error,
  } = useQuery({
    queryKey: queryKeys.facility.floorLayout(floorId),
    queryFn: () => getFloorLayout(floorId),
    enabled: !!floorId,
  });

  const loading = floorsLoading || (!!floorId && layoutLoading);

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center justify-between border-b border-border bg-card/50 px-5 py-3.5">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility</p>
          <h1 className="text-base font-semibold leading-tight text-foreground">Floor Plan</h1>
        </div>
        <select
          value={floorId}
          onChange={(e) => setSelectedFloorId(e.target.value)}
          className={selectClass}
          disabled={floors.length === 0}
        >
          {floors.length === 0 && <option value="">No floors configured</option>}
          {floors.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
      </div>

      {error && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error.message}
        </div>
      )}

      {loading && (
        <div className="flex-1 p-4">
          <div className="h-full animate-pulse rounded-xl border border-border bg-muted/30" />
        </div>
      )}

      {!loading && !floorId && (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 text-center">
          <LayoutGrid className="size-12 text-primary/20" />
          <p className="text-sm font-semibold text-foreground">No floors configured</p>
          <p className="text-xs text-muted-foreground">
            Add a floor under Configuration before laying out its rooms.
          </p>
        </div>
      )}

      {!loading && layout && (
        // Remount on floor change: the canvas owns per-room drag overrides and
        // debounce timers, which must not carry across floors.
        <FloorPlanCanvas
          key={layout.floor_id}
          floorId={layout.floor_id}
          rooms={layout.rooms}
          connections={layout.connections}
          canManage={canManage}
        />
      )}
    </div>
  );
}

// ── Canvas ───────────────────────────────────────────────────────────────────

function FloorPlanCanvas({
  floorId,
  rooms,
  connections,
  canManage,
}: {
  floorId: string;
  rooms: FloorLayoutRoom[];
  connections: RoomConnectionResponse[];
  canManage: boolean;
}) {
  const qc = useQueryClient();

  /** Locally-applied placements, layered over the server's. They are only ever
   * written by a drag/resize the debounced PATCH is about to persist, so the
   * canvas never snaps back while a save is in flight. */
  const [overrides, setOverrides] = useState<Record<string, Box>>({});
  const [connectMode, setConnectMode] = useState(false);
  const [connectFrom, setConnectFrom] = useState<string | null>(null);
  const [connectionType, setConnectionType] = useState<ConnectionType>("door");
  const [deleteTarget, setDeleteTarget] = useState<RoomConnectionResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
  );

  const boxes = useMemo(() => {
    const map = new Map<string, Box | null>();
    for (const room of rooms) map.set(room.id, overrides[room.id] ?? serverBox(room));
    return map;
  }, [rooms, overrides]);

  const placed = rooms.filter((r) => boxes.get(r.id));
  const unplaced = rooms.filter((r) => !boxes.get(r.id));

  const { mutate: saveLayout } = useMutation({
    mutationFn: ({ roomId, data }: { roomId: string; data: RoomLayoutUpdate }) =>
      updateRoomLayout(roomId, data),
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : "Failed to save the layout."),
  });

  // One pending patch + one timer per room: dragging A then B while A's save is
  // still pending must not cancel A's save.
  const pending = useRef(new Map<string, RoomLayoutUpdate>());
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());

  const scheduleSave = useCallback(
    (roomId: string, patch: RoomLayoutUpdate) => {
      setError(null);
      pending.current.set(roomId, { ...pending.current.get(roomId), ...patch });
      const existing = timers.current.get(roomId);
      if (existing) clearTimeout(existing);
      timers.current.set(
        roomId,
        setTimeout(() => {
          const data = pending.current.get(roomId);
          pending.current.delete(roomId);
          timers.current.delete(roomId);
          if (data) saveLayout({ roomId, data });
        }, SAVE_DEBOUNCE_MS),
      );
    },
    [saveLayout],
  );

  // Switching floors unmounts this canvas; flush whatever the debounce was
  // still holding so a drag made a moment earlier isn't dropped. The bare API
  // call rather than `saveLayout` because the mutation's component is going
  // away — a failure here surfaces on the next load of the floor.
  useEffect(() => {
    const pendingPatches = pending.current;
    const pendingTimers = timers.current;
    return () => {
      for (const timer of pendingTimers.values()) clearTimeout(timer);
      pendingTimers.clear();
      for (const [roomId, data] of pendingPatches) {
        updateRoomLayout(roomId, data).catch(() => undefined);
      }
      pendingPatches.clear();
    };
  }, []);

  const { mutate: connect, isPending: connecting } = useMutation({
    mutationFn: (data: { room_a_id: string; room_b_id: string }) =>
      createRoomConnection({ ...data, connection_type: connectionType }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.floorLayout(floorId) });
      setConnectFrom(null);
    },
    onError: (err) => {
      setError(err instanceof ApiError ? err.message : "Failed to create the connection.");
      setConnectFrom(null);
    },
  });

  const { mutate: disconnect, isPending: disconnecting } = useMutation({
    mutationFn: (id: string) => deleteRoomConnection(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.floorLayout(floorId) });
      setDeleteTarget(null);
    },
    onError: (err) =>
      setError(err instanceof ApiError ? err.message : "Failed to delete the connection."),
  });

  function handleDragEnd(event: DragEndEvent) {
    const roomId = String(event.active.id);
    const box = boxes.get(roomId);
    if (!box) return;
    const left = Math.round(clamp(box.left + event.delta.x, 0, CANVAS_W - box.width));
    const top = Math.round(clamp(box.top + event.delta.y, 0, CANVAS_H - box.height));
    if (left === box.left && top === box.top) return;
    setOverrides((o) => ({ ...o, [roomId]: { ...box, left, top } }));
    scheduleSave(roomId, { layout_left: left, layout_top: top });
  }

  function handleResize(roomId: string, width: number, height: number) {
    const box = boxes.get(roomId);
    if (!box) return;
    const w = Math.round(clamp(width, MIN_W, CANVAS_W - box.left));
    const h = Math.round(clamp(height, MIN_H, CANVAS_H - box.top));
    if (w === box.width && h === box.height) return;
    setOverrides((o) => ({ ...o, [roomId]: { ...box, width: w, height: h } }));
    scheduleSave(roomId, { layout_width: w, layout_height: h });
  }

  /** Drop an unplaced room onto the canvas in a staggered column so several
   * newly-placed rooms don't land on top of each other. */
  function handlePlace(roomId: string) {
    const index = placed.length;
    const left = Math.round(clamp(24 + (index % 6) * (DEFAULT_W + 16), 0, CANVAS_W - DEFAULT_W));
    const top = Math.round(
      clamp(24 + Math.floor(index / 6) * (DEFAULT_H + 16), 0, CANVAS_H - DEFAULT_H),
    );
    setOverrides((o) => ({ ...o, [roomId]: { left, top, width: DEFAULT_W, height: DEFAULT_H } }));
    scheduleSave(roomId, {
      layout_left: left,
      layout_top: top,
      layout_width: DEFAULT_W,
      layout_height: DEFAULT_H,
    });
  }

  function handleRoomClick(roomId: string) {
    if (!connectMode || connecting) return;
    if (connectFrom === null) {
      setConnectFrom(roomId);
      return;
    }
    if (connectFrom === roomId) {
      setConnectFrom(null);
      return;
    }
    connect({ room_a_id: connectFrom, room_b_id: roomId });
  }

  function toggleConnectMode() {
    setConnectMode((m) => !m);
    setConnectFrom(null);
    setError(null);
  }

  const roomName = (id: string) => rooms.find((r) => r.id === id)?.name ?? "a room";

  /** Only edges whose two rooms are both placed on this floor can be drawn. */
  const drawable = connections
    .map((c) => ({ connection: c, a: boxes.get(c.room_a_id), b: boxes.get(c.room_b_id) }))
    .filter(
      (e): e is { connection: RoomConnectionResponse; a: Box; b: Box } => !!e.a && !!e.b,
    )
    .map(({ connection, a, b }) => ({
      connection,
      x1: a.left + a.width / 2,
      y1: a.top + a.height / 2,
      x2: b.left + b.width / 2,
      y2: b.top + b.height / 2,
    }));

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex shrink-0 flex-col gap-3 border-b border-border bg-card/30 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center">
        {canManage ? (
          <>
            <button
              onClick={toggleConnectMode}
              className={cn(
                "flex shrink-0 items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors",
                connectMode
                  ? "border-primary bg-primary/10 text-primary"
                  : "border-border text-foreground hover:bg-muted/50",
              )}
            >
              <Link2 className="size-3.5" />
              {connectMode ? "Connecting…" : "Connect rooms"}
            </button>
            {connectMode && (
              <>
                <select
                  value={connectionType}
                  onChange={(e) => setConnectionType(e.target.value as ConnectionType)}
                  className={`${selectClass} shrink-0`}
                >
                  {CONNECTION_TYPES.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
                <p className="text-xs text-muted-foreground">
                  {connectFrom
                    ? `Pick the room to connect to ${roomName(connectFrom)}.`
                    : "Click the first room, then the second."}
                </p>
              </>
            )}
            {!connectMode && (
              <p className="text-xs text-muted-foreground">
                Drag a room to move it, or drag its bottom-right corner to resize. Changes save
                automatically.
              </p>
            )}
          </>
        ) : (
          <p className="text-xs text-muted-foreground">
            You have read-only access to Facility — the floor plan can be viewed but not edited.
          </p>
        )}
        {connecting && <Loader2 className="size-3.5 animate-spin text-muted-foreground" />}
      </div>

      {error && (
        <div className="mx-4 mt-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" /> {error}
        </div>
      )}

      <div className="flex min-h-0 flex-1">
        <div className="min-h-0 flex-1 overflow-auto p-4">
          <DndContext sensors={sensors} onDragEnd={handleDragEnd}>
            <div
              className="relative rounded-xl border border-border bg-card"
              style={{
                width: CANVAS_W,
                height: CANVAS_H,
                // A 50px grid, drawn from the border token so it follows the
                // theme instead of a hardcoded colour.
                backgroundImage:
                  "linear-gradient(to right, var(--border) 1px, transparent 1px), linear-gradient(to bottom, var(--border) 1px, transparent 1px)",
                backgroundSize: "50px 50px",
              }}
            >
              <svg
                className="pointer-events-none absolute inset-0 text-muted-foreground"
                width={CANVAS_W}
                height={CANVAS_H}
              >
                {drawable.map((edge) => (
                  <line
                    key={edge.connection.id}
                    x1={edge.x1}
                    y1={edge.y1}
                    x2={edge.x2}
                    y2={edge.y2}
                    stroke="currentColor"
                    strokeWidth={2}
                    strokeDasharray={CONNECTION_DASH[edge.connection.connection_type]}
                  />
                ))}
              </svg>

              {canManage &&
                drawable.map((edge) => (
                  <button
                    key={`delete-${edge.connection.id}`}
                    onClick={() => setDeleteTarget(edge.connection)}
                    title={`Remove ${edge.connection.connection_type} between ${roomName(edge.connection.room_a_id)} and ${roomName(edge.connection.room_b_id)}`}
                    style={{
                      left: (edge.x1 + edge.x2) / 2,
                      top: (edge.y1 + edge.y2) / 2,
                    }}
                    className="absolute z-10 flex size-5 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-border bg-card text-muted-foreground transition-colors hover:border-destructive/40 hover:text-destructive"
                  >
                    <Trash2 className="size-3" />
                  </button>
                ))}

              {placed.map((room) => (
                <RoomBox
                  key={room.id}
                  room={room}
                  box={boxes.get(room.id) as Box}
                  canManage={canManage}
                  connectMode={connectMode}
                  selected={connectFrom === room.id}
                  onSelect={handleRoomClick}
                  onResize={handleResize}
                />
              ))}
            </div>
          </DndContext>
        </div>

        <aside className="w-56 shrink-0 overflow-auto border-l border-border bg-card/30 p-3">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Unplaced rooms
          </h2>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {unplaced.length === 0
              ? "Every room on this floor is on the plan."
              : canManage
                ? "Place a room to start positioning it."
                : "These rooms have no position on the plan yet."}
          </p>
          <div className="mt-3 flex flex-col gap-1.5">
            {unplaced.map((room) => (
              <div
                key={room.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-border bg-card px-2.5 py-1.5"
              >
                <span className="truncate text-xs text-foreground">{room.name}</span>
                {canManage && (
                  <button
                    onClick={() => handlePlace(room.id)}
                    title={`Place ${room.name} on the plan`}
                    className="flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted/50 hover:text-foreground"
                  >
                    <Plus className="size-3.5" />
                  </button>
                )}
              </div>
            ))}
          </div>
        </aside>
      </div>

      <Modal
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        title="Remove Connection"
      >
        <p className="text-sm text-muted-foreground">
          Remove the {deleteTarget?.connection_type} between{" "}
          <strong>{deleteTarget ? roomName(deleteTarget.room_a_id) : ""}</strong> and{" "}
          <strong>{deleteTarget ? roomName(deleteTarget.room_b_id) : ""}</strong>?
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:bg-muted/50"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && disconnect(deleteTarget.id)}
            disabled={disconnecting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive transition-colors hover:bg-destructive/5 disabled:opacity-60"
          >
            {disconnecting && <Loader2 className="size-3.5 animate-spin" />}
            Remove
          </button>
        </div>
      </Modal>
    </div>
  );
}

// ── Room box ─────────────────────────────────────────────────────────────────

function RoomBox({
  room,
  box,
  canManage,
  connectMode,
  selected,
  onSelect,
  onResize,
}: {
  room: FloorLayoutRoom;
  box: Box;
  canManage: boolean;
  connectMode: boolean;
  selected: boolean;
  onSelect: (roomId: string) => void;
  onResize: (roomId: string, width: number, height: number) => void;
}) {
  // Dragging is off in connect mode so a click lands as a selection, and off
  // entirely without `manage_config` — the read-only view is the same canvas
  // with every affordance inert, not a different component.
  const draggable = canManage && !connectMode;
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: room.id,
    disabled: !draggable,
  });

  /** Resize is hand-rolled on pointer events: dnd-kit drags but does not
   * resize, and nothing already in package.json does either — a corner handle
   * tracking a pointer delta is smaller than a new dependency. */
  const resizeStart = useRef<{ x: number; y: number; w: number; h: number } | null>(null);

  function handleResizePointerDown(e: React.PointerEvent<HTMLDivElement>) {
    // Stops the parent's dnd-kit listeners from also starting a drag.
    e.stopPropagation();
    e.preventDefault();
    resizeStart.current = { x: e.clientX, y: e.clientY, w: box.width, h: box.height };
    e.currentTarget.setPointerCapture(e.pointerId);
  }

  function handleResizePointerMove(e: React.PointerEvent<HTMLDivElement>) {
    const start = resizeStart.current;
    if (!start) return;
    onResize(room.id, start.w + (e.clientX - start.x), start.h + (e.clientY - start.y));
  }

  function handleResizePointerUp(e: React.PointerEvent<HTMLDivElement>) {
    if (!resizeStart.current) return;
    resizeStart.current = null;
    e.currentTarget.releasePointerCapture(e.pointerId);
  }

  return (
    <div
      ref={setNodeRef}
      {...(draggable ? listeners : {})}
      {...(draggable ? attributes : {})}
      style={{
        left: box.left,
        top: box.top,
        width: box.width,
        height: box.height,
        transform: transform
          ? `translate3d(${transform.x}px, ${transform.y}px, 0)`
          : undefined,
      }}
      className={cn(
        "absolute flex flex-col justify-between rounded-lg border-2 p-2 shadow-sm transition-shadow",
        STATUS_CLASSES[room.status],
        draggable && "cursor-grab active:cursor-grabbing",
        isDragging && "z-20 opacity-80 shadow-lg",
        selected && "ring-2 ring-primary ring-offset-1 ring-offset-card",
      )}
    >
      <span className="truncate text-xs font-medium text-foreground">{room.name}</span>
      <span className="text-[10px] text-muted-foreground">
        Capacity {room.capacity} · {room.status}
      </span>

      {canManage && connectMode && (
        <button
          onClick={() => onSelect(room.id)}
          title={selected ? `Cancel connecting from ${room.name}` : `Connect from ${room.name}`}
          className="absolute inset-0 rounded-md"
        >
          <span className="sr-only">
            {selected ? "Cancel connecting from" : "Connect"} {room.name}
          </span>
        </button>
      )}

      {canManage && !connectMode && (
        <div
          onPointerDown={handleResizePointerDown}
          onPointerMove={handleResizePointerMove}
          onPointerUp={handleResizePointerUp}
          onPointerCancel={handleResizePointerUp}
          title={`Resize ${room.name}`}
          className="absolute -bottom-0.5 -right-0.5 size-3.5 cursor-nwse-resize rounded-br-lg border-b-2 border-r-2 border-muted-foreground/50 hover:border-primary"
        />
      )}
    </div>
  );
}
