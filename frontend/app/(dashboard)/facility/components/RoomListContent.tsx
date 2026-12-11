"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, AlertCircle, Loader2, Pencil, Trash2 } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { Modal } from "@/components/shared/Modal";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { ApiError } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { sortRows } from "@/lib/list-sort";
import { toast } from "@/lib/toast";
import { queryKeys } from "@/lib/query-keys";
import {
  getRooms,
  createRoom,
  updateRoom,
  deleteRoom,
  getFloors,
  getRoomTypes,
  getAmenities,
  FACILITY_LIMITS,
  FACILITY_TEXT_LIMITS,
  ROOM_STATUS_LABELS,
  numberFieldError,
  type RoomResponse,
  type RoomStatus,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

import {
  ClientPager,
  LIST_DEFAULTS,
  SearchBox,
  SortTh,
  TH_CLASS,
  pageSlice,
  useListFilters,
} from "./ListControls";
import { RoomSpeciesCapacitiesSection } from "./RoomSpeciesCapacitiesSection";

const PAGE_SIZE = 50;

const STATUS_CLASSES: Record<RoomStatus, string> = {
  available: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  occupied: "bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300",
  maintenance: "bg-muted text-muted-foreground",
};

interface RoomFormState {
  name: string;
  floor_id: string;
  room_type_id: string;
  capacity: string;
  status: RoomStatus;
  amenity_ids: string[];
}

const EMPTY_FORM: RoomFormState = {
  name: "",
  floor_id: "",
  room_type_id: "",
  capacity: "",
  status: "available",
  amenity_ids: [],
};

export function RoomListContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<RoomResponse | "new" | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<RoomResponse | null>(null);
  const [form, setForm] = useState<RoomFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const { filters, setFilters, search, setSearch, sortState, onSort } = useListFilters(LIST_DEFAULTS);

  const { data: rooms = [], isLoading: loading, error } = useQuery({
    queryKey: queryKeys.facility.rooms.list({ q: filters.q }),
    queryFn: () => getRooms({ q: filters.q || undefined }),
  });
  const { data: floors = [] } = useQuery({
    queryKey: queryKeys.facility.floors(),
    queryFn: () => getFloors(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: roomTypes = [] } = useQuery({
    queryKey: queryKeys.facility.roomTypes(),
    queryFn: () => getRoomTypes(),
    staleTime: 5 * 60 * 1000,
  });
  const { data: amenities = [] } = useQuery({
    queryKey: queryKeys.facility.amenities(),
    queryFn: () => getAmenities(),
    staleTime: 5 * 60 * 1000,
  });

  const floorName = (id: string) => floors.find((f) => f.id === id)?.name ?? "—";
  const roomTypeName = (id: string | null) => roomTypes.find((t) => t.id === id)?.name ?? "—";

  const sortedRooms = sortRows(rooms, sortState, {
    name: (r) => r.name,
    floor: (r) => floors.find((f) => f.id === r.floor_id)?.name,
    room_type: (r) => roomTypes.find((t) => t.id === r.room_type_id)?.name,
    capacity: (r) => r.capacity,
    status: (r) => ROOM_STATUS_LABELS[r.status],
  });
  const { rows: pageRooms, page } = pageSlice(sortedRooms, filters.page, PAGE_SIZE);

  function setField<K extends keyof RoomFormState>(key: K, value: RoomFormState[K], apiField: string = key) {
    setForm((f) => ({ ...f, [key]: value }));
    setFieldErrors((prev) => clearField(prev, apiField));
  }

  function openCreate() {
    setForm(EMPTY_FORM);
    setFormError(null);
    setFieldErrors({});
    setEditing("new");
  }

  function openEdit(room: RoomResponse) {
    setForm({
      name: room.name,
      floor_id: room.floor_id,
      room_type_id: room.room_type_id ?? "",
      capacity: String(room.capacity),
      status: room.status,
      amenity_ids: room.amenity_ids,
    });
    setFormError(null);
    setFieldErrors({});
    setEditing(room);
  }

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name.trim(),
        floor_id: form.floor_id,
        room_type_id: form.room_type_id || null,
        capacity: Number(form.capacity),
        amenity_ids: form.amenity_ids,
        ...(editing !== "new" ? { status: form.status } : {}),
      };
      return editing !== "new" && editing ? updateRoom(editing.id, payload) : createRoom(payload);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.rooms.all() });
      setEditing(null);
      setFieldErrors({});
      toast("Saved");
    },
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
  });

  const { mutate: doDelete, isPending: deleting } = useMutation({
    mutationFn: (id: string) => deleteRoom(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.rooms.all() });
      setDeleteTarget(null);
      setDeleteError(null);
      toast("Deleted");
    },
    onError: (err) => {
      setDeleteError(err instanceof ApiError ? err.message : "Failed to delete.");
    },
  });

  const capacityError = numberFieldError(form.capacity, { min: 1, max: FACILITY_LIMITS.count });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every missing/invalid field at once, under its own input (CB-18).
    const errors: FieldErrors = {};
    if (!form.name.trim()) errors.name = "Name is required.";
    if (!form.floor_id) errors.floor_id = "Floor is required.";
    if (!form.capacity.trim()) errors.capacity = "Capacity is required.";
    else if (Number(form.capacity) <= 0) errors.capacity = "Capacity must be greater than zero.";
    else if (capacityError) errors.capacity = capacityError;
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save();
  }

  function toggleAmenity(id: string) {
    setForm((f) => ({
      ...f,
      amenity_ids: f.amenity_ids.includes(id)
        ? f.amenity_ids.filter((a) => a !== id)
        : [...f.amenity_ids, id],
    }));
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility / Configuration</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">Rooms</h1>
        </div>
        <PermissionGate appId="facility" action="manage_config">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Room
          </button>
        </PermissionGate>
      </div>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:flex-wrap px-4 py-3 border-b border-border bg-card/30">
        <SearchBox value={search} onChange={setSearch} placeholder="Search rooms…" label="Search rooms" />
      </div>

      <div className="flex-1 overflow-auto p-4">
        {error && (
          <div className="mb-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {error.message}
          </div>
        )}

        <div className="rounded-xl border border-border bg-card overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30">
                  <SortTh field="name" state={sortState} onSort={onSort}>Name</SortTh>
                  <SortTh field="floor" state={sortState} onSort={onSort}>Floor</SortTh>
                  <SortTh field="room_type" state={sortState} onSort={onSort}>Room Type</SortTh>
                  <SortTh field="capacity" state={sortState} onSort={onSort} align="right">Capacity</SortTh>
                  <SortTh field="status" state={sortState} onSort={onSort}>Status</SortTh>
                  <th className={cn(TH_CLASS, "text-right")}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {loading
                  ? Array.from({ length: 4 }).map((_, i) => (
                      <tr key={i} className="border-b border-border animate-pulse">
                        <td className="px-4 py-3" colSpan={6}>
                          <div className="h-3 bg-muted rounded w-full" />
                        </td>
                      </tr>
                    ))
                  : pageRooms.map((room) => (
                      <tr key={room.id} className="border-b border-border last:border-0 hover:bg-muted/20 transition-colors">
                        <td className="px-4 py-3 text-foreground max-w-xs truncate" title={room.name}>{room.name}</td>
                        <td className="px-4 py-3 text-muted-foreground">{floorName(room.floor_id)}</td>
                        <td className="px-4 py-3 text-muted-foreground">{roomTypeName(room.room_type_id)}</td>
                        <td className="px-4 py-3 text-right font-mono tabular-nums">{room.capacity}</td>
                        <td className="px-4 py-3">
                          <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-medium", STATUS_CLASSES[room.status])}>
                            {ROOM_STATUS_LABELS[room.status]}
                          </span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center justify-end gap-1">
                            <PermissionGate appId="facility" action="manage_config">
                              <button
                                onClick={() => openEdit(room)}
                                aria-label={`Edit ${room.name}`}
                                title="Edit"
                                className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
                              >
                                <Pencil className="size-3.5" />
                              </button>
                            </PermissionGate>
                            <PermissionGate appId="facility" action="delete_config">
                              <button
                                onClick={() => {
                                  setDeleteError(null);
                                  setDeleteTarget(room);
                                }}
                                aria-label={`Delete ${room.name}`}
                                title="Delete"
                                className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            </PermissionGate>
                          </div>
                        </td>
                      </tr>
                    ))}
              </tbody>
            </table>
          </div>
          {!loading && rooms.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 gap-2 text-center">
              <p className="text-sm font-semibold text-foreground">No rooms found</p>
              <p className="text-xs text-muted-foreground">
                {filters.q ? `Nothing matches “${filters.q}”.` : "Create the first room to get started."}
              </p>
            </div>
          )}
          {!loading && (
            <ClientPager
              page={page}
              pageSize={PAGE_SIZE}
              total={sortedRooms.length}
              onPage={(next) => setFilters({ page: next })}
            />
          )}
        </div>
      </div>

      <Modal open={editing !== null} onClose={() => setEditing(null)} title={editing === "new" ? "New Room" : "Edit Room"}>
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          {formError && (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {formError}
            </div>
          )}

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Name<span className="text-destructive ml-0.5">*</span>
            </label>
            <input
              type="text"
              value={form.name}
              maxLength={FACILITY_TEXT_LIMITS.name}
              onChange={(e) => setField("name", e.target.value)}
              aria-invalid={!!fieldErrors.name}
              className={cn(
                "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary",
                fieldErrors.name && "border-destructive",
              )}
            />
            {fieldErrors.name && <p className="text-xs text-destructive">{fieldErrors.name}</p>}
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Floor<span className="text-destructive ml-0.5">*</span>
              </label>
              <SearchableSelect
                value={form.floor_id}
                onChange={(v) => setField("floor_id", v)}
                options={floors.map((f) => ({ value: f.id, label: f.name }))}
                placeholder="Select a floor"
              />
              {fieldErrors.floor_id && <p className="text-xs text-destructive">{fieldErrors.floor_id}</p>}
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Room Type</label>
              <SearchableSelect
                value={form.room_type_id}
                onChange={(v) => setField("room_type_id", v)}
                options={[
                  { value: "", label: "—" },
                  ...roomTypes.map((t) => ({ value: t.id, label: t.name })),
                ]}
                placeholder="None"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Capacity<span className="text-destructive ml-0.5">*</span>
              </label>
              <input
                type="number"
                min={1}
                max={FACILITY_LIMITS.count}
                value={form.capacity}
                onChange={(e) => setField("capacity", e.target.value)}
                aria-invalid={!!(capacityError ?? fieldErrors.capacity)}
                className={cn(
                  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary",
                  (capacityError ?? fieldErrors.capacity) && "border-destructive",
                )}
              />
              {(capacityError ?? fieldErrors.capacity) && (
                <p className="text-xs text-destructive">{capacityError ?? fieldErrors.capacity}</p>
              )}
            </div>
            {editing !== "new" && (
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Status</label>
                <select
                  value={form.status}
                  onChange={(e) => setForm((f) => ({ ...f, status: e.target.value as RoomStatus }))}
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  <option value="available">Available</option>
                  <option value="occupied">Occupied</option>
                  <option value="maintenance">Maintenance</option>
                </select>
              </div>
            )}
          </div>

          <div className="flex flex-col gap-1.5">
            <label className="text-xs font-medium text-muted-foreground">Amenities</label>
            <div className="flex flex-wrap gap-2">
              {amenities.length === 0 && (
                <p className="text-xs text-muted-foreground">No amenities configured yet.</p>
              )}
              {amenities.map((a) => {
                const checked = form.amenity_ids.includes(a.id);
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => toggleAmenity(a.id)}
                    className={cn(
                      "rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
                      checked
                        ? "border-primary bg-primary/10 text-primary"
                        : "border-border text-muted-foreground hover:bg-muted/50",
                    )}
                  >
                    {a.name}
                  </button>
                );
              })}
            </div>
          </div>

          {editing !== "new" && editing !== null && (
            <RoomSpeciesCapacitiesSection roomId={editing.id} />
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditing(null)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </form>
      </Modal>

      <Modal open={!!deleteTarget} onClose={() => setDeleteTarget(null)} title="Delete Room">
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete <strong>{deleteTarget?.name}</strong>? This action cannot be
          undone. If it has reservation history, deactivate it instead.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {deleteError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && doDelete(deleteTarget.id)}
            disabled={deleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}
