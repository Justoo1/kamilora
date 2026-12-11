"use client";

import { useState, useEffect, useCallback } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Loader2,
  Plus,
  Warehouse as WarehouseIcon,
  Trash2,
  Check,
  MapPin,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { Toggle } from "@/components/shared/Toggle";
import { cn } from "@/lib/utils";
import {
  Breadcrumbs,
  ListTable,
  PrimaryButton,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import {
  createWarehouse,
  deleteWarehouse,
  fetchPickingTypes,
  fetchWarehouses,
  getInventorySettings,
  updateInventorySettings,
  updateWarehouse,
  type StockPickingType,
  type StockWarehouse,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

export default function WarehousesPage() {
  const perms = useAppPermissions("inventory");
  const canEdit = perms.has("configure");
  const canDelete = perms.canDelete;

  const [warehouses, setWarehouses] = useState<StockWarehouse[]>([]);
  const [types, setTypes] = useState<StockPickingType[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [creating, setCreating] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [draftCode, setDraftCode] = useState("");
  const [confirmDelete, setConfirmDelete] = useState<StockWarehouse | null>(null);
  // NAP-153: creating a warehouse also switches storage locations on, server
  // side. This flag is only here to decide whether the user is warned first —
  // it is not what causes the change, so a stale read cannot leave a warehouse
  // without its locations.
  const [storageLocations, setStorageLocations] = useState<boolean | null>(null);
  const [confirmAutoEnable, setConfirmAutoEnable] = useState(false);
  const [savingFlag, setSavingFlag] = useState(false);

  /** Storage Locations, moved here from Inventory Settings.
   *
   *  It decides whether a warehouse has shelves at all, so it belongs beside
   *  the warehouses rather than in a settings list two clicks away — and it is
   *  the switch that makes the Locations screen appear, which is exactly what
   *  someone on this page is looking for.
   */
  async function handleStorageLocations(next: boolean) {
    const previous = storageLocations;
    // Optimistic: the switch should feel instant, and we roll back on failure.
    setStorageLocations(next);
    setSavingFlag(true);
    setError(null);
    try {
      const updated = await updateInventorySettings({ storage_locations: next });
      setStorageLocations(updated.storage_locations);
      // The sidebar reads this same flag to show or hide Locations, from a
      // react-query cache with a 60s staleTime. Without this the entry would
      // not follow the switch until that expired (NAP-155).
      queryClient.invalidateQueries({ queryKey: queryKeys.inventory.settings() });
    } catch (err) {
      setStorageLocations(previous);
      setError(err instanceof Error ? err.message : "Failed to save the setting.");
    } finally {
      setSavingFlag(false);
    }
  }

  const queryClient = useQueryClient();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [w, t, s] = await Promise.all([
        fetchWarehouses(),
        fetchPickingTypes(),
        getInventorySettings(),
      ]);
      setWarehouses(w);
      setTypes(t);
      setStorageLocations(s.storage_locations);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load warehouses.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  /** Submit from the create form. Warns before creating, if creating would turn
   *  storage locations on; otherwise nothing is changing and there is nothing
   *  to warn about. */
  function handleSubmitCreate() {
    if (storageLocations === false) {
      // Swap the form for the warning rather than stacking one modal on the
      // other. The draft name and code are left in state, so cancelling comes
      // back to a filled-in form instead of throwing away what was typed.
      setCreating(false);
      setConfirmAutoEnable(true);
      return;
    }
    void handleCreate();
  }

  function cancelAutoEnable() {
    setConfirmAutoEnable(false);
    setCreating(true);
  }

  async function handleCreate() {
    setSaving(true);
    setError(null);
    try {
      await createWarehouse({ name: draftName.trim(), code: draftCode.trim() });
      setConfirmAutoEnable(false);
      setCreating(false);
      setDraftName("");
      setDraftCode("");
      // The server may have flipped storage_locations as part of that call, and
      // the sidebar caches the flag to decide whether the Locations tab shows.
      // Invalidate so the tab appears with the warehouse rather than a minute
      // later (NAP-153 + NAP-155 have to agree on this).
      queryClient.invalidateQueries({ queryKey: queryKeys.inventory.settings() });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create the warehouse.");
      // Drop back to the form rather than stranding the user on a warning about
      // a consequence that did not happen.
      if (confirmAutoEnable) cancelAutoEnable();
    } finally {
      setSaving(false);
    }
  }

  async function handleRename(warehouse: StockWarehouse, name: string) {
    if (name.trim() === warehouse.name) return;
    setError(null);
    try {
      setWarehouses(await patched(warehouse.id, { name: name.trim() }));
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to save.";
      // Reload before showing why — load() clears the error on the way in, and
      // the name input is uncontrolled so it needs resyncing either way.
      await load();
      setError(message);
    }
  }

  async function patched(id: string, data: Parameters<typeof updateWarehouse>[1]) {
    const updated = await updateWarehouse(id, data);
    return warehouses.map((w) => (w.id === updated.id ? updated : w));
  }

  async function handleMakeDefault(warehouse: StockWarehouse) {
    setError(null);
    try {
      await updateWarehouse(warehouse.id, { is_default: true });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save.");
    }
  }

  async function handleDelete() {
    if (!confirmDelete) return;
    setSaving(true);
    setError(null);
    try {
      await deleteWarehouse(confirmDelete.id);
      setConfirmDelete(null);
      await load();
    } catch (err) {
      // The refusal messages name what is in the way, so show them as-is.
      setError(err instanceof Error ? err.message : "Failed to delete.");
      setConfirmDelete(null);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Warehouses" />
        {canEdit && (
          <PrimaryButton onClick={() => setCreating(true)}>
            <Plus className="size-3.5" />
            New Warehouse
          </PrimaryButton>
        )}
      </div>

      <div className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-5 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0 mt-0.5" />
            {error}
          </div>
        )}

        <p className="max-w-2xl px-6 pt-5 text-xs text-muted-foreground">
          A warehouse&apos;s code prefixes every transfer reference —{" "}
          <code className="rounded bg-muted px-1">WH/IN/00001</code>.
        </p>

        <div className="mx-6 mt-4 flex items-start justify-between gap-6 rounded-xl border border-border px-4 py-3.5">
          <div className="space-y-1">
            <label
              htmlFor="storage-locations"
              className="block text-sm font-medium text-foreground"
            >
              Shelves
            </label>
            <p className="max-w-lg text-xs text-muted-foreground">
              Track which shelf stock sits on inside a warehouse. Turn this off
              to treat each warehouse as one bucket.
            </p>
          </div>
          <Toggle
            id="storage-locations"
            checked={storageLocations ?? false}
            onChange={(next) => void handleStorageLocations(next)}
            disabled={!canEdit || savingFlag || storageLocations === null}
          />
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : warehouses.length === 0 ? (
          <div className="mx-6 my-5 flex flex-col items-center justify-center gap-2 rounded-xl border border-border py-16 text-center">
            <WarehouseIcon className="size-10 text-primary/20" />
            <p className="text-sm font-medium text-foreground">No warehouses yet.</p>
            <p className="text-xs text-muted-foreground">
              Stock can&apos;t be received until one exists.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto border-t border-border">
            <ListTable
              head={
                <>
                  <Th>Name</Th>
                  <Th>Code</Th>
                  <Th>Operation Types</Th>
                  <Th align="right" />
                </>
              }
            >
              {warehouses.map((warehouse) => {
                const own = types.filter((t) => t.warehouse_id === warehouse.id);
                return (
                  <Tr key={warehouse.id}>
                    <Td>
                      <div className="flex items-center gap-2">
                        {canEdit ? (
                          // Rename stays in the row and saves on blur, as it
                          // always has — a table row is a different shape for
                          // the same edit, not a different way of editing.
                          <Input
                            defaultValue={warehouse.name}
                            aria-label={`Name for ${warehouse.code}`}
                            onBlur={(e) =>
                              void handleRename(warehouse, e.target.value)
                            }
                            className="h-8 max-w-xs rounded-md border-transparent bg-muted/70 text-sm focus:bg-card"
                          />
                        ) : (
                          <span className="font-medium text-foreground">
                            {warehouse.name}
                          </span>
                        )}
                      </div>
                    </Td>
                    <Td>
                      <span className="rounded-md bg-muted px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground">
                        {warehouse.code}
                      </span>
                    </Td>
                    <Td className="text-[13px] text-muted-foreground">
                      {own.length === 0 ? (
                        <span className="text-amber-700 dark:text-amber-400">
                          None — stock can&apos;t move through this warehouse.
                        </span>
                      ) : (
                        own.map((t) => `${t.name} (${t.sequence_code})`).join(" · ")
                      )}
                    </Td>
                    <Td align="right">
                      <div className="flex items-center justify-end gap-1">
                        {/* The tag sits where the other rows offer "Make
                            default", at the same size, so the column reads as
                            one choice: this one is the default, any other can
                            be made it. */}
                        {warehouse.is_default ? (
                          <span className="min-w-[84px] rounded-md bg-emerald-500/10 px-2 py-1 text-center text-[11px] font-medium text-emerald-700 dark:text-emerald-400">
                            Default
                          </span>
                        ) : (
                          canEdit && (
                            <button
                              onClick={() => void handleMakeDefault(warehouse)}
                              className="min-w-[84px] rounded-md bg-muted px-2 py-1 text-center text-[11px] text-muted-foreground hover:text-foreground"
                            >
                              Make default
                            </button>
                          )
                        )}
                        {canDelete && (
                          <button
                            onClick={() => setConfirmDelete(warehouse)}
                            aria-label={`Delete ${warehouse.name}`}
                            className={cn(
                              "rounded-md p-1.5 text-muted-foreground",
                              "hover:bg-muted hover:text-destructive",
                            )}
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        )}
                      </div>
                    </Td>
                  </Tr>
                );
              })}
            </ListTable>
          </div>
        )}

        {!canEdit && (
          <p className="mt-3 text-xs text-muted-foreground">
            You need inventory configuration rights to change these.
          </p>
        )}
      </div>

      <Modal
        open={creating}
        onClose={() => setCreating(false)}
        title="New Warehouse"
      >
        <div className="space-y-4">
          <div className="grid gap-1.5">
            <label
              htmlFor="wh-name"
              className="text-xs font-medium text-muted-foreground"
            >
              Name
            </label>
            <Input
              id="wh-name"
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              placeholder="Lab Store"
              className="h-9"
            />
          </div>
          <div className="grid gap-1.5">
            <label
              htmlFor="wh-code"
              className="text-xs font-medium text-muted-foreground"
            >
              Code
            </label>
            <Input
              id="wh-code"
              value={draftCode}
              onChange={(e) => setDraftCode(e.target.value.toUpperCase())}
              placeholder="LAB"
              maxLength={8}
              className="h-9 font-mono"
            />
            <p className="text-[11px] text-muted-foreground">
              Used for the shelf tree and every transfer reference. Must be
              unique.
            </p>
          </div>
          <div className="flex justify-end gap-2 pt-1">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setCreating(false)}
              disabled={saving}
            >
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={handleSubmitCreate}
              disabled={saving || !draftName.trim() || !draftCode.trim()}
            >
              {saving && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Create
            </Button>
          </div>
        </div>
      </Modal>

      {/* NAP-153. A warning about something the server is about to do, not a
          second request the client fires afterwards — so cancelling here simply
          creates nothing, and confirming cannot leave the warehouse created but
          the setting unchanged. */}
      <Modal
        open={confirmAutoEnable}
        onClose={cancelAutoEnable}
        title="This will also turn on shelves"
      >
        <div className="space-y-4">
          <div className="flex items-start gap-2.5 rounded-lg border border-border bg-muted/40 px-3.5 py-3">
            <MapPin className="size-4 shrink-0 mt-0.5 text-muted-foreground" />
            <p className="text-xs text-muted-foreground">
              Stock has to sit somewhere, so{" "}
              <span className="font-medium text-foreground">
                {draftCode.trim() || "this warehouse"}
              </span>{" "}
              comes with its own Stock and Input shelves. Shelves are currently
              off, so creating it switches them on and{" "}
              <span className="font-medium text-foreground">Shelves</span>{" "}
              appears under Configuration.
            </p>
          </div>
          <p className="text-xs text-muted-foreground">
            You can turn shelves back off on this page — the shelves stay, they
            are just hidden.
          </p>
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={cancelAutoEnable}
              disabled={saving}
            >
              Cancel
            </Button>
            <Button size="sm" onClick={() => void handleCreate()} disabled={saving}>
              {saving ? (
                <Loader2 className="size-3.5 mr-1.5 animate-spin" />
              ) : (
                <Check className="size-3.5 mr-1.5" />
              )}
              Create warehouse
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        open={confirmDelete !== null}
        onClose={() => setConfirmDelete(null)}
        title={`Delete ${confirmDelete?.name ?? ""}?`}
      >
        <div className="space-y-4">
          <p className="text-sm text-muted-foreground">
            This removes the warehouse, its shelves and its operation types.
            It is refused if any stock or transfer still depends on it.
          </p>
          <div className="flex justify-end gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setConfirmDelete(null)}
              disabled={saving}
            >
              Keep it
            </Button>
            <Button size="sm" onClick={() => void handleDelete()} disabled={saving}>
              {saving ? (
                <Loader2 className="size-3.5 mr-1.5 animate-spin" />
              ) : (
                <Check className="size-3.5 mr-1.5" />
              )}
              Delete
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
