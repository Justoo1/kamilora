"use client";

/**
 * "Cost Detail" tab — Pharmacokinetics estimates only. Four flat tables (no
 * sections, no sequence — `models.py`'s own comment on these four tables).
 * `profit_margin`/`pk` are header-level `CostEstimate` fields, so they stay
 * on the parent's own draft/Save flow (passed down as controlled values)
 * rather than auto-saving on blur like the line tables do.
 */

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Loader2, Trash2 } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { ErpInput } from "@/components/erp";
import { ListTable, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  addPkExpenseLine,
  addPkModelLine,
  addPkProductionLine,
  addPkSampleLine,
  deletePkExpenseLine,
  deletePkModelLine,
  deletePkProductionLine,
  deletePkSampleLine,
  fetchPkExpenses,
  fetchPkModels,
  fetchPkProductions,
  fetchPkSamples,
  updatePkExpenseLine,
  updatePkModelLine,
  updatePkProductionLine,
  updatePkSampleLine,
  type AnalyticTotals,
  type CostPkExpenseLine,
  type CostPkModelLine,
  type CostPkProductionLine,
  type CostPkSampleLine,
} from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function money(v: string | number | null | undefined) {
  return Number(v ?? 0).toFixed(2);
}

export function CostDetailTab({
  estimateId,
  currency,
  profitMargin,
  onProfitMarginChange,
  pk,
  onPkChange,
  modelLines,
  expenseLines,
  sampleLines,
  productionLines,
  totals,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  currency: string;
  profitMargin: string;
  onProfitMarginChange: (v: string) => void;
  pk: string;
  onPkChange: (v: string) => void;
  modelLines: CostPkModelLine[];
  expenseLines: CostPkExpenseLine[];
  sampleLines: CostPkSampleLine[];
  productionLines: CostPkProductionLine[];
  totals: AnalyticTotals;
  readOnly: boolean;
  onChanged: () => void;
}) {
  return (
    <div className="space-y-8 p-6">
      <ModelTable estimateId={estimateId} lines={modelLines} readOnly={readOnly} onChanged={onChanged} />
      <ExpenseTable estimateId={estimateId} lines={expenseLines} readOnly={readOnly} onChanged={onChanged} />
      <SampleTable estimateId={estimateId} lines={sampleLines} readOnly={readOnly} onChanged={onChanged} />
      <ProductionTable
        estimateId={estimateId}
        lines={productionLines}
        readOnly={readOnly}
        onChanged={onChanged}
      />

      <div className="ml-auto w-full max-w-xs border-t border-border pt-3 space-y-3">
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">
            Margin multiplier
          </label>
          <ErpInput
            value={profitMargin}
            disabled={readOnly}
            onChange={(e) => onProfitMarginChange(e.target.value)}
            inputMode="decimal"
            placeholder="e.g. 1.25"
          />
        </div>
        <div className="flex justify-between py-1 text-sm">
          <span className="text-muted-foreground">Study subtotal</span>
          <span className="tabular-nums text-foreground">
            {currency} {money(totals.study_subtotal)}
          </span>
        </div>
        <div>
          <label className="block text-xs font-medium text-muted-foreground mb-1">
            Bioanalytical Report
          </label>
          <ErpInput
            value={pk}
            disabled={readOnly}
            onChange={(e) => onPkChange(e.target.value)}
            inputMode="decimal"
          />
        </div>
        <div className="border-t border-border pt-1 flex justify-between text-base font-semibold">
          <span className="text-muted-foreground">Study Total Cost</span>
          <span className="tabular-nums text-foreground">
            {currency} {money(totals.study_total_cost)}
          </span>
        </div>
      </div>
    </div>
  );
}

// ── Model ────────────────────────────────────────────────────────────────────

function ModelTable({
  estimateId,
  lines,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  lines: CostPkModelLine[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const { data: models = [] } = useQuery({
    queryKey: queryKeys.ptCosting.pkModels(),
    queryFn: fetchPkModels,
    staleTime: 60_000,
  });
  const name = (id: string | null) => (id ? models.find((m) => m.id === id)?.name ?? "—" : "—");

  const [showAdd, setShowAdd] = useState(false);
  const [modelId, setModelId] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<CostPkModelLine | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, { cost: string; animals: string; spares: string }>>(
    {},
  );

  function rowDraft(line: CostPkModelLine) {
    return (
      draft[line.id] ?? {
        cost: String(line.cost_per_animal ?? ""),
        animals: String(line.num_animals ?? ""),
        spares: String(line.num_spares ?? ""),
      }
    );
  }

  const add = useMutation({
    mutationFn: () => addPkModelLine(estimateId, { model_id: modelId }),
    onSuccess: () => {
      onChanged();
      setShowAdd(false);
      setModelId("");
    },
    onError: (err) => setError(messageFor(err)),
  });
  const update = useMutation({
    mutationFn: ({
      id,
      cost_per_animal,
      num_animals,
      num_spares,
    }: {
      id: string;
      cost_per_animal?: string;
      num_animals?: number;
      num_spares?: number;
    }) => updatePkModelLine(estimateId, id, { cost_per_animal, num_animals, num_spares }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deletePkModelLine(estimateId, id),
    onSuccess: () => {
      onChanged();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function commit(line: CostPkModelLine) {
    const d = rowDraft(line);
    update.mutate({
      id: line.id,
      cost_per_animal: d.cost || undefined,
      num_animals: d.animals === "" ? undefined : Number(d.animals),
      num_spares: d.spares === "" ? undefined : Number(d.spares),
    });
  }

  const subtotal = lines.reduce((sum, l) => sum + Number(l.sub_total), 0);

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Model</h3>
        {!readOnly && (
          <button onClick={() => setShowAdd(true)} className="text-xs text-primary hover:underline">
            + Add row
          </button>
        )}
      </div>
      {error && (
        <div className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}
      {lines.length === 0 ? (
        <p className="text-xs text-muted-foreground">No model rows yet.</p>
      ) : (
        <ListTable
          head={
            <>
              <Th>Model</Th>
              <Th align="right">Cost / Animal</Th>
              <Th align="right"># Animals</Th>
              <Th align="right"># Spares</Th>
              <Th align="right">Sub Total</Th>
              {!readOnly && <Th />}
            </>
          }
        >
          {lines.map((line) => {
            const d = rowDraft(line);
            return (
              <Tr key={line.id}>
                <Td>{name(line.model_id)}</Td>
                <Td align="right">
                  <input
                    value={d.cost}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, cost: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="decimal"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right">
                  <input
                    value={d.animals}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, animals: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="numeric"
                    className="w-16 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right">
                  <input
                    value={d.spares}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, spares: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="numeric"
                    className="w-16 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.sub_total)}
                </Td>
                {!readOnly && (
                  <Td align="right">
                    <button
                      onClick={() => setDeleteTarget(line)}
                      className="text-xs text-destructive hover:underline"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </Td>
                )}
              </Tr>
            );
          })}
          <Tr className="bg-muted/30 font-medium">
            <Td colSpan={4}>Subtotal</Td>
            <Td align="right" className="tabular-nums">
              {money(subtotal)}
            </Td>
            {!readOnly && <Td />}
          </Tr>
        </ListTable>
      )}

      <Modal open={showAdd} onClose={() => setShowAdd(false)} title="Add model row">
        <div className="flex flex-col gap-3">
          <select
            value={modelId}
            onChange={(e) => setModelId(e.target.value)}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="">Select a model…</option>
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAdd(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => modelId && add.mutate()}
              disabled={!modelId || add.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {add.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete row"
        message="Remove this row? This cannot be undone."
        pending={remove.isPending}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </section>
  );
}

// ── Expense ──────────────────────────────────────────────────────────────────

function ExpenseTable({
  estimateId,
  lines,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  lines: CostPkExpenseLine[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const { data: expenses = [] } = useQuery({
    queryKey: queryKeys.ptCosting.pkExpenses(),
    queryFn: fetchPkExpenses,
    staleTime: 60_000,
  });
  const name = (id: string) => expenses.find((e) => e.id === id)?.name ?? "—";

  const [showAdd, setShowAdd] = useState(false);
  const [expenseId, setExpenseId] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<CostPkExpenseLine | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, { unitCost: string; units: string }>>({});

  function rowDraft(line: CostPkExpenseLine) {
    return (
      draft[line.id] ?? {
        unitCost: String(line.unit_cost ?? ""),
        units: String(line.units ?? ""),
      }
    );
  }

  const add = useMutation({
    mutationFn: () => addPkExpenseLine(estimateId, { expense_id: expenseId }),
    onSuccess: () => {
      onChanged();
      setShowAdd(false);
      setExpenseId("");
    },
    onError: (err) => setError(messageFor(err)),
  });
  const update = useMutation({
    mutationFn: ({ id, unit_cost, units }: { id: string; unit_cost?: string; units?: number }) =>
      updatePkExpenseLine(estimateId, id, { unit_cost, units }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deletePkExpenseLine(estimateId, id),
    onSuccess: () => {
      onChanged();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function commit(line: CostPkExpenseLine) {
    const d = rowDraft(line);
    update.mutate({
      id: line.id,
      unit_cost: d.unitCost || undefined,
      units: d.units === "" ? undefined : Number(d.units),
    });
  }

  const subtotal = lines.reduce((sum, l) => sum + Number(l.sub_total), 0);

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Expense</h3>
        {!readOnly && (
          <button onClick={() => setShowAdd(true)} className="text-xs text-primary hover:underline">
            + Add row
          </button>
        )}
      </div>
      {error && (
        <div className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}
      {lines.length === 0 ? (
        <p className="text-xs text-muted-foreground">No expense rows yet.</p>
      ) : (
        <ListTable
          head={
            <>
              <Th>Expense</Th>
              <Th align="right">Unit Cost</Th>
              <Th align="right">Units</Th>
              <Th align="right">Sub Total</Th>
              {!readOnly && <Th />}
            </>
          }
        >
          {lines.map((line) => {
            const d = rowDraft(line);
            return (
              <Tr key={line.id}>
                <Td>{name(line.expense_id)}</Td>
                <Td align="right">
                  <input
                    value={d.unitCost}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, unitCost: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="decimal"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right">
                  <input
                    value={d.units}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, units: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="numeric"
                    className="w-16 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.sub_total)}
                </Td>
                {!readOnly && (
                  <Td align="right">
                    <button
                      onClick={() => setDeleteTarget(line)}
                      className="text-xs text-destructive hover:underline"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </Td>
                )}
              </Tr>
            );
          })}
          <Tr className="bg-muted/30 font-medium">
            <Td colSpan={3}>Subtotal</Td>
            <Td align="right" className="tabular-nums">
              {money(subtotal)}
            </Td>
            {!readOnly && <Td />}
          </Tr>
        </ListTable>
      )}

      <Modal open={showAdd} onClose={() => setShowAdd(false)} title="Add expense row">
        <div className="flex flex-col gap-3">
          <select
            value={expenseId}
            onChange={(e) => setExpenseId(e.target.value)}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="">Select an expense…</option>
            {expenses.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAdd(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => expenseId && add.mutate()}
              disabled={!expenseId || add.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {add.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete row"
        message="Remove this row? This cannot be undone."
        pending={remove.isPending}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </section>
  );
}

// ── Sample ───────────────────────────────────────────────────────────────────

function SampleTable({
  estimateId,
  lines,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  lines: CostPkSampleLine[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const { data: samples = [] } = useQuery({
    queryKey: queryKeys.ptCosting.pkSamples(),
    queryFn: fetchPkSamples,
    staleTime: 60_000,
  });
  const name = (id: string) => samples.find((s) => s.id === id)?.name ?? "—";

  const [showAdd, setShowAdd] = useState(false);
  const [sampleId, setSampleId] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<CostPkSampleLine | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, { num: string; time: string }>>({});

  function rowDraft(line: CostPkSampleLine) {
    return (
      draft[line.id] ?? {
        num: String(line.num_samples ?? ""),
        time: String(line.time_per_sample ?? ""),
      }
    );
  }

  const add = useMutation({
    mutationFn: () => {
      const sample = samples.find((s) => s.id === sampleId);
      return addPkSampleLine(estimateId, {
        sample_id: sampleId,
        time_per_sample: sample?.time,
      });
    },
    onSuccess: () => {
      onChanged();
      setShowAdd(false);
      setSampleId("");
    },
    onError: (err) => setError(messageFor(err)),
  });
  const update = useMutation({
    mutationFn: ({
      id,
      num_samples,
      time_per_sample,
    }: {
      id: string;
      num_samples?: number;
      time_per_sample?: string;
    }) => updatePkSampleLine(estimateId, id, { num_samples, time_per_sample }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deletePkSampleLine(estimateId, id),
    onSuccess: () => {
      onChanged();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function commit(line: CostPkSampleLine) {
    const d = rowDraft(line);
    update.mutate({
      id: line.id,
      num_samples: d.num === "" ? undefined : Number(d.num),
      time_per_sample: d.time || undefined,
    });
  }

  const subtotal = lines.reduce((sum, l) => sum + Number(l.sub_total), 0);

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Sample</h3>
        {!readOnly && (
          <button onClick={() => setShowAdd(true)} className="text-xs text-primary hover:underline">
            + Add row
          </button>
        )}
      </div>
      {error && (
        <div className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}
      {lines.length === 0 ? (
        <p className="text-xs text-muted-foreground">No sample rows yet.</p>
      ) : (
        <ListTable
          head={
            <>
              <Th>Sample</Th>
              <Th align="right"># Samples</Th>
              <Th align="right">Time / Sample</Th>
              <Th align="right">Sample Subtotal</Th>
              <Th align="right">Sub Total</Th>
              {!readOnly && <Th />}
            </>
          }
        >
          {lines.map((line) => {
            const d = rowDraft(line);
            return (
              <Tr key={line.id}>
                <Td>{name(line.sample_id)}</Td>
                <Td align="right">
                  <input
                    value={d.num}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, num: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="numeric"
                    className="w-16 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right">
                  <input
                    value={d.time}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, time: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="decimal"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.subtotal_sample)}
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.sub_total)}
                </Td>
                {!readOnly && (
                  <Td align="right">
                    <button
                      onClick={() => setDeleteTarget(line)}
                      className="text-xs text-destructive hover:underline"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </Td>
                )}
              </Tr>
            );
          })}
          <Tr className="bg-muted/30 font-medium">
            <Td colSpan={4}>Subtotal</Td>
            <Td align="right" className="tabular-nums">
              {money(subtotal)}
            </Td>
            {!readOnly && <Td />}
          </Tr>
        </ListTable>
      )}

      <Modal open={showAdd} onClose={() => setShowAdd(false)} title="Add sample row">
        <div className="flex flex-col gap-3">
          <select
            value={sampleId}
            onChange={(e) => setSampleId(e.target.value)}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="">Select a sample…</option>
            {samples.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAdd(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => sampleId && add.mutate()}
              disabled={!sampleId || add.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {add.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete row"
        message="Remove this row? This cannot be undone."
        pending={remove.isPending}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </section>
  );
}

// ── Production ───────────────────────────────────────────────────────────────

function ProductionTable({
  estimateId,
  lines,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  lines: CostPkProductionLine[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const { data: productions = [] } = useQuery({
    queryKey: queryKeys.ptCosting.pkProductions(),
    queryFn: fetchPkProductions,
    staleTime: 60_000,
  });
  const name = (id: string | null) =>
    id ? productions.find((p) => p.id === id)?.name ?? "—" : "—";

  const [showAdd, setShowAdd] = useState(false);
  const [productionId, setProductionId] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<CostPkProductionLine | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, { hours: string; rate: string }>>({});

  function rowDraft(line: CostPkProductionLine) {
    return (
      draft[line.id] ?? {
        hours: String(line.est_hours ?? ""),
        rate: String(line.labor_rate ?? ""),
      }
    );
  }

  const add = useMutation({
    mutationFn: () => addPkProductionLine(estimateId, { production_id: productionId }),
    onSuccess: () => {
      onChanged();
      setShowAdd(false);
      setProductionId("");
    },
    onError: (err) => setError(messageFor(err)),
  });
  const update = useMutation({
    mutationFn: ({
      id,
      est_hours,
      labor_rate,
    }: {
      id: string;
      est_hours?: string;
      labor_rate?: string;
    }) => updatePkProductionLine(estimateId, id, { est_hours, labor_rate }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deletePkProductionLine(estimateId, id),
    onSuccess: () => {
      onChanged();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function commit(line: CostPkProductionLine) {
    const d = rowDraft(line);
    update.mutate({ id: line.id, est_hours: d.hours || undefined, labor_rate: d.rate || undefined });
  }

  const subtotal = lines.reduce((sum, l) => sum + Number(l.sub_total), 0);

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Production</h3>
        {!readOnly && (
          <button onClick={() => setShowAdd(true)} className="text-xs text-primary hover:underline">
            + Add row
          </button>
        )}
      </div>
      {error && (
        <div className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}
      {lines.length === 0 ? (
        <p className="text-xs text-muted-foreground">No production rows yet.</p>
      ) : (
        <ListTable
          head={
            <>
              <Th>Production</Th>
              <Th align="right">Est. Hours</Th>
              <Th align="right">Labor Rate</Th>
              <Th align="right">Sub Total</Th>
              {!readOnly && <Th />}
            </>
          }
        >
          {lines.map((line) => {
            const d = rowDraft(line);
            return (
              <Tr key={line.id}>
                <Td>{name(line.production_id)}</Td>
                <Td align="right">
                  <input
                    value={d.hours}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, hours: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="decimal"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right">
                  <input
                    value={d.rate}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((p) => ({ ...p, [line.id]: { ...d, rate: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="decimal"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.sub_total)}
                </Td>
                {!readOnly && (
                  <Td align="right">
                    <button
                      onClick={() => setDeleteTarget(line)}
                      className="text-xs text-destructive hover:underline"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </Td>
                )}
              </Tr>
            );
          })}
          <Tr className="bg-muted/30 font-medium">
            <Td colSpan={3}>Subtotal</Td>
            <Td align="right" className="tabular-nums">
              {money(subtotal)}
            </Td>
            {!readOnly && <Td />}
          </Tr>
        </ListTable>
      )}

      <Modal open={showAdd} onClose={() => setShowAdd(false)} title="Add production row">
        <div className="flex flex-col gap-3">
          <select
            value={productionId}
            onChange={(e) => setProductionId(e.target.value)}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="">Select a production item…</option>
            {productions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAdd(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => productionId && add.mutate()}
              disabled={!productionId || add.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {add.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete row"
        message="Remove this row? This cannot be undone."
        pending={remove.isPending}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </section>
  );
}
