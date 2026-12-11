"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Target, ThumbsDown, Trash2, X } from "lucide-react";

import { EmptyState, FilterBar, FilterSelect, ListTable, Pager, Td, Th, Tr } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { MarkLostDialog } from "@/app/(dashboard)/sales/components/MarkLostDialog";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import {
  CRM_STATE_COLORS,
  CRM_STATE_LABELS,
  bulkDeleteOpportunities,
  bulkMarkOpportunitiesLost,
  fetchOpportunities,
  fetchStages,
  formatDate,
  money,
  percent,
  userLabel,
  type CrmMarkLostPayload,
  type CrmOpportunityState,
  type CrmSort,
  type FetchOpportunitiesParams,
} from "@/lib/crm";
import { cn } from "@/lib/utils";
import { Stars } from "./Stars";

const PAGE_SIZE = 25;

type StatusFilter = "open" | "won" | "lost" | "all";
const STATUS_STATES: Record<StatusFilter, CrmOpportunityState[] | undefined> = {
  open: ["open"],
  won: ["won"],
  lost: ["lost"],
  all: undefined,
};

function messageFor(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

/**
 * The pipeline's List view — Odoo's lead list, inside the My Pipeline page
 * (decision 37: one page, two views). The page owns the search box and the
 * Mine/All scope and passes them down; this owns what only a list needs:
 * status, stage and sort filters, paging, and bulk Mark lost / Delete.
 */
export function OpportunitiesList({ search, mine }: { search: string; mine: boolean }) {
  const router = useRouter();
  const qc = useQueryClient();
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const currency = defaultCurrency || "USD";

  const [status, setStatus] = useState<StatusFilter>("open");
  const [stageId, setStageId] = useState("");
  const [sort, setSort] = useState<CrmSort>("newest");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string[]>([]);
  const [markingLost, setMarkingLost] = useState(false);
  const [confirmingDelete, setConfirmingDelete] = useState(false);

  // A new search or scope from the page starts over at page 1, as this view's
  // own filters do — React's reset-on-prop-change pattern, no effect needed.
  const scopeKey = `${search}\u0000${mine}`;
  const [lastScope, setLastScope] = useState(scopeKey);
  if (lastScope !== scopeKey) {
    setLastScope(scopeKey);
    setPage(1);
  }

  const params: FetchOpportunitiesParams = {
    state: STATUS_STATES[status],
    stage_id: stageId || undefined,
    search: search || undefined,
    sort,
    page,
    size: PAGE_SIZE,
    ...(mine ? { mine: true } : {}),
  };

  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.crm.opportunities(params),
    queryFn: () => fetchOpportunities(params),
    placeholderData: (prev) => prev,
  });
  const { data: stages = [] } = useQuery({
    queryKey: queryKeys.crm.stages(),
    queryFn: () => fetchStages(),
    staleTime: 5 * 60 * 1000,
  });

  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo?.({ top: 0 });
  }, [page]);

  const rows = data?.items ?? [];
  const invalidate = () => qc.invalidateQueries({ queryKey: queryKeys.crm.all() });

  const markLost = useMutation({
    mutationFn: (payload: CrmMarkLostPayload) => bulkMarkOpportunitiesLost(selected, payload),
    onSuccess: () => {
      invalidate();
      setMarkingLost(false);
      setSelected([]);
    },
  });
  const remove = useMutation({
    mutationFn: () => bulkDeleteOpportunities(selected),
    onSuccess: () => {
      invalidate();
      setConfirmingDelete(false);
      setSelected([]);
    },
  });

  const allOnPage = rows.length > 0 && rows.every((r) => selected.includes(r.id));
  const toggleAll = () =>
    setSelected(allOnPage ? selected.filter((id) => !rows.some((r) => r.id === id)) : [...new Set([...selected, ...rows.map((r) => r.id)])]);
  const toggleOne = (id: string) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  const selectedAllOpen = selected.every((id) => rows.find((r) => r.id === id)?.state === "open");

  const reset = <T,>(setter: (v: T) => void) => (v: T) => {
    setter(v);
    setPage(1);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <FilterBar>
        <FilterSelect aria-label="Status" value={status} onChange={(e) => reset(setStatus)(e.target.value as StatusFilter)}>
          <option value="open">Open</option>
          <option value="won">Won</option>
          <option value="lost">Lost</option>
          <option value="all">All</option>
        </FilterSelect>
        <FilterSelect aria-label="Stage" value={stageId} onChange={(e) => reset(setStageId)(e.target.value)}>
          <option value="">Any stage</option>
          {stages.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
        </FilterSelect>
        <FilterSelect aria-label="Sort" value={sort} onChange={(e) => reset(setSort)(e.target.value as CrmSort)}>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="revenue">Expected revenue</option>
          <option value="closing">Expected closing</option>
          <option value="priority">Priority</option>
          <option value="name">Name</option>
        </FilterSelect>
        {selected.length > 0 && (
          <div className="ml-auto flex flex-wrap items-center gap-2 text-xs">
            <span className="font-medium text-foreground">{selected.length} selected</span>
            <button
              type="button"
              disabled={!selectedAllOpen}
              title={selectedAllOpen ? undefined : "Only open opportunities can be marked lost"}
              onClick={() => setMarkingLost(true)}
              className="flex h-8 items-center gap-1.5 rounded-md border border-border bg-card px-3 font-medium text-foreground hover:bg-muted/50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <ThumbsDown className="size-3.5" />
              Mark lost ({selected.length})
            </button>
            <PermissionGate appId="crm" action="delete">
              <button
                type="button"
                onClick={() => setConfirmingDelete(true)}
                className="flex h-8 items-center gap-1.5 rounded-md border border-destructive/30 bg-card px-3 font-medium text-destructive hover:bg-destructive/5"
              >
                <Trash2 className="size-3.5" />
                Delete ({selected.length})
              </button>
            </PermissionGate>
            <button type="button" onClick={() => setSelected([])} className="flex items-center gap-1 text-muted-foreground hover:text-foreground">
              <X className="size-3.5" />
              Clear
            </button>
          </div>
        )}
      </FilterBar>

      <div ref={body} className="relative min-h-0 flex-1 overflow-auto bg-card">
        {error ? (
          <div className="m-4 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {messageFor(error)}
          </div>
        ) : isLoading && !data ? (
          <p className="p-6 text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <EmptyState
            icon={<Target className="size-10 text-primary/20" />}
            title={search ? `No opportunities match "${search}"` : "No opportunities here."}
            hint={status === "open" && !search ? "New ones start on the board, or with New Opportunity." : undefined}
          />
        ) : (
          // The head is a fragment: the kit supplies the <tr>, and a second one
          // inside it is what set the cells adrift from their headings (Q6).
          <ListTable
            minWidth="min-w-[960px]"
            head={
              <>
                <Th className="w-8">
                  <input type="checkbox" aria-label="Select all on page" checked={allOnPage} onChange={toggleAll} className="size-3.5 accent-primary" />
                </Th>
                <Th>Opportunity</Th>
                <Th>Customer</Th>
                <Th>Stage</Th>
                <Th align="right">Expected</Th>
                <Th align="right" title="Probability of closing">Prob.</Th>
                <Th>Salesperson</Th>
                <Th>Closing</Th>
                <Th>Priority</Th>
              </>
            }
          >
            {rows.map((o) => (
              <Tr key={o.id} onClick={() => router.push(`/crm/opportunities/${o.id}`)} highlight={selected.includes(o.id)}>
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`Select ${o.name}`}
                    checked={selected.includes(o.id)}
                    onChange={() => toggleOne(o.id)}
                    onClick={(e) => e.stopPropagation()}
                    className="size-3.5 accent-primary"
                  />
                </Td>
                <Td>
                  <div className="flex flex-col">
                    <span className="font-medium text-foreground">{o.name}</span>
                    {o.state !== "open" && (
                      <span className="mt-0.5 flex items-center gap-1.5">
                        <span className={cn("rounded-full px-2 py-px text-[10px] font-medium", CRM_STATE_COLORS[o.state])}>
                          {CRM_STATE_LABELS[o.state]}
                        </span>
                        {o.lost_reason_name && <span className="text-[11px] text-muted-foreground">{o.lost_reason_name}</span>}
                      </span>
                    )}
                  </div>
                </Td>
                <Td>{o.partner?.name ?? <span className="text-muted-foreground/60">—</span>}</Td>
                <Td className="whitespace-nowrap">{o.stage.name}</Td>
                <Td align="right" className="whitespace-nowrap font-mono tabular-nums">{money(o.expected_revenue, currency, decimalAccuracy)}</Td>
                <Td align="right" className="whitespace-nowrap tabular-nums">{percent(o.probability)}</Td>
                <Td className="whitespace-nowrap">{userLabel(o.salesperson)}</Td>
                <Td className="whitespace-nowrap">{formatDate(o.expected_close_on)}</Td>
                <Td><Stars value={o.priority} /></Td>
              </Tr>
            ))}
          </ListTable>
        )}
      </div>

      {data && (
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-border bg-card px-4 py-2.5">
          <Pager page={data.page} pages={data.pages} size={data.size} total={data.total} onPage={setPage} busy={isLoading} noun="opportunities" />
        </div>
      )}

      <MarkLostDialog
        open={markingLost}
        title={`Mark ${selected.length} opportunit${selected.length === 1 ? "y" : "ies"} lost`}
        message="The same reason goes on every selected opportunity, and each one's history gets the note."
        pending={markLost.isPending}
        error={markLost.error}
        onConfirm={(payload) => markLost.mutate(payload)}
        onCancel={() => {
          setMarkingLost(false);
          markLost.reset();
        }}
      />
      <ConfirmDialog
        open={confirmingDelete}
        title="Delete opportunities"
        message={`Delete ${selected.length} opportunit${selected.length === 1 ? "y" : "ies"}? Their history goes with them; a lost deal is better marked lost than deleted.`}
        confirmLabel="Delete"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onCancel={() => {
          setConfirmingDelete(false);
          remove.reset();
        }}
        onConfirm={() => remove.mutate()}
      />
    </div>
  );
}
