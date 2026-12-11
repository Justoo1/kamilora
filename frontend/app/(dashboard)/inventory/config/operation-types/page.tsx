"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { AlertCircle, Loader2, Plus, ArrowLeftRight, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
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
import {
  createPickingType,
  deletePickingType,
  fetchPickingTypes,
  fetchStockLocations,
  fetchWarehouses,
  updatePickingType,
  type PickingTypeCode,
  type StockLocation,
  type StockPickingType,
  type StockWarehouse,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

const selectCls =
  "w-full rounded-lg border border-border bg-card px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50";

/** Odoo's `stock.picking.type.code` selection, verbatim — "Type of Operation"
 *  with Receipt / Delivery / Internal Transfer (`stock_picking.py:48`). The
 *  suffix after each name is ours, because "Receipt" alone doesn't say which way
 *  the goods travel to someone meeting the screen for the first time. */
const OPERATION_TYPES: {
  value: PickingTypeCode;
  label: string;
  /** Short form for the table badge. */
  badge: string;
  /** Default sequence code offered when this type is picked. */
  sequenceCode: string;
}[] = [
  {
    value: "incoming",
    label: "Receipt — goods arriving from a vendor",
    badge: "Receipt",
    sequenceCode: "IN",
  },
  {
    value: "outgoing",
    label: "Delivery — goods leaving to a customer",
    badge: "Delivery",
    sequenceCode: "OUT",
  },
  {
    value: "internal",
    label: "Internal Transfer — between our own shelves",
    badge: "Internal",
    sequenceCode: "INT",
  },
];

const OPERATION_TYPE_BY_CODE = new Map(OPERATION_TYPES.map((t) => [t.value, t]));

/** Which ends the operator sets on this type, mirroring Odoo's Locations group:
 *  a source is required for outgoing and internal, a destination for incoming
 *  and internal (`view_picking_type_form`). The other end is a virtual
 *  counterparty the operation type owns, not a choice. */
function endsFor(code: PickingTypeCode): { src: boolean; dest: boolean } {
  return {
    src: code === "outgoing" || code === "internal",
    dest: code === "incoming" || code === "internal",
  };
}

export default function OperationTypesPage() {
  const perms = useAppPermissions("inventory");
  const canEdit = perms.has("configure");
  const canDelete = perms.canDelete;

  const [types, setTypes] = useState<StockPickingType[]>([]);
  /* Only an internal type can travel in two steps — a receipt or a delivery
     has a virtual counterparty at one end, so there is nowhere for goods to
     wait. With none on the list the column is a heading over dashes. */
  const hasInternal = types.some((t) => t.code === "internal");
  const [warehouses, setWarehouses] = useState<StockWarehouse[]>([]);
  const [locations, setLocations] = useState<StockLocation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [creating, setCreating] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [draftCode, setDraftCode] = useState<PickingTypeCode>("incoming");
  const [draftSeq, setDraftSeq] = useState("IN");
  const [draftWarehouse, setDraftWarehouse] = useState("");
  const [draftSrc, setDraftSrc] = useState("");
  const [draftDest, setDraftDest] = useState("");
  const [confirmDelete, setConfirmDelete] = useState<StockPickingType | null>(null);

  const draftEnds = endsFor(draftCode);

  /** Only internal locations can be an end the operator sets — a counterparty
   *  end is filled by the server from the type's direction, so it is never
   *  offered here. */
  const internalLocations = locations.filter(
    (l) => l.usage === "internal" && !l.is_shared,
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [t, w, l] = await Promise.all([
        fetchPickingTypes(),
        fetchWarehouses(),
        fetchStockLocations({ includeShared: true }),
      ]);
      setTypes(t);
      setWarehouses(w);
      setLocations(l);
      setDraftWarehouse((current) => current || w[0]?.id || "");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load operation types.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  function locationName(id: string | null): string {
    if (!id) return "—";
    const found = locations.find((l) => l.id === id);
    return found?.complete_name ?? found?.name ?? "—";
  }

  /** Switching the type of operation re-offers that type's usual sequence code
   *  and drops any end the new direction doesn't set — an internal source left
   *  behind on a Receipt would be sent and silently ignored. */
  function changeDraftCode(next: PickingTypeCode) {
    const previous = OPERATION_TYPE_BY_CODE.get(draftCode);
    setDraftCode(next);
    if (draftSeq === (previous?.sequenceCode ?? "")) {
      setDraftSeq(OPERATION_TYPE_BY_CODE.get(next)?.sequenceCode ?? "");
    }
    const ends = endsFor(next);
    if (!ends.src) setDraftSrc("");
    if (!ends.dest) setDraftDest("");
  }

  async function handleCreate() {
    setSaving(true);
    setError(null);
    try {
      await createPickingType({
        name: draftName.trim(),
        code: draftCode,
        warehouse_id: draftWarehouse,
        sequence_code: draftSeq.trim(),
        // Omitted ends fall back to the direction's own defaults server-side.
        ...(draftEnds.src && draftSrc
          ? { default_location_src_id: draftSrc }
          : {}),
        ...(draftEnds.dest && draftDest
          ? { default_location_dest_id: draftDest }
          : {}),
      });
      setCreating(false);
      setDraftName("");
      setDraftSrc("");
      setDraftDest("");
      setDraftSeq(OPERATION_TYPE_BY_CODE.get(draftCode)?.sequenceCode ?? "");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create.");
    } finally {
      setSaving(false);
    }
  }

  async function patch(row: StockPickingType, data: Record<string, unknown>) {
    setError(null);
    try {
      const updated = await updatePickingType(row.id, data);
      setTypes((current) => current.map((t) => (t.id === row.id ? updated : t)));
    } catch (err) {
      const message = err instanceof Error ? err.message : "Failed to save.";
      // Reload first: these inputs are uncontrolled, so a refused edit would
      // otherwise keep showing a value the server never accepted. Set the
      // message *after*, because load() clears it on the way in.
      await load();
      setError(message);
    }
  }

  async function handleDelete() {
    if (!confirmDelete) return;
    setSaving(true);
    setError(null);
    try {
      await deletePickingType(confirmDelete.id);
      setConfirmDelete(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete.");
      setConfirmDelete(null);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Operation Types" />
        {canEdit && warehouses.length > 0 && (
          <PrimaryButton onClick={() => setCreating(true)}>
            <Plus className="size-3.5" />
            New Operation Type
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


        {loading ? (
          <div className="flex items-center justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : types.length === 0 ? (
          <div className="mx-6 my-5 flex flex-col items-center justify-center gap-2 rounded-xl border border-border py-16 text-center">
            <ArrowLeftRight className="size-10 text-primary/20" />
            <p className="text-sm font-medium text-foreground">
              No operation types yet.
            </p>
            {warehouses.length === 0 ? (
              // A dead end is worse than no button. Take them where they can
              // actually act instead of naming a screen they have to hunt for.
              <Link
                href="/inventory/config/warehouses"
                className="text-xs text-primary underline underline-offset-2"
              >
                Create a warehouse first — it sets these up for you
              </Link>
            ) : (
              <p className="text-xs text-muted-foreground">
                Stock can&apos;t move until a warehouse has at least one.
              </p>
            )}
          </div>
        ) : (
          /* Full width and inset like every other block in this scroll region.
             `max-w-4xl` with no margin pinned eight columns into a narrow box
             hard against the left edge, while the explainer above and the empty
             state below both sit at `mx-6`. */
          <div className="mx-6 my-5 overflow-x-auto rounded-xl border border-border">
            <ListTable
              head={
                <>
                  <Th>Name</Th>
                  <Th>Warehouse</Th>
                  <Th>Type of Operation</Th>
                  <Th>Code</Th>
                  <Th>From → To</Th>
                  {/* In the order the cells below are actually written. These
                      two were the other way round, so the Two-step checkbox sat
                      under "Issued" and the Issued counter under "Two-step" —
                      a tick box headed by a count, and a number box headed by a
                      yes/no. The column counts matched, so nothing looked
                      broken until you read it.

                      Drawn only when something on the list can use it. Nothing
                      but an internal type can, so on a warehouse with only
                      Receipts and Deliveries the column was a header over a
                      row of dashes. */}
                  {hasInternal && (
                    <Th title="Internal transfers only. The goods leave the source shelf and wait in transit until someone receives them, so a journey that takes time is visible while it is happening. On by default, because that is what moving goods between shelves actually is.">
                      Two-step
                    </Th>
                  )}
                  <Th
                    align="right"
                    title="How many documents this type has numbered so far. The next reference continues from it, so WH/IN/00007 means six already exist. It can be moved forward when migrating from another system, never backward."
                  >
                    Issued
                  </Th>
                  <Th className="w-10" />
                </>
              }
            >
                {types.map((row) => (
                  <Tr key={row.id}>
                    <Td>
                      {canEdit ? (
                        <Input
                          defaultValue={row.name}
                          aria-label={`Name for ${row.sequence_code}`}
                          onBlur={(e) =>
                            e.target.value.trim() !== row.name &&
                            void patch(row, { name: e.target.value.trim() })
                          }
                          className="h-7 w-40 text-xs"
                        />
                      ) : (
                        <span className="font-medium text-foreground">{row.name}</span>
                      )}
                    </Td>
                    <Td className="text-muted-foreground">
                      {row.warehouse_name ?? "—"}
                    </Td>
                    <Td>
                      <span
                        className={cn(
                          "rounded-md px-1.5 py-0.5 text-xs font-medium",
                          row.code === "incoming" &&
                            "bg-teal-100 text-teal-700 dark:bg-teal-900/40 dark:text-teal-300",
                          row.code === "outgoing" &&
                            "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
                          row.code === "internal" &&
                            "bg-sky-100 text-sky-700 dark:bg-sky-900/40 dark:text-sky-300",
                        )}
                      >
                        {OPERATION_TYPE_BY_CODE.get(row.code)?.badge ?? row.code}
                      </span>
                    </Td>
                    <Td>
                      {canEdit ? (
                        <Input
                          defaultValue={row.sequence_code}
                          aria-label={`Sequence code for ${row.name}`}
                          maxLength={8}
                          onBlur={(e) => {
                            const next = e.target.value.trim().toUpperCase();
                            if (next && next !== row.sequence_code) {
                              void patch(row, { sequence_code: next });
                            }
                          }}
                          className="h-7 w-20 font-mono text-xs"
                        />
                      ) : (
                        <span className="font-mono text-xs text-muted-foreground">
                          {row.sequence_code}
                        </span>
                      )}
                    </Td>
                    <Td className="text-xs text-muted-foreground">
                      {locationName(row.default_location_src_id)} →{" "}
                      {locationName(row.default_location_dest_id)}
                    </Td>
                    {/* Only internal types can travel in two steps — a receipt
                        already has a virtual counterparty at one end, so there
                        is nowhere for it to wait (NAP-188). */}
                    {hasInternal && (
                    <Td>
                      {row.code !== "internal" ? (
                        /* Blank, not a dash. A dash reads as a missing value
                           worth chasing; this column simply does not apply to a
                           receipt or a delivery. */
                        null
                      ) : canEdit ? (
                        <label className="flex items-center gap-2 text-xs">
                          <input
                            type="checkbox"
                            className="size-3.5 rounded-[3px] accent-[hsl(var(--foreground))]"
                            aria-label={`Two-step for ${row.name}`}
                            checked={row.two_step}
                            onChange={(e) =>
                              void patch(row, { two_step: e.target.checked })
                            }
                          />
                          Send, then receive
                        </label>
                      ) : (
                        <span className="text-xs text-muted-foreground">
                          {row.two_step ? "Send, then receive" : "One step"}
                        </span>
                      )}
                    </Td>
                    )}
                    <Td align="right">
                      {canEdit ? (
                        <Input
                          type="number"
                          min={row.sequence_number}
                          defaultValue={row.sequence_number}
                          aria-label={`Issued count for ${row.name}`}
                          title="Move it forward when migrating from another system. It can't go backward — that would re-issue numbers that already exist."
                          onBlur={(e) => {
                            const next = Number(e.target.value);
                            if (
                              Number.isFinite(next) &&
                              next !== row.sequence_number
                            ) {
                              void patch(row, { sequence_number: next });
                            }
                          }}
                          className="h-7 w-20 ml-auto text-right tabular-nums text-xs"
                        />
                      ) : (
                        <span className="tabular-nums text-muted-foreground">
                          {row.sequence_number}
                        </span>
                      )}
                    </Td>
                    <Td align="right">
                      {canDelete && (
                        <button
                          onClick={() => setConfirmDelete(row)}
                          aria-label={`Delete ${row.name}`}
                          className="rounded-lg p-1.5 text-muted-foreground hover:bg-muted/50 hover:text-destructive"
                        >
                          <Trash2 className="size-3.5" />
                        </button>
                      )}
                    </Td>
                  </Tr>
                ))}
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
        title="New Operation Type"
      >
        <div className="space-y-4">
          <div className="grid gap-1.5">
            <label htmlFor="ot-name" className="text-xs font-medium text-muted-foreground">
              Name
            </label>
            <Input
              id="ot-name"
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              placeholder="Returns"
              className="h-9"
            />
          </div>

          <div className="grid gap-1.5">
            <label
              htmlFor="ot-warehouse"
              className="text-xs font-medium text-muted-foreground"
            >
              Warehouse
            </label>
            <select
              id="ot-warehouse"
              value={draftWarehouse}
              onChange={(e) => setDraftWarehouse(e.target.value)}
              className={cn(selectCls, "h-9")}
            >
              {warehouses.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name} ({w.code})
                </option>
              ))}
            </select>
          </div>

          <div className="grid gap-1.5">
            <label
              htmlFor="ot-direction"
              className="text-xs font-medium text-muted-foreground"
            >
              Type of Operation
            </label>
            <select
              id="ot-direction"
              value={draftCode}
              onChange={(e) => changeDraftCode(e.target.value as PickingTypeCode)}
              className={cn(selectCls, "h-9")}
            >
              {OPERATION_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </div>

          <div className="grid gap-1.5">
            <label htmlFor="ot-seq" className="text-xs font-medium text-muted-foreground">
              Reference Sequence
            </label>
            <Input
              id="ot-seq"
              value={draftSeq}
              onChange={(e) => setDraftSeq(e.target.value.toUpperCase())}
              placeholder="RET"
              maxLength={8}
              className="h-9 font-mono"
            />
            <p className="text-[11px] text-muted-foreground">
              The middle of every reference this type issues. Must differ from the
              other types in this warehouse.
            </p>
          </div>

          {/* Odoo's "Locations" group. Only the ends this direction actually
              sets are shown; the other is a virtual counterparty the type owns
              (Vendors in, Customers out) and not a per-type choice. */}
          <div className="grid gap-3 rounded-lg border border-border bg-muted/20 p-3">
            <p className="text-xs font-semibold text-foreground">Shelves</p>
            {draftEnds.src && (
              <div className="grid gap-1.5">
                <label
                  htmlFor="ot-src"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Default Source Shelf
                </label>
                <select
                  id="ot-src"
                  value={draftSrc}
                  onChange={(e) => setDraftSrc(e.target.value)}
                  className={cn(selectCls, "h-9")}
                >
                  <option value="">— Use the warehouse default —</option>
                  {internalLocations.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.complete_name ?? l.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {draftEnds.dest && (
              <div className="grid gap-1.5">
                <label
                  htmlFor="ot-dest"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Default Destination Shelf
                </label>
                <select
                  id="ot-dest"
                  value={draftDest}
                  onChange={(e) => setDraftDest(e.target.value)}
                  className={cn(selectCls, "h-9")}
                >
                  <option value="">— Use the warehouse default —</option>
                  {internalLocations.map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.complete_name ?? l.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <p className="text-[11px] text-muted-foreground">
              {draftCode === "internal"
                ? "Both ends are ours. Left alone, transfers of this type run Input → Stock."
                : draftCode === "incoming"
                  ? "Goods arrive from Vendors into the destination below."
                  : "Goods leave the source below and go out to Customers."}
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
              onClick={() => void handleCreate()}
              disabled={saving || !draftName.trim() || !draftSeq.trim()}
            >
              {saving && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Create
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
            Refused if any transfer still uses it, so their references keep
            resolving.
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
              {saving && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              Delete
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
