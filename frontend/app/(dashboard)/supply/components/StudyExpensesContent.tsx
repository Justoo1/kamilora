"use client";

/**
 * Study expenses — every study with live item requests, biggest spend first.
 *
 * Odoo put sixteen computed fields on the study form and summed purchase lines
 * in every state. Here only a confirmed order is spend ("Ordered"); an RFQ is
 * "Committed" and a request not yet ordered is "Requested", so a study
 * director sees what is certain apart from what is pending.
 */

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import {
  FilterInput,
  ListPage,
  ListTable,
  Pager,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formatCurrency } from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { useSettings } from "@/context/settings-context";
import { useUrlFilters } from "@/lib/use-url-filters";
import { fetchStudyExpenses } from "@/lib/supply-ordering";

const PAGE_SIZES = [25, 50, 100];
const CRUMBS = [{ label: "Supply Ordering", href: "/supply/requests?view=board" }];
const FILTER_DEFAULTS = { q: "", page: 1 };

export function StudyExpensesContent() {
  const { decimalAccuracy, defaultCurrency } = useSettings();
  const { filters, setFilters, reset } = useUrlFilters(FILTER_DEFAULTS);
  const [size, setSize] = useState(PAGE_SIZES[0]);
  const params = { q: filters.q || undefined, page: filters.page, size };

  const { data: page, isLoading, isError, isFetching } = useQuery({
    queryKey: queryKeys.supplyOrdering.studyExpenses(params),
    queryFn: () => fetchStudyExpenses(params),
  });
  const rows = page?.items ?? [];
  // Shown only once some study has taken something off the shelf.
  const anyFromStock = rows.some((s) => Number(s.from_stock ?? 0) > 0);
  const money = (value: string) => formatCurrency(value, defaultCurrency, decimalAccuracy);

  return (
    <ListPage
      title="Study Expenses"
      crumbs={CRUMBS}
      scrollKey={filters.page}
      filters={
        <>
          <FilterInput
            placeholder="Study number or title…"
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value, page: 1 })}
            aria-label="Search"
          />
          {filters.q !== "" && (
            <button onClick={() => reset()} className="text-xs text-muted-foreground hover:text-foreground">
              Clear
            </button>
          )}
        </>
      }
      footer={
        !isLoading &&
        page && (
          <Pager
            page={filters.page}
            pages={page.pages}
            size={size}
            total={page.total}
            busy={isFetching}
            onPage={(next) => setFilters({ page: next })}
            sizes={PAGE_SIZES}
            onSize={(next) => {
              setSize(next);
              setFilters({ page: 1 });
            }}
            noun="studies"
          />
        )
      }
    >
      {isLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading study expenses…</div>
      ) : isError ? (
        <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
          Could not load study expenses.
        </div>
      ) : rows.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 py-16 text-center">
          <FlaskConical className="h-6 w-6 text-muted-foreground" />
          <p className="text-sm text-muted-foreground">
            {filters.q ? "No study matches." : "No item request names a study yet."}
          </p>
        </div>
      ) : (
        <ListTable
          head={
            <>
              <Th>Study</Th>
              <Th>Title</Th>
              <Th align="right">Requests</Th>
              <Th align="right" title="Not yet on any order">Requested</Th>
              <Th align="right" title="On an RFQ, not yet confirmed">Committed</Th>
              <Th align="right" title="On a confirmed purchase order">Ordered</Th>
              <Th align="right" title="Posted vendor bills">Invoiced</Th>
              <Th align="right" title="Ordered minus invoiced">Variance</Th>
              {anyFromStock && (
                <Th align="right" title="Taken off the shelf instead of bought">
                  From stock
                </Th>
              )}
            </>
          }
        >
          {rows.map((s) => (
            <Tr key={s.study_id}>
              <Td>
                <Link href={`/supply/studies/${s.study_id}`} className="font-mono text-xs text-primary hover:underline">
                  {s.study_number ?? "(no number)"}
                </Link>
              </Td>
              <Td>
                <span className="block max-w-[26rem] truncate" title={s.study_title}>
                  {s.study_title}
                </span>
                {s.study_state && (
                  <StatusPill tone="neutral">{s.study_state.replace(/_/g, " ")}</StatusPill>
                )}
              </Td>
              <Td align="right">{s.request_count}</Td>
              <Td align="right">
                <span className="text-muted-foreground">{money(s.requested)}</span>
              </Td>
              <Td align="right">{money(s.committed)}</Td>
              <Td align="right">
                <span className="font-medium">{money(s.ordered)}</span>
              </Td>
              <Td align="right">{money(s.invoiced)}</Td>
              <Td align="right">{money(s.variance)}</Td>
              {anyFromStock && <Td align="right">{money(s.from_stock)}</Td>}
            </Tr>
          ))}
        </ListTable>
      )}
    </ListPage>
  );
}
