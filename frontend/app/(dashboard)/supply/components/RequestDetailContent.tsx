"use client";

/**
 * One item request: what was asked for, by whom, for when, and what has
 * happened to it. The actions are drawn from the server's `can_*` flags, so
 * a button that appears is one that will succeed.
 */

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArchiveRestore,
  Check,
  Link2Off,
  Loader2,
  Pencil,
  ShoppingCart,
  Trash2,
  X,
} from "lucide-react";
import { Attachments } from "@/components/shared/Attachments/Attachments";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { RichTextView } from "@/components/shared/RichTextView";
import {
  ErpTextarea,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { formatCurrency } from "@/lib/accounting";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";
import {
  addToOrder,
  approveItemRequest,
  archiveItemRequest,
  createRfqFor,
  deleteItemRequest,
  detachFromOrder,
  fetchItemRequest,
  fetchOpenOrders,
  ITEM_REQUEST_STATE_TONES,
  formatQuantity,
  rejectItemRequest,
  unarchiveItemRequest,
  type ApproveRest,
  type ItemRequest,
  type StockShort,
} from "@/lib/supply-ordering";
import { describeRfqs } from "./RequestsContent";
import { StockShortDialog, stockShortFrom } from "./StockShortDialog";

const PO_STATE_LABELS: Record<string, string> = {
  draft: "RFQ (draft)",
  sent: "RFQ sent",
  purchase: "Confirmed",
  done: "Done",
  cancel: "Cancelled",
};

const CRUMBS = [{ label: "Supply Ordering", href: "/supply/requests?view=board" }];

/** Where the request's stock stands on its issue: "4 of 10 held",
 *  "10 of 10 issued". Bought goods are held on the same issue as they land. */
export function issueStatus(request: ItemRequest): string {
  if (request.issue_state === "cancel") return "Cancelled";
  const of = `of ${formatQuantity(request.quantity)}`;
  const issued = Number(request.qty_issued ?? 0);
  if (request.issue_state === "done") {
    return `${formatQuantity(request.qty_issued)} ${of} issued`;
  }
  const held = `${formatQuantity(request.qty_held ?? "0")} ${of} held`;
  return issued > 0 ? `${held} · ${formatQuantity(request.qty_issued)} issued` : held;
}

function messageFor(err: unknown): string | null {
  if (!err) return null;
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[9rem_1fr] gap-x-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 text-foreground">{children}</dd>
    </div>
  );
}

export function RequestDetailContent({ requestId }: { requestId: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime, decimalAccuracy, defaultCurrency } = useSettings();
  // The issue links into Inventory only for someone who can open it there.
  const canSeeInventory = useAppPermissions("inventory").canRead;
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");
  const [choosingOrder, setChoosingOrder] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const { data: request, isLoading, isError } = useQuery({
    queryKey: queryKeys.supplyOrdering.detail(requestId),
    queryFn: () => fetchItemRequest(requestId),
  });

  function refresh(saved?: ItemRequest) {
    if (saved) queryClient.setQueryData(queryKeys.supplyOrdering.detail(requestId), saved);
    queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
  }

  // Short of stock, the first Approve comes back asking (StockShortDialog);
  // the second carries the approver's choice.
  const [short, setShort] = useState<StockShort | null>(null);
  const approve = useMutation({
    mutationFn: (rest?: ApproveRest) => approveItemRequest(requestId, rest),
    onSuccess: (saved) => {
      setShort(null);
      refresh(saved);
    },
    onError: (err) => {
      const figures = stockShortFrom(err);
      if (figures) setShort(figures);
    },
  });
  const reject = useMutation({
    mutationFn: () => rejectItemRequest(requestId, reason.trim() || undefined),
    onSuccess: (saved) => {
      setRejecting(false);
      setReason("");
      refresh(saved);
    },
  });
  const archive = useMutation({
    mutationFn: (archived: boolean) =>
      archived ? archiveItemRequest(requestId) : unarchiveItemRequest(requestId),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: () => deleteItemRequest(requestId),
    onSuccess: () => {
      // Stale, not refetched: refetching the request just deleted is a 404.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.supplyOrdering.all(),
        refetchType: "none",
      });
      router.push("/supply/requests?view=board");
    },
  });
  const rfq = useMutation({
    mutationFn: () => createRfqFor(requestId),
    onSuccess: (result) => {
      setNotice(describeRfqs(result));
      refresh();
    },
  });
  const join = useMutation({
    mutationFn: (orderId: string) => addToOrder(requestId, orderId),
    onSuccess: (saved) => {
      setChoosingOrder(false);
      setNotice(`${saved.name} added to ${saved.purchase_order_name ?? "the RFQ"}.`);
      refresh(saved);
    },
  });
  const detach = useMutation({
    mutationFn: () => detachFromOrder(requestId),
    onSuccess: (saved) => {
      setNotice(`${saved.name} is off the RFQ and approved again.`);
      refresh(saved);
    },
  });
  const { data: openOrders, isLoading: loadingOrders } = useQuery({
    queryKey: [...queryKeys.supplyOrdering.detail(requestId), "open-orders"],
    queryFn: () => fetchOpenOrders(requestId),
    enabled: choosingOrder,
  });

  if (isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading request…</div>;
  }
  if (isError || !request) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load this request.
      </div>
    );
  }

  const busy =
    approve.isPending ||
    reject.isPending ||
    archive.isPending ||
    remove.isPending ||
    rfq.isPending ||
    detach.isPending;
  const actionError =
    (short ? null : messageFor(approve.error)) ??
    messageFor(archive.error) ??
    messageFor(reject.error) ??
    messageFor(rfq.error) ??
    messageFor(detach.error);
  const money = (value: string) => formatCurrency(value, defaultCurrency, decimalAccuracy);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title={request.name}
        status={
          <span className="flex items-center gap-2">
            <StatusPill tone={ITEM_REQUEST_STATE_TONES[request.state]}>
              {request.state_label}
            </StatusPill>
            {!request.is_active && <StatusPill tone="neutral">Archived</StatusPill>}
          </span>
        }
        actions={
          <>
            {request.can_approve && (
              <PrimaryButton onClick={() => approve.mutate(undefined)} disabled={busy}>
                {approve.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Check className="h-3.5 w-3.5" />
                )}
                Approve
              </PrimaryButton>
            )}
            {request.can_reject && (
              <GhostButton onClick={() => setRejecting(true)} disabled={busy}>
                <X className="h-3.5 w-3.5" />
                Reject
              </GhostButton>
            )}
            {request.can_order && (
              <>
                <PrimaryButton onClick={() => rfq.mutate()} disabled={busy}>
                  {rfq.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <ShoppingCart className="h-3.5 w-3.5" />
                  )}
                  Create RFQ
                </PrimaryButton>
                <GhostButton
                  onClick={() => setChoosingOrder(true)}
                  disabled={busy}
                  title="Add this request to an RFQ already open with the same vendor"
                >
                  Add to RFQ…
                </GhostButton>
              </>
            )}
            {request.can_detach && (
              <GhostButton
                onClick={() => detach.mutate()}
                disabled={busy}
                title="Delete its line on the RFQ; the request is approved again"
              >
                <Link2Off className="h-3.5 w-3.5" />
                Remove from RFQ
              </GhostButton>
            )}
            {request.can_edit && (
              <GhostButton
                onClick={() => router.push(`/supply/requests/${request.id}/edit`)}
                disabled={busy}
              >
                <Pencil className="h-3.5 w-3.5" />
                Edit
              </GhostButton>
            )}
            {request.can_archive && (
              <GhostButton
                onClick={() => archive.mutate(request.is_active)}
                disabled={busy}
                title={request.is_active ? "Hide from every list; nothing is deleted" : undefined}
              >
                {request.is_active ? (
                  <Archive className="h-3.5 w-3.5" />
                ) : (
                  <ArchiveRestore className="h-3.5 w-3.5" />
                )}
                {request.is_active ? "Archive" : "Unarchive"}
              </GhostButton>
            )}
            {request.can_delete && (
              <button
                onClick={() => setConfirmingDelete(true)}
                disabled={busy}
                className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/40 px-3 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Delete
              </button>
            )}
          </>
        }
      />

      {notice && (
        <div
          role="status"
          className="mx-6 mt-4 flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs text-foreground"
        >
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} aria-label="Dismiss" className="text-muted-foreground">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {actionError && (
        <div className="mx-6 mt-4 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {actionError}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto bg-card">
        <div className="grid gap-x-10 px-6 py-6 lg:grid-cols-2">
          <dl className="divide-y divide-border">
            <Row label="Product">
              <span className="font-medium">{request.product_name}</span>
              {request.product_code && (
                <span className="ml-2 font-mono text-xs text-muted-foreground">
                  {request.product_code}
                </span>
              )}
            </Row>
            <Row label="Quantity">{formatQuantity(request.quantity)}</Row>
            <Row label="Unit price">{money(request.unit_price)}</Row>
            <Row label="Estimated total">
              <span className="font-medium">{money(request.calculated_total)}</span>
            </Row>
            <Row label="Vendor">{request.vendor_name ?? "—"}</Row>
            <Row label="Date needed">{formatDate(request.date_needed)}</Row>
            <Row label="Study">
              {request.study_id ? (
                <>
                  <Link
                    href={`/study-radar/studies/${request.study_id}`}
                    className="text-primary hover:underline"
                  >
                    {request.study_number ?? request.study_title}
                  </Link>
                  {/* Study Expenses has no sidebar entry (Nii, 2026-10-08: it
                      was never a menu in Odoo, and its home is the study page
                      once Projects is in scope). Until then it is one click
                      from any request that names a study. */}
                  <Link
                    href={`/supply/studies/${request.study_id}`}
                    className="ml-2 text-xs text-primary hover:underline"
                  >
                    Expenses
                  </Link>
                </>
              ) : (
                "—"
              )}
            </Row>
          </dl>
          <dl className="divide-y divide-border">
            <Row label="Requested by">
              {request.requester_name ?? "—"}
              {request.created_at && (
                <span className="ml-2 text-xs text-muted-foreground">
                  {formatDateTime(request.created_at)}
                </span>
              )}
            </Row>
            <Row label="Approved by">
              {request.approved_by_name ? (
                <>
                  {request.approved_by_name}
                  {request.approved_at && (
                    <span className="ml-2 text-xs text-muted-foreground">
                      {formatDateTime(request.approved_at)}
                    </span>
                  )}
                </>
              ) : (
                <span className="text-muted-foreground">Not yet</span>
              )}
            </Row>
            {request.rejected_by_name && (
              <Row label="Rejected by">
                {request.rejected_by_name}
                {request.rejected_at && (
                  <span className="ml-2 text-xs text-muted-foreground">
                    {formatDateTime(request.rejected_at)}
                  </span>
                )}
              </Row>
            )}
            <Row label="PO on approval">{request.auto_create_po ? "Yes" : "No"}</Row>
            {request.qty_in_stock !== null && (
              <Row label="In stock">{formatQuantity(request.qty_in_stock)}</Row>
            )}
            {request.issue_picking_id && (
              <Row label="Issue">
                {canSeeInventory ? (
                  <Link
                    href={`/inventory/deliveries/${request.issue_picking_id}`}
                    className="font-mono text-primary hover:underline"
                  >
                    {request.issue_picking_name}
                  </Link>
                ) : (
                  <span className="font-mono">{request.issue_picking_name}</span>
                )}
                <span className="ml-2 text-xs text-muted-foreground">
                  {issueStatus(request)}
                </span>
              </Row>
            )}
            {(request.purchase_order_id ||
              Number(request.qty_to_order) > 0 ||
              request.stock_only) && (
              <Row label="Purchase order">
                {request.purchase_order_id ? (
                  <>
                    <Link
                      href={`/purchase/orders/${request.purchase_order_id}`}
                      className="font-mono text-primary hover:underline"
                    >
                      {request.purchase_order_name ?? "PO"}
                    </Link>
                    <span className="ml-2 text-xs text-muted-foreground">
                      {PO_STATE_LABELS[request.purchase_order_state ?? ""] ?? request.purchase_order_state}
                      {request.qty_received !== null &&
                        ` · ${formatQuantity(request.qty_received)} of ${formatQuantity(request.qty_to_order)} received`}
                    </span>
                  </>
                ) : (
                  <span className="text-muted-foreground">
                    {request.stock_only
                      ? "Not ordered"
                      : request.state === "approved"
                        ? `${formatQuantity(request.qty_to_order)} to order`
                        : "—"}
                  </span>
                )}
              </Row>
            )}
          </dl>
        </div>

        <section className="border-t border-border px-6 py-6">
          <h2 className="mb-2 text-sm font-semibold text-foreground">Comments</h2>
          <RichTextView
            html={request.comments}
            className="text-sm"
            emptyFallback={<p className="text-sm text-muted-foreground">No comments.</p>}
          />
        </section>

        <section className="border-t border-border px-6 py-6">
          <Attachments resModel="so.item_request" resId={request.id} />
        </section>

        <section className="border-t border-border px-6 py-6">
          {/* Keyed on the request's state and last change so the thread reloads
              after every action on this page: Approve, Reject, Create RFQ and
              the rest post their notes server-side, and the thread's live
              updates skip the person who acted, so without the key it would
              read "No activity yet" until a reload. */}
          <Chatter
            key={`${request.state}-${request.updated_at ?? ""}-${request.purchase_order_line_id ?? ""}-${request.is_active}`}
            resModel="so.item_request"
            resId={request.id}
          />
        </section>
      </div>

      <StockShortDialog
        items={short ? [short] : []}
        canOrder={short?.can_order !== false}
        pending={approve.isPending ? ((approve.variables as ApproveRest | undefined) ?? null) : null}
        error={short && approve.isError && !stockShortFrom(approve.error) ? messageFor(approve.error) : null}
        onChoose={(rest) => approve.mutate(rest)}
        onCancel={() => {
          setShort(null);
          approve.reset();
        }}
      />

      <Modal open={rejecting} onClose={() => setRejecting(false)} title={`Reject ${request.name}`}>
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            The requester sees it on the request&apos;s Audit Trail. A reason helps them fix
            it rather than guess.
          </p>
          <ErpTextarea
            aria-label="Reason"
            placeholder="Why it is being rejected (optional)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
          />
          {messageFor(reject.error) && (
            <p className="text-xs text-destructive">{messageFor(reject.error)}</p>
          )}
          <div className="flex justify-end gap-2">
            <GhostButton onClick={() => setRejecting(false)} disabled={reject.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton onClick={() => reject.mutate()} disabled={reject.isPending}>
              {reject.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Reject request
            </PrimaryButton>
          </div>
        </div>
      </Modal>

      <Modal
        open={choosingOrder}
        onClose={() => setChoosingOrder(false)}
        title={`Add ${request.name} to an RFQ`}
      >
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Open RFQs to {request.vendor_name ?? "this vendor"}. The request becomes one
            more line on the one you pick.
          </p>
          {loadingOrders ? (
            <p className="text-sm text-muted-foreground">Looking for open RFQs…</p>
          ) : !openOrders || openOrders.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              No open RFQ to {request.vendor_name ?? "this vendor"}. Use Create RFQ instead.
            </p>
          ) : (
            <ul className="divide-y divide-border rounded-md border border-border">
              {openOrders.map((order) => (
                <li key={order.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                  <div>
                    <span className="font-mono">{order.name ?? "(unnumbered)"}</span>
                    <span className="ml-2 text-xs text-muted-foreground">
                      {PO_STATE_LABELS[order.state] ?? order.state} · {order.line_count} line
                      {order.line_count === 1 ? "" : "s"} · {formatDate(order.date_order)}
                    </span>
                  </div>
                  <PrimaryButton onClick={() => join.mutate(order.id)} disabled={join.isPending}>
                    Add here
                  </PrimaryButton>
                </li>
              ))}
            </ul>
          )}
          {messageFor(join.error) && (
            <p className="text-xs text-destructive">{messageFor(join.error)}</p>
          )}
          <div className="flex justify-end">
            <GhostButton onClick={() => setChoosingOrder(false)} disabled={join.isPending}>
              Close
            </GhostButton>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={confirmingDelete}
        title={`Delete ${request.name}`}
        message="This removes the request and its Audit Trail for good. Archiving hides it instead."
        confirmLabel="Delete"
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => setConfirmingDelete(false)}
        onConfirm={() => remove.mutate()}
      />
    </div>
  );
}
