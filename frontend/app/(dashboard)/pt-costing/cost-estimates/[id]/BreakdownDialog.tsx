"use client";

import { useQuery } from "@tanstack/react-query";
import { Modal } from "@/components/shared/Modal";
import { ListTable, Td, Th, Tr } from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import { COST_KIND_LABELS, fetchBreakdown } from "@/lib/pt-costing";

function money(v: string | number) {
  return Number(v).toFixed(2);
}

export function BreakdownDialog({
  estimateId,
  open,
  onClose,
}: {
  estimateId: string;
  open: boolean;
  onClose: () => void;
}) {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.ptCosting.estimates.breakdown(estimateId),
    queryFn: () => fetchBreakdown(estimateId),
    enabled: open,
  });

  return (
    <Modal open={open} onClose={onClose} title="Cost Breakdown" maxWidth="max-w-lg">
      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : error ? (
        <p className="text-sm text-destructive">Could not load the breakdown.</p>
      ) : !data ? null : (
        <div className="space-y-6">
          <div className="space-y-1 text-sm">
            <Row label="Directs" value={data.analytic_data.total_directs} currency={data.currency} />
            <Row label="Labour" value={data.analytic_data.total_labour} currency={data.currency} />
            <Row label="Sub total" value={data.analytic_data.sub_total} currency={data.currency} />
            <Row label="Margin" value={data.analytic_data.margin_value} currency={data.currency} />
            <Row label="Adjustment" value={data.analytic_data.adjustment} currency={data.currency} />
            <div className="border-t border-border pt-1">
              <Row
                label="Net total"
                value={data.analytic_data.net_total}
                currency={data.currency}
                emphasize
              />
            </div>
          </div>

          <div>
            <h3 className="mb-1 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Directs
            </h3>
            {data.directs.length === 0 ? (
              <p className="text-xs text-muted-foreground">No direct costs.</p>
            ) : (
              <ListTable
                head={
                  <>
                    <Th>Cost Kind</Th>
                    <Th align="right">Cost</Th>
                  </>
                }
              >
                {data.directs.map((row) => (
                  <Tr key={row.cost_kind}>
                    <Td>{COST_KIND_LABELS[row.cost_kind]}</Td>
                    <Td align="right" className="tabular-nums">
                      {data.currency} {money(row.cost)}
                    </Td>
                  </Tr>
                ))}
              </ListTable>
            )}
          </div>

          <div>
            <h3 className="mb-1 text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              Labour
            </h3>
            {data.labour.length === 0 ? (
              <p className="text-xs text-muted-foreground">No labour costs.</p>
            ) : (
              <ListTable
                head={
                  <>
                    <Th>Phase</Th>
                    <Th align="right">Cost</Th>
                  </>
                }
              >
                {data.labour.map((row) => (
                  <Tr key={row.phase_id}>
                    <Td>{row.phase_name}</Td>
                    <Td align="right" className="tabular-nums">
                      {data.currency} {money(row.cost)}
                    </Td>
                  </Tr>
                ))}
              </ListTable>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}

function Row({
  label,
  value,
  currency,
  emphasize,
}: {
  label: string;
  value: string;
  currency: string;
  emphasize?: boolean;
}) {
  return (
    <div className={`flex justify-between ${emphasize ? "text-base font-semibold" : ""}`}>
      <span className="text-muted-foreground">{label}</span>
      <span className="tabular-nums text-foreground">
        {currency} {money(value)}
      </span>
    </div>
  );
}
