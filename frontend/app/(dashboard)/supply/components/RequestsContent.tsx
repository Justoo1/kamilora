"use client";

/**
 * Item requests — the list and the board, one screen.
 *
 * Odoo's approvers worked the kanban: a column per state, approve or reject
 * from the card. The board here keeps that, and adds what the kanban lacked:
 * every column is paginated ("Show 20 more") and cards can be selected for
 * one bulk approve, reject or archive. The list view is the same rows as a
 * table with the shared pager. Filters, selection and the bulk bar are
 * shared between the two views, so switching never loses a selection.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  Check,
  ClipboardList,
  LayoutGrid,
  List as ListIcon,
  Loader2,
  Plus,
  ShoppingCart,
  Trash2,
  X,
} from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  ErpTextarea,
  FilterCheck,
  FilterInput,
  FilterSelect,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formatCurrency } from "@/lib/accounting";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";
import { cn } from "@/lib/utils";
import {
  approveItemRequest,
  bulkItemRequests,
  createRfqs,
  fetchItemRequestCounts,
  fetchItemRequests,
  ITEM_REQUEST_STATE_LABELS,
  ITEM_REQUEST_STATE_TONES,
  ITEM_REQUEST_STATES,
  formatQuantity,
  rejectItemRequest,
  type ApproveRest,
  type BulkAction,
  type BulkActionResult,
  type ItemRequest,
  type StockShort,
  type ItemRequestListParams,
  type ItemRequestState,
  type RfqResult,
} from "@/lib/supply-ordering";
import { StockShortDialog, stockShortFrom } from "./StockShortDialog";

const PAGE_SIZES = [25, 50, 100];
const BOARD_PAGE = 20;
const CRUMBS = [{ label: "Supply Ordering", href: "/supply/requests?view=board" }];

type ActiveFilter = "true" | "false" | "all";
type View = "list" | "board";

const FILTER_DEFAULTS = {
  q: "",
  state: "" as "" | ItemRequestState,
  // "" follows the role default (see mineByDefault); "true"/"false" are the
  // reader's own choice and stay in the link.
  mine: "" as "" | "true" | "false",
  active: "true" as ActiveFilter,
  view: "list" as View,
  page: 1,
};

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

/** "Approved 4 · skipped 1: IR00012 — already on a purchase order". */
function describeResult(action: BulkAction, result: BulkActionResult): string {
  const verb = { approve: "Approved", reject: "Rejected", archive: "Archived", delete: "Deleted" }[action];
  const head = `${verb} ${result.done}`;
  if (result.skipped.length === 0) return `${head}.`;
  const details = result.skipped.map((s) => `${s.name} — ${s.reason}`).join("; ");
  return `${head} · skipped ${result.skipped.length}: ${details}`;
}

/** "RFQ PO00042 to VWR for IR00007, IR00009 · skipped IR00011 — no unit price". */
export function describeRfqs(result: RfqResult): string {
  const raised = result.orders.map(
    (o) => `RFQ ${o.name ?? "(unnumbered)"} to ${o.vendor_name ?? "vendor"} for ${o.request_names.join(", ")}`,
  );
  // Measured again before ordering: stock that arrived since approval is
  // issued rather than bought.
  const fromStock = (result.from_stock ?? []).map((r) => r.name);
  const parts = [
    ...(raised.length > 0 ? [raised.join("; ")] : []),
    ...(fromStock.length > 0 ? [`${fromStock.join(", ")} in stock, nothing to order`] : []),
  ];
  const head = parts.length > 0 ? parts.join(" · ") : "No RFQ raised";
  if (result.skipped.length === 0) return `${head}.`;
  const details = result.skipped.map((s) => `${s.name} — ${s.reason}`).join("; ");
  return `${head} · skipped ${result.skipped.length}: ${details}`;
}

export function RequestsContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { formatDate, decimalAccuracy, defaultCurrency } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [pendingAction, setPendingAction] = useState<BulkAction | null>(null);
  const [reason, setReason] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [rejecting, setRejecting] = useState<ItemRequest | null>(null);
  const [cardReason, setCardReason] = useState("");

  // Odoo opened Supply Ordering on "My Item Requests". Here that is the
  // default only for people who can neither approve nor order: a requester
  // sees their own, while approvers, who also place the orders and whose work
  // is everyone's requests, open on all of them (Nii, 2026-10-10).
  const perms = useAppPermissions("supply_ordering");
  const mineByDefault = !perms.has("approve") && !perms.has("order");
  const mineOn = filters.mine === "true" || (filters.mine === "" && mineByDefault);

  const view: View = filters.view === "board" ? "board" : "list";
  const isFiltered =
    filters.q !== "" || filters.state !== "" || mineOn !== mineByDefault || filters.active !== "true";

  // Everything but state and paging — shared by the list, the board's
  // columns and the column counts, so the three always agree.
  const baseParams = useMemo<Omit<ItemRequestListParams, "state" | "page" | "size">>(
    () => ({
      q: filters.q || undefined,
      mine: mineOn || undefined,
      active: filters.active === "all" ? undefined : filters.active === "true",
      all: filters.active === "all" || undefined,
    }),
    [filters.q, mineOn, filters.active],
  );

  function resetSelection() {
    setSelected(new Set());
  }

  function updateFilters(patch: Partial<typeof FILTER_DEFAULTS>) {
    setFilters({ ...patch, page: 1 });
    resetSelection();
  }

  function toggleOne(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  // Approving short of stock comes back asking (StockShortDialog): one card,
  // or every short request of an Approve (n), answered with one choice.
  const [short, setShort] = useState<{
    items: StockShort[];
    ids: string[];
    request?: ItemRequest;
    canOrder: boolean;
  } | null>(null);

  const bulk = useMutation({
    mutationFn: ({ action, ids, rest }: { action: BulkAction; ids: string[]; rest?: ApproveRest }) =>
      bulkItemRequests(
        action,
        ids,
        action === "reject" ? reason.trim() || undefined : undefined,
        rest,
      ),
    onSuccess: (result, { action }) => {
      const asking = action === "approve" ? result.skipped.filter((s) => s.code === "stock_short") : [];
      const told = { ...result, skipped: result.skipped.filter((s) => s.code !== "stock_short") };
      setShort(
        asking.length > 0
          ? {
              items: asking.map((s) => ({
                name: s.name,
                held: s.held ?? "0",
                quantity: s.quantity ?? "0",
                product_name: s.product_name,
                vendor_name: s.vendor_name,
              })),
              ids: asking.map((s) => s.id),
              canOrder: perms.has("order"),
            }
          : null,
      );
      setNotice(told.done > 0 || told.skipped.length > 0 ? describeResult(action, told) : null);
      setPendingAction(null);
      setReason("");
      resetSelection();
      queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
    },
  });

  function runBulk(action: BulkAction) {
    bulk.mutate({ action, ids: [...selected] });
  }

  const rfq = useMutation({
    mutationFn: () => createRfqs([...selected]),
    onSuccess: (result) => {
      setNotice(describeRfqs(result));
      resetSelection();
      queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
    },
  });

  // One click on the card, as Odoo's approvers worked: its kanban card carried
  // Approve and Reject, and two approvers did 97% of 10,700 approvals there.
  const approveOne = useMutation({
    mutationFn: ({ request, rest }: { request: ItemRequest; rest?: ApproveRest }) =>
      approveItemRequest(request.id, rest),
    onSuccess: (saved) => {
      setShort(null);
      setNotice(`Approved ${saved.name}.`);
      queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
    },
    onError: (err, { request }) => {
      const figures = stockShortFrom(err);
      if (figures) {
        setShort({ items: [figures], ids: [request.id], request, canOrder: figures.can_order !== false });
      }
    },
  });
  const rejectOne = useMutation({
    mutationFn: ({ request, why }: { request: ItemRequest; why: string }) =>
      rejectItemRequest(request.id, why || undefined),
    onSuccess: (saved) => {
      setNotice(`Rejected ${saved.name}.`);
      setRejecting(null);
      setCardReason("");
      queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
    },
  });
  const cardActions: CardActions = {
    onApprove: (request) => approveOne.mutate({ request }),
    onReject: (request) => {
      rejectOne.reset();
      setRejecting(request);
    },
    busy: approveOne.isPending || rejectOne.isPending,
  };

  const money = (value: string) => formatCurrency(value, defaultCurrency, decimalAccuracy);
  const count = selected.size;

  return (
    <ListPage
      // The board is what the staff know as Odoo's "Supply Ordering"; the list
      // is the same records, titled as Odoo titled them.
      title={view === "board" ? "Supply Ordering" : "Item Requests"}
      crumbs={view === "board" ? undefined : CRUMBS}
      scrollKey={filters.page}
      actions={
        <div className="flex items-center gap-2">
          {count > 0 && (
            <>
              <PermissionGate appId="supply_ordering" action="order">
                <PrimaryButton
                  onClick={() => rfq.mutate()}
                  disabled={rfq.isPending || bulk.isPending}
                >
                  {rfq.isPending ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <ShoppingCart className="h-3.5 w-3.5" />
                  )}
                  Create RFQ ({count})
                </PrimaryButton>
              </PermissionGate>
              <PermissionGate appId="supply_ordering" action="approve">
                <PrimaryButton onClick={() => runBulk("approve")} disabled={bulk.isPending}>
                  <Check className="h-3.5 w-3.5" />
                  Approve ({count})
                </PrimaryButton>
                <GhostButton onClick={() => setPendingAction("reject")} disabled={bulk.isPending}>
                  <X className="h-3.5 w-3.5" />
                  Reject ({count})
                </GhostButton>
              </PermissionGate>
              <PermissionGate appId="supply_ordering" action="archive">
                <GhostButton onClick={() => runBulk("archive")} disabled={bulk.isPending}>
                  <Archive className="h-3.5 w-3.5" />
                  Archive ({count})
                </GhostButton>
              </PermissionGate>
              <PermissionGate appId="supply_ordering" action="delete">
                <button
                  onClick={() => setPendingAction("delete")}
                  disabled={bulk.isPending}
                  className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/40 px-3 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Delete ({count})
                </button>
              </PermissionGate>
            </>
          )}
          <PermissionGate appId="supply_ordering" action="create">
            <PrimaryButton onClick={() => router.push("/supply/requests/new")}>
              <Plus className="h-3.5 w-3.5" />
              New Request
            </PrimaryButton>
          </PermissionGate>
        </div>
      }
      filters={
        <>
          <FilterInput
            placeholder="Number, product, vendor or code…"
            value={filters.q}
            onChange={(e) => updateFilters({ q: e.target.value })}
            aria-label="Search"
          />
          {view === "list" && (
            <FilterSelect
              value={filters.state}
              onChange={(e) => updateFilters({ state: e.target.value as "" | ItemRequestState })}
              aria-label="Status"
            >
              <option value="">Every status</option>
              {ITEM_REQUEST_STATES.map((s) => (
                <option key={s} value={s}>
                  {ITEM_REQUEST_STATE_LABELS[s]}
                </option>
              ))}
            </FilterSelect>
          )}
          <FilterCheck
            label="Mine"
            checked={mineOn}
            onChange={(checked) =>
              updateFilters({ mine: checked === mineByDefault ? "" : checked ? "true" : "false" })
            }
          />
          <FilterSelect
            value={filters.active}
            onChange={(e) => updateFilters({ active: e.target.value as ActiveFilter })}
            aria-label="Live / archived"
          >
            <option value="true">Live</option>
            <option value="false">Archived</option>
            <option value="all">Live and archived</option>
          </FilterSelect>
          <div role="tablist" aria-label="View" className="ml-auto flex rounded-md border border-border">
            <button
              role="tab"
              aria-selected={view === "list"}
              onClick={() => setFilters({ view: "list", page: 1 })}
              className={cn(
                "flex h-7 items-center gap-1 px-2 text-xs",
                view === "list" ? "bg-muted text-foreground" : "text-muted-foreground",
              )}
            >
              <ListIcon className="h-3.5 w-3.5" /> List
            </button>
            <button
              role="tab"
              aria-selected={view === "board"}
              onClick={() => setFilters({ view: "board", state: "", page: 1 })}
              className={cn(
                "flex h-7 items-center gap-1 px-2 text-xs",
                view === "board" ? "bg-muted text-foreground" : "text-muted-foreground",
              )}
            >
              <LayoutGrid className="h-3.5 w-3.5" /> Board
            </button>
          </div>
          {isFiltered && (
            <button
              onClick={() => {
                // Every filter back to its default, but not the view: the
                // hook's reset() drops `view` too, and the default is the list,
                // so Clear on the board used to land on the list.
                updateFilters({ q: "", state: "", mine: "", active: "true" });
              }}
              className="text-xs text-muted-foreground hover:text-foreground"
            >
              Clear
            </button>
          )}
        </>
      }
      footer={
        view === "list" ? (
          <ListFooter
            params={{ ...baseParams, state: filters.state ? [filters.state] : undefined, page: filters.page, size }}
            size={size}
            onPage={(next) => {
              setFilters({ page: next });
              resetSelection();
            }}
            onSize={(next) => {
              setSize(next);
              setFilters({ page: 1 });
              resetSelection();
            }}
          />
        ) : undefined
      }
    >
      {notice && (
        <div
          role="status"
          className="m-3 flex items-start justify-between gap-3 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs text-foreground"
        >
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} aria-label="Dismiss" className="text-muted-foreground">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
      {(bulk.error || rfq.error || (approveOne.error && !short)) && (
        <div className="m-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {messageFor(bulk.error ?? rfq.error ?? (short ? null : approveOne.error))}
        </div>
      )}

      {view === "list" ? (
        <ListView
          params={{ ...baseParams, state: filters.state ? [filters.state] : undefined, page: filters.page, size }}
          selected={selected}
          onToggle={toggleOne}
          onToggleAll={(ids, all) => setSelected(all ? new Set(ids) : new Set())}
          formatDate={formatDate}
          money={money}
        />
      ) : (
        <BoardView
          baseParams={baseParams}
          selected={selected}
          onToggle={toggleOne}
          actions={cardActions}
          formatDate={formatDate}
          money={money}
        />
      )}

      <StockShortDialog
        items={short?.items ?? []}
        canOrder={short?.canOrder ?? false}
        pending={
          approveOne.isPending
            ? (approveOne.variables?.rest ?? null)
            : bulk.isPending
              ? (bulk.variables?.rest ?? null)
              : null
        }
        error={
          short && approveOne.isError && !stockShortFrom(approveOne.error)
            ? messageFor(approveOne.error)
            : null
        }
        onChoose={(rest) => {
          if (!short) return;
          if (short.request) approveOne.mutate({ request: short.request, rest });
          else bulk.mutate({ action: "approve", ids: short.ids, rest });
        }}
        onCancel={() => {
          setShort(null);
          approveOne.reset();
        }}
      />

      <Modal
        open={pendingAction === "reject"}
        onClose={() => setPendingAction(null)}
        title={`Reject ${count} request${count === 1 ? "" : "s"}`}
      >
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Each requester sees it on their request&apos;s Audit Trail. One reason goes to all of them.
          </p>
          <ErpTextarea
            aria-label="Reason"
            placeholder="Why (optional)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
          />
          <div className="flex justify-end gap-2">
            <GhostButton onClick={() => setPendingAction(null)} disabled={bulk.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton onClick={() => runBulk("reject")} disabled={bulk.isPending}>
              {bulk.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Reject
            </PrimaryButton>
          </div>
        </div>
      </Modal>

      <Modal
        open={rejecting !== null}
        onClose={() => setRejecting(null)}
        title={`Reject ${rejecting?.name ?? "request"}`}
      >
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            The requester sees it on the request&apos;s Audit Trail, with the reason if you give one.
          </p>
          <ErpTextarea
            aria-label="Reason"
            placeholder="Why (optional)"
            value={cardReason}
            onChange={(e) => setCardReason(e.target.value)}
            rows={3}
          />
          {rejectOne.error && (
            <p className="text-xs text-destructive">{messageFor(rejectOne.error)}</p>
          )}
          <div className="flex justify-end gap-2">
            <GhostButton onClick={() => setRejecting(null)} disabled={rejectOne.isPending}>
              Cancel
            </GhostButton>
            <PrimaryButton
              onClick={() => rejecting && rejectOne.mutate({ request: rejecting, why: cardReason.trim() })}
              disabled={rejectOne.isPending}
            >
              {rejectOne.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              Reject request
            </PrimaryButton>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={pendingAction === "delete"}
        title="Delete item requests"
        message={`Delete ${count === 1 ? "this request" : `these ${count} requests`}? Requests already on a purchase order are skipped. Archiving hides a request without deleting it.`}
        confirmLabel="Delete"
        pending={bulk.isPending}
        error={bulk.error}
        onCancel={() => setPendingAction(null)}
        onConfirm={() => runBulk("delete")}
      />
    </ListPage>
  );
}

// ── List view ─────────────────────────────────────────────────────────────────

type RowProps = {
  formatDate: (iso: string) => string;
  money: (value: string) => string;
};

function ListView({
  params,
  selected,
  onToggle,
  onToggleAll,
  formatDate,
  money,
}: RowProps & {
  params: ItemRequestListParams;
  selected: Set<string>;
  onToggle: (id: string) => void;
  onToggleAll: (ids: string[], all: boolean) => void;
}) {
  const { data: page, isLoading, isError } = useQuery({
    queryKey: queryKeys.supplyOrdering.list(params),
    queryFn: () => fetchItemRequests(params),
  });
  const rows = page?.items ?? [];
  const allSelected = rows.length > 0 && rows.every((r) => selected.has(r.id));

  if (isLoading) return <div className="p-6 text-sm text-muted-foreground">Loading requests…</div>;
  if (isError) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load item requests.
      </div>
    );
  }
  if (rows.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
        <ClipboardList className="h-6 w-6 text-muted-foreground" />
        <p className="text-sm text-muted-foreground">No item requests match these filters.</p>
      </div>
    );
  }

  return (
    <ListTable
      head={
        <>
          <Th className="w-8">
            <input
              type="checkbox"
              aria-label="Select all"
              checked={allSelected}
              onChange={() => onToggleAll(rows.map((r) => r.id), !allSelected)}
            />
          </Th>
          <Th>Request</Th>
          <Th>Product</Th>
          <Th align="right">Qty</Th>
          <Th align="right">Unit Price</Th>
          <Th align="right">Total</Th>
          <Th>Vendor</Th>
          <Th>Needed</Th>
          <Th>Requester</Th>
          <Th>Status</Th>
          <Th>PO</Th>
        </>
      }
    >
      {rows.map((r) => (
        <Tr key={r.id} highlight={selected.has(r.id)}>
          <Td>
            <input
              type="checkbox"
              aria-label={`Select ${r.name}`}
              checked={selected.has(r.id)}
              onChange={() => onToggle(r.id)}
            />
          </Td>
          <Td>
            <Link href={`/supply/requests/${r.id}`} className="font-mono text-xs text-primary hover:underline">
              {r.name}
            </Link>
          </Td>
          <Td>
            <span className="block max-w-[22rem] truncate" title={r.product_name}>
              {r.product_name}
            </span>
            {r.product_code && (
              <span className="font-mono text-[11px] text-muted-foreground">{r.product_code}</span>
            )}
          </Td>
          <Td align="right">{formatQuantity(r.quantity)}</Td>
          <Td align="right">{money(r.unit_price)}</Td>
          <Td align="right">{money(r.calculated_total)}</Td>
          <Td>{r.vendor_name ?? "—"}</Td>
          <Td>
            <span className="text-xs text-muted-foreground">{formatDate(r.date_needed)}</span>
          </Td>
          <Td>
            <span className="text-xs text-muted-foreground">{r.requester_name ?? "—"}</span>
          </Td>
          <Td>
            <StatusPill tone={ITEM_REQUEST_STATE_TONES[r.state]}>{r.state_label}</StatusPill>
          </Td>
          <Td>
            {r.purchase_order_id ? (
              <Link
                href={`/purchase/orders/${r.purchase_order_id}`}
                className="font-mono text-xs text-primary hover:underline"
                title="Open the purchase order"
              >
                {r.purchase_order_name ?? "PO"}
              </Link>
            ) : (
              <span className="text-xs text-muted-foreground">—</span>
            )}
          </Td>
        </Tr>
      ))}
    </ListTable>
  );
}

function ListFooter({
  params,
  size,
  onPage,
  onSize,
}: {
  params: ItemRequestListParams;
  size: number;
  onPage: (page: number) => void;
  onSize: (size: number) => void;
}) {
  const { data: page, isFetching } = useQuery({
    queryKey: queryKeys.supplyOrdering.list(params),
    queryFn: () => fetchItemRequests(params),
  });
  if (!page) return null;
  return (
    <Pager
      page={params.page ?? 1}
      pages={page.pages}
      size={size}
      total={page.total}
      busy={isFetching}
      onPage={onPage}
      sizes={PAGE_SIZES}
      onSize={onSize}
      noun="requests"
    />
  );
}

// ── Board view ────────────────────────────────────────────────────────────────

type CardActions = {
  onApprove: (request: ItemRequest) => void;
  onReject: (request: ItemRequest) => void;
  busy: boolean;
};

function BoardView({
  baseParams,
  selected,
  onToggle,
  actions,
  formatDate,
  money,
}: RowProps & {
  baseParams: Omit<ItemRequestListParams, "state" | "page" | "size">;
  selected: Set<string>;
  onToggle: (id: string) => void;
  actions: CardActions;
}) {
  const { data: counts } = useQuery({
    queryKey: queryKeys.supplyOrdering.counts(baseParams),
    queryFn: () => fetchItemRequestCounts(baseParams),
  });
  return (
    <div className="flex h-full min-w-max gap-3 p-3">
      {ITEM_REQUEST_STATES.map((state) => (
        <BoardColumn
          key={state}
          state={state}
          total={counts?.counts[state]}
          baseParams={baseParams}
          selected={selected}
          onToggle={onToggle}
          actions={actions}
          formatDate={formatDate}
          money={money}
        />
      ))}
    </div>
  );
}

function BoardColumn({
  state,
  total,
  baseParams,
  selected,
  onToggle,
  actions,
  formatDate,
  money,
}: RowProps & {
  state: ItemRequestState;
  total: number | undefined;
  baseParams: Omit<ItemRequestListParams, "state" | "page" | "size">;
  selected: Set<string>;
  onToggle: (id: string) => void;
  actions: CardActions;
}) {
  // Paginated by growing the page: "Show 20 more" fetches the first N+20 as
  // one page, so the column stays one query and the cards keep their order.
  const [shown, setShown] = useState(BOARD_PAGE);
  const params: ItemRequestListParams = { ...baseParams, state: [state], page: 1, size: shown };
  const { data: page, isLoading, isFetching } = useQuery({
    queryKey: queryKeys.supplyOrdering.list(params),
    queryFn: () => fetchItemRequests(params),
  });
  const rows = page?.items ?? [];
  const remaining = (page?.total ?? total ?? 0) - rows.length;

  return (
    <section
      aria-label={ITEM_REQUEST_STATE_LABELS[state]}
      className="flex w-72 shrink-0 flex-col rounded-md border border-border bg-muted/30"
    >
      <header className="flex items-center justify-between border-b border-border px-3 py-2">
        <h2 className="text-xs font-semibold text-foreground">{ITEM_REQUEST_STATE_LABELS[state]}</h2>
        <span className="rounded-full bg-muted px-2 text-[11px] text-muted-foreground">
          {total ?? page?.total ?? "…"}
        </span>
      </header>
      <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-auto p-2">
        {isLoading ? (
          <p className="p-2 text-xs text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="p-2 text-xs text-muted-foreground">None</p>
        ) : (
          rows.map((r) => (
            <RequestCard
              key={r.id}
              request={r}
              selected={selected.has(r.id)}
              onToggle={() => onToggle(r.id)}
              actions={actions}
              formatDate={formatDate}
              money={money}
            />
          ))
        )}
        {remaining > 0 && (
          <button
            onClick={() => setShown((n) => n + BOARD_PAGE)}
            disabled={isFetching}
            className="mt-1 rounded-md border border-border bg-card px-2 py-1 text-xs text-muted-foreground hover:text-foreground disabled:opacity-60"
          >
            Show {Math.min(BOARD_PAGE, remaining)} more
          </button>
        )}
      </div>
    </section>
  );
}

function RequestCard({
  request,
  selected,
  onToggle,
  actions,
  formatDate,
  money,
}: RowProps & {
  request: ItemRequest;
  selected: boolean;
  onToggle: () => void;
  actions: CardActions;
}) {
  // Odoo's card said who approved or rejected it. Read from the state, not the
  // stored ids alone, so a request rejected after approval names the rejecter.
  const decidedBy =
    request.state === "rejected"
      ? request.rejected_by_name && `Rejected by ${request.rejected_by_name}`
      : request.state !== "submitted" && request.approved_by_name
        ? `Approved by ${request.approved_by_name}`
        : null;
  // The whole card opens the request: the IR link's ::after covers it, and the
  // checkbox and the Approve / Reject buttons sit above that layer.
  return (
    <article
      className={cn(
        "relative rounded-md border bg-card p-2.5 text-xs shadow-sm transition-colors hover:border-primary/60",
        selected ? "border-primary" : "border-border",
      )}
    >
      <div className="flex items-start gap-2">
        <input
          type="checkbox"
          aria-label={`Select ${request.name}`}
          checked={selected}
          onChange={onToggle}
          className="relative z-10 mt-0.5"
        />
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <Link
              href={`/supply/requests/${request.id}`}
              className="font-mono text-primary hover:underline after:absolute after:inset-0 after:rounded-md after:content-[''] focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-primary"
            >
              {request.name}
            </Link>
            <span className="text-muted-foreground">{formatDate(request.date_needed)}</span>
          </div>
          <p className="mt-1 truncate font-medium text-foreground" title={request.product_name}>
            {request.product_name}
          </p>
          <p className="text-muted-foreground">
            {formatQuantity(request.quantity)} × {money(request.unit_price)} · {request.vendor_name ?? "—"}
          </p>
          <p className="mt-1 flex items-center justify-between gap-2 text-muted-foreground">
            <span>{request.requester_name ?? "—"}</span>
            {/* The order it is bought on, else the issue holding it in stock. */}
            {(request.purchase_order_name ?? request.issue_picking_name) && (
              <span className="font-mono">
                {request.purchase_order_name ?? request.issue_picking_name}
              </span>
            )}
          </p>
          {decidedBy && <p className="mt-0.5 italic text-muted-foreground">{decidedBy}</p>}
          {(request.can_approve || request.can_reject) && (
            <div className="relative z-10 mt-2 flex gap-1.5">
              {request.can_approve && (
                <button
                  type="button"
                  onClick={() => actions.onApprove(request)}
                  disabled={actions.busy}
                  aria-label={`Approve ${request.name}`}
                  className="flex h-6 items-center gap-1 rounded border border-emerald-600/40 px-2 text-[11px] font-medium text-emerald-700 hover:bg-emerald-50 disabled:opacity-60 dark:text-emerald-400 dark:hover:bg-emerald-950/40"
                >
                  <Check className="h-3 w-3" />
                  Approve
                </button>
              )}
              {request.can_reject && (
                <button
                  type="button"
                  onClick={() => actions.onReject(request)}
                  disabled={actions.busy}
                  aria-label={`Reject ${request.name}`}
                  className="flex h-6 items-center gap-1 rounded border border-destructive/40 px-2 text-[11px] font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60"
                >
                  <X className="h-3 w-3" />
                  Reject
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </article>
  );
}
