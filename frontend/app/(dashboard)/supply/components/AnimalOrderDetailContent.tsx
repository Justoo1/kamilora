"use client";

/**
 * One animal order, laid out as Odoo's form: the study director's part, the
 * Animal Orderer's part, and the status read from the item request behind it.
 * The Animal Orderer raises that request from here (quantity = males +
 * females, "create the PO on approval" on), and anyone prints the Animal
 * Request form. Buttons follow the server's `can_*` flags.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Pencil, Printer, ShoppingCart, Trash2, X } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { ErpInput, Field, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import {
  ANIMAL_ORDER_STATE_TONES,
  deleteAnimalOrder,
  fetchAnimalOrder,
  fetchAnimalRequestPdf,
  fetchPrefill,
  fetchProductSuggestion,
  lookupProducts,
  lookupVendors,
  raiseAnimalOrderRequest,
  trimDecimal,
  type AnimalOrder,
} from "@/lib/supply-ordering";
import { LookupPicker, type LookupOption } from "./LookupPicker";

const CRUMBS = [
  { label: "Supply Ordering", href: "/supply/requests?view=board" },
  { label: "Animal Ordering", href: "/supply/animal-orders" },
];

function messageFor(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[10rem_1fr] gap-x-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-foreground">{children}</dd>
    </div>
  );
}

function tags(values: string[]) {
  return values.length ? (
    <span className="ml-2 text-xs text-muted-foreground">{values.join("; ")}</span>
  ) : null;
}

export function AnimalOrderDetailContent({ orderId }: { orderId: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const [raising, setRaising] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);

  const { data: order, isLoading, isError } = useQuery({
    queryKey: queryKeys.supplyOrdering.animalOrder(orderId),
    queryFn: () => fetchAnimalOrder(orderId),
  });

  const remove = useMutation({
    mutationFn: () => deleteAnimalOrder(orderId),
    onSuccess: () => {
      // Marked stale, not refetched: the one query on screen is the order just
      // deleted. Awaiting its refetch (a 404, retried twice) held the dialog
      // ~3 s and flashed "Could not load this animal order." before the board.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.supplyOrdering.all(),
        refetchType: "none",
      });
      router.push("/supply/animal-orders");
    },
  });

  async function print() {
    setPrintError(null);
    setPrinting(true);
    try {
      const blob = await fetchAnimalRequestPdf(orderId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } catch (err) {
      setPrintError(messageFor(err));
    } finally {
      setPrinting(false);
    }
  }

  if (isLoading) return <div className="p-6 text-sm text-muted-foreground">Loading animal order…</div>;
  if (isError || !order) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load this animal order.
      </div>
    );
  }

  const total = order.male_count + order.female_count;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title={`Animal order ${order.study_number ?? ""}`.trim()}
        status={
          <span className="flex items-center gap-2">
            <StatusPill tone={ANIMAL_ORDER_STATE_TONES[order.state]}>{order.status_label}</StatusPill>
            <StatusPill tone={order.is_glp ? "info" : "neutral"}>{order.is_glp ? "GLP" : "NON-GLP"}</StatusPill>
          </span>
        }
        actions={
          <>
            {order.can_raise_request && (
              <PrimaryButton onClick={() => setRaising(true)}>
                <ShoppingCart className="h-3.5 w-3.5" />
                Raise item request
              </PrimaryButton>
            )}
            <GhostButton onClick={() => void print()} disabled={printing}>
              {printing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Printer className="h-3.5 w-3.5" />}
              Print Animal Request
            </GhostButton>
            {(order.can_edit || order.can_edit_orderer) && (
              <GhostButton onClick={() => router.push(`/supply/animal-orders/${order.id}/edit`)}>
                <Pencil className="h-3.5 w-3.5" />
                Edit
              </GhostButton>
            )}
            {order.can_delete && (
              <button
                onClick={() => setConfirmingDelete(true)}
                className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/40 px-3 text-xs font-medium text-destructive hover:bg-destructive/5"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Delete
              </button>
            )}
          </>
        }
      />

      {printError && (
        <div className="mx-6 mt-4 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {printError}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto bg-card">
        <div className="grid gap-x-10 px-6 py-6 lg:grid-cols-2">
          <section aria-label="Study director">
            <h2 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Study director</h2>
            <dl className="divide-y divide-border">
              <Row label="Study">
                <span className="font-mono">{order.study_number ?? "—"}</span>
                {order.study_title && <span className="ml-2 text-muted-foreground">{order.study_title}</span>}
              </Row>
              <Row label="Study director">{order.study_director_name ?? "—"}</Row>
              <Row label="Species · strain">
                {order.species_label ?? "—"}
                {order.strain_label && <span className="text-muted-foreground"> · {order.strain_label}</span>}
              </Row>
              <Row label="Males">
                {order.male_count}
                {tags(order.male_characteristics)}
              </Row>
              <Row label="Females">
                {order.female_count}
                {tags(order.female_characteristics)}
              </Row>
              <Row label="Duration">{order.duration_label ?? "—"}</Row>
              <Row label="Date needed">{formatDate(order.date_needed)}</Row>
              <Row label="Release date">{order.date_release ? formatDate(order.date_release) : "—"}</Row>
              <Row label="Study start">{order.date_study_start ? formatDate(order.date_study_start) : "—"}</Row>
              <Row label="Entered by">
                {order.created_by_name ?? "—"}
                {order.created_at && (
                  <span className="ml-2 text-xs text-muted-foreground">{formatDateTime(order.created_at)}</span>
                )}
              </Row>
            </dl>
          </section>

          <section aria-label="Animal Orderer">
            <h2 className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Animal Orderer</h2>
            <dl className="divide-y divide-border">
              <Row label="Item request">
                {order.item_request_id ? (
                  <Link href={`/supply/requests/${order.item_request_id}`} className="font-mono text-primary hover:underline">
                    {order.item_request_name}
                  </Link>
                ) : (
                  <span className="text-muted-foreground">
                    Not raised yet{order.can_raise_request ? "" : ": an Animal Orderer raises it"}
                  </span>
                )}
              </Row>
              <Row label="Request number">{order.request_number ?? "—"}</Row>
              <Row label="Room">{order.room_name ?? "—"}</Row>
              <Row label="Scheduled arrival">
                {order.date_scheduled_arrival ? formatDate(order.date_scheduled_arrival) : "—"}
              </Row>
              <Row label="Source">{order.vendor_name ?? "—"}</Row>
              <Row label="PO number">
                <span className="font-mono">{order.purchase_order_name ?? "—"}</span>
              </Row>
              <Row label="Animal orderer">
                {order.animal_orderer_name ?? "—"}
                {order.item_request_created_at && (
                  <span className="ml-2 text-xs text-muted-foreground">
                    {formatDateTime(order.item_request_created_at)}
                  </span>
                )}
              </Row>
            </dl>
          </section>
        </div>
      </div>

      <RaiseRequestModal
        order={order}
        total={total}
        open={raising}
        onClose={() => setRaising(false)}
        onRaised={(saved) => {
          queryClient.setQueryData(queryKeys.supplyOrdering.animalOrder(orderId), saved);
          void queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
          setRaising(false);
        }}
        formatDate={formatDate}
      />

      <ConfirmDialog
        open={confirmingDelete}
        title={`Delete animal order ${order.study_number ?? ""}`.trim()}
        message="This removes the order for good. Nothing has been requested from purchasing yet."
        confirmLabel="Delete"
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={() => remove.mutate()}
      />
    </div>
  );
}

async function searchProducts(q: string): Promise<LookupOption[]> {
  return (await lookupProducts(q))
    .filter((h) => h.variant_id !== null)
    .map((h) => ({ id: h.variant_id as string, label: h.display_name, detail: h.default_code }));
}

async function searchVendors(q: string): Promise<LookupOption[]> {
  return (await lookupVendors(q)).map((v) => ({ id: v.id, label: v.name }));
}

/** Odoo's Animal Orderer creating the request from the order. The product is
 *  picked (decision A2), starting from the one last used for this strain; the
 *  vendor and price fill from its price list as on the request form. */
function RaiseRequestModal({
  order,
  total,
  open,
  onClose,
  onRaised,
  formatDate,
}: {
  order: AnimalOrder;
  total: number;
  open: boolean;
  onClose: () => void;
  onRaised: (saved: AnimalOrder) => void;
  formatDate: (iso: string) => string;
}) {
  const [product, setProduct] = useState<LookupOption | null>(null);
  const [vendor, setVendor] = useState<LookupOption | null>(null);
  const [unitPrice, setUnitPrice] = useState("");
  const [hasSupplier, setHasSupplier] = useState<boolean | null>(null);

  const { data: suggestion } = useQuery({
    queryKey: queryKeys.supplyOrdering.productSuggestion(order.id),
    queryFn: () => fetchProductSuggestion(order.id),
    enabled: open,
  });

  async function pick(option: LookupOption | null) {
    setProduct(option);
    setVendor(null);
    setUnitPrice("");
    setHasSupplier(null);
    if (!option) return;
    try {
      const prefill = await fetchPrefill({ product_id: option.id, quantity: String(total) });
      setHasSupplier(prefill.has_supplier);
      if (prefill.has_supplier && prefill.vendor_id) {
        setVendor({ id: prefill.vendor_id, label: prefill.vendor_name ?? "" });
        setUnitPrice(trimDecimal(prefill.unit_price));
      }
    } catch {
      setHasSupplier(false);
    }
  }

  useEffect(() => {
    if (open && suggestion && !product) void pick({ id: suggestion.product_id, label: suggestion.display_name });
    // Only when the suggestion arrives for a freshly opened dialog.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, suggestion]);

  const raise = useMutation({
    mutationFn: () =>
      raiseAnimalOrderRequest(order.id, {
        product_id: (product as LookupOption).id,
        vendor_id: vendor?.id ?? null,
        unit_price: unitPrice === "" ? null : unitPrice,
      }),
    onSuccess: onRaised,
  });

  const ready = Boolean(product) && Boolean(vendor) && unitPrice !== "" && Number(unitPrice) >= 0;

  return (
    <Modal open={open} onClose={onClose} title="Raise the item request" maxWidth="max-w-xl">
      <div className="space-y-3">
        <p className="text-sm text-muted-foreground">
          {total} animal{total === 1 ? "" : "s"} ({order.male_count} M + {order.female_count} F) for{" "}
          {order.study_number ?? "the study"}, needed {formatDate(order.date_needed)}. The request asks for
          the purchase order on approval.
        </p>
        <Field label="Product" required htmlFor="ao-product">
          <LookupPicker
            inputId="ao-product"
            value={product}
            onChange={(option) => void pick(option)}
            search={searchProducts}
            placeholder="Search purchasable products…"
            inline
          />
          {suggestion && product?.id === suggestion.product_id && (
            <p className="text-xs text-muted-foreground">The product last ordered for {order.strain_label}.</p>
          )}
        </Field>
        {product && hasSupplier === false && (
          <p className="text-xs text-muted-foreground" role="status">
            No supplier is on file for this product. Pick a vendor and enter a price (0 if unknown).
          </p>
        )}
        {product && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Vendor" required htmlFor="ao-vendor">
              <LookupPicker
                inputId="ao-vendor"
                value={vendor}
                onChange={setVendor}
                search={searchVendors}
                placeholder="Search vendors…"
                minChars={0}
                inline
              />
            </Field>
            <Field label="Unit price" required htmlFor="ao-unit-price">
              <ErpInput
                id="ao-unit-price"
                type="number"
                min="0"
                step="any"
                value={unitPrice}
                onChange={(e) => setUnitPrice(e.target.value)}
              />
            </Field>
          </div>
        )}
        {messageFor(raise.error) && <p className="text-xs text-destructive">{messageFor(raise.error)}</p>}
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={raise.isPending}>
            <X className="h-3.5 w-3.5" />
            Cancel
          </GhostButton>
          <PrimaryButton onClick={() => raise.mutate()} disabled={!ready || raise.isPending}>
            {raise.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
            Raise item request
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}
