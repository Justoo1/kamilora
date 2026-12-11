"use client";

/**
 * "Pricing Compilation" tab — the non-PK estimate's two line tables (Direct
 * costs, Tasks) plus the totals block.
 *
 * No drag-reorder component exists anywhere in this codebase (only
 * `KanbanBoard.tsx` uses `@dnd-kit`, and not for line reordering), so
 * reordering here is up/down buttons that swap adjacent `sequence` values —
 * the task's own documented "much simpler substitute".
 *
 * Every line mutation calls `onChanged()` to refetch the parent estimate:
 * line endpoints return only the line, not the recomputed totals, so the
 * totals block and the Item/Category/Description read-through columns need
 * a fresh parent fetch after every add/edit/delete.
 */

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Loader2, Trash2 } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Modal } from "@/components/shared/Modal";
import { ListTable, Td, Th, Tr } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchProductCategories } from "@/lib/products";
import {
  addDirectLine,
  addTaskLine,
  deleteDirectLine,
  deleteTaskLine,
  fetchDirectCosts,
  fetchPhases,
  fetchTasks,
  updateDirectLine,
  updateTaskLine,
  type AnalyticTotals,
  type CostDirectLine,
  type CostTaskLine,
} from "@/lib/pt-costing";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function money(v: string | number) {
  return Number(v).toFixed(2);
}

export function PricingCompilationTab({
  estimateId,
  currency,
  directLines,
  taskLines,
  totals,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  currency: string;
  directLines: CostDirectLine[];
  taskLines: CostTaskLine[];
  totals: AnalyticTotals;
  readOnly: boolean;
  onChanged: () => void;
}) {
  return (
    <div className="space-y-8 p-6">
      <DirectCostsTable
        estimateId={estimateId}
        lines={directLines}
        readOnly={readOnly}
        onChanged={onChanged}
      />
      <TasksTable
        estimateId={estimateId}
        lines={taskLines}
        readOnly={readOnly}
        onChanged={onChanged}
      />
      <TotalsBlock currency={currency} totals={totals} />
    </div>
  );
}

function TotalsBlock({ currency, totals }: { currency: string; totals: AnalyticTotals }) {
  const row = (label: string, value: string, emphasize = false) => (
    <div className={`flex justify-between gap-6 py-1 ${emphasize ? "text-base font-semibold" : "text-sm"}`}>
      <span className="text-muted-foreground">{label}</span>
      <span className="tabular-nums text-foreground">
        {currency} {money(value)}
      </span>
    </div>
  );
  return (
    <div className="ml-auto w-full max-w-xs border-t border-border pt-3">
      {row("Labour", totals.total_labour)}
      {row("Directs", totals.total_directs)}
      {row("Sub total", totals.sub_total)}
      {row("Margin", totals.margin_value)}
      {row("Adjustment", totals.adjustment)}
      <div className="mt-1 border-t border-border pt-1">
        {row("Net total", totals.net_total, true)}
      </div>
    </div>
  );
}

// ── Direct costs ─────────────────────────────────────────────────────────────

function DirectCostsTable({
  estimateId,
  lines,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  lines: CostDirectLine[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const [unitsDraft, setUnitsDraft] = useState<Record<string, string>>({});
  const [showAddLine, setShowAddLine] = useState(false);
  const [showAddSection, setShowAddSection] = useState(false);
  const [pickedCostId, setPickedCostId] = useState("");
  const [sectionName, setSectionName] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<CostDirectLine | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: catalogue = [] } = useQuery({
    queryKey: queryKeys.ptCosting.directCosts(),
    queryFn: fetchDirectCosts,
    staleTime: 60_000,
  });
  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.products.categories(),
    queryFn: () => fetchProductCategories(),
    staleTime: 5 * 60 * 1000,
  });
  const categoryName = (id: string | null) =>
    id ? categories.find((c) => c.id === id)?.name ?? "—" : "—";
  const usedIds = new Set(lines.map((l) => l.direct_cost_id).filter(Boolean));
  const available = catalogue.filter((c) => !usedIds.has(c.id));

  const nextSequence = () => (lines.length ? Math.max(...lines.map((l) => l.sequence)) + 10 : 10);

  const addLine = useMutation({
    mutationFn: () =>
      addDirectLine(estimateId, { direct_cost_id: pickedCostId, sequence: nextSequence() }),
    onSuccess: () => {
      onChanged();
      setShowAddLine(false);
      setPickedCostId("");
    },
    onError: (err) => setError(messageFor(err)),
  });

  const addSection = useMutation({
    mutationFn: () =>
      addDirectLine(estimateId, {
        display_type: "section",
        name: sectionName.trim(),
        sequence: nextSequence(),
      }),
    onSuccess: () => {
      onChanged();
      setShowAddSection(false);
      setSectionName("");
    },
    onError: (err) => setError(messageFor(err)),
  });

  const updateUnits = useMutation({
    mutationFn: ({ id, units }: { id: string; units: number }) =>
      updateDirectLine(estimateId, id, { units }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });

  const resequence = useMutation({
    mutationFn: ({ id, sequence }: { id: string; sequence: number }) =>
      updateDirectLine(estimateId, id, { sequence }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });

  const remove = useMutation({
    mutationFn: (id: string) => deleteDirectLine(estimateId, id),
    onSuccess: () => {
      onChanged();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function swap(a: CostDirectLine, b: CostDirectLine) {
    resequence.mutate({ id: a.id, sequence: b.sequence });
    resequence.mutate({ id: b.id, sequence: a.sequence });
  }

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Direct Costs</h3>
        {!readOnly && (
          <div className="flex gap-2">
            <button
              onClick={() => setShowAddSection(true)}
              className="text-xs text-primary hover:underline"
            >
              + Add a section
            </button>
            <button
              onClick={() => setShowAddLine(true)}
              disabled={available.length === 0}
              className="text-xs text-primary hover:underline disabled:opacity-50"
            >
              + Add a line
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}

      {lines.length === 0 ? (
        <p className="text-xs text-muted-foreground">No direct-cost lines yet.</p>
      ) : (
        <ListTable
          head={
            <>
              <Th>Item</Th>
              <Th>Category</Th>
              <Th>Description</Th>
              <Th align="right">Unit Cost</Th>
              <Th align="right">Units</Th>
              <Th align="right">Total</Th>
              {!readOnly && <Th />}
            </>
          }
        >
          {lines.map((line, idx) => {
            const item = catalogue.find((c) => c.id === line.direct_cost_id);
            if (line.display_type === "section") {
              return (
                <Tr key={line.id} className="bg-muted/30">
                  <Td colSpan={readOnly ? 6 : 7} className="font-semibold">
                    <div className="flex items-center justify-between">
                      <span>{line.name}</span>
                      {!readOnly && (
                        <div className="flex items-center gap-1">
                          <SequenceButtons
                            disabled={resequence.isPending}
                            onUp={idx > 0 ? () => swap(line, lines[idx - 1]) : undefined}
                            onDown={
                              idx < lines.length - 1 ? () => swap(line, lines[idx + 1]) : undefined
                            }
                          />
                          <button
                            onClick={() => setDeleteTarget(line)}
                            className="text-xs text-destructive hover:underline"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      )}
                    </div>
                  </Td>
                </Tr>
              );
            }
            const unitsValue = unitsDraft[line.id] ?? String(line.units ?? "");
            return (
              <Tr key={line.id}>
                <Td>{item?.product_name ?? "—"}</Td>
                <Td className="text-xs text-muted-foreground">{categoryName(line.category_id)}</Td>
                <Td className="text-xs text-muted-foreground">{line.description ?? "—"}</Td>
                <Td align="right">{money(line.cost)}</Td>
                <Td align="right">
                  <input
                    value={unitsValue}
                    disabled={readOnly}
                    onChange={(e) =>
                      setUnitsDraft((prev) => ({ ...prev, [line.id]: e.target.value }))
                    }
                    onBlur={() => {
                      const parsed = Number(unitsValue);
                      if (!Number.isNaN(parsed) && parsed !== (line.units ?? 0)) {
                        updateUnits.mutate({ id: line.id, units: parsed });
                      }
                    }}
                    inputMode="numeric"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.total)}
                </Td>
                {!readOnly && (
                  <Td align="right">
                    <div className="flex items-center justify-end gap-1">
                      <SequenceButtons
                        disabled={resequence.isPending}
                        onUp={idx > 0 ? () => swap(line, lines[idx - 1]) : undefined}
                        onDown={
                          idx < lines.length - 1 ? () => swap(line, lines[idx + 1]) : undefined
                        }
                      />
                      <button
                        onClick={() => setDeleteTarget(line)}
                        className="text-xs text-destructive hover:underline"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  </Td>
                )}
              </Tr>
            );
          })}
        </ListTable>
      )}

      <Modal open={showAddLine} onClose={() => setShowAddLine(false)} title="Add a line">
        <div className="flex flex-col gap-3">
          <select
            value={pickedCostId}
            onChange={(e) => setPickedCostId(e.target.value)}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="">Select an item…</option>
            {available.map((c) => (
              <option key={c.id} value={c.id}>
                {c.product_name ?? c.id} ({money(c.cost)})
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAddLine(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => pickedCostId && addLine.mutate()}
              disabled={!pickedCostId || addLine.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {addLine.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={showAddSection} onClose={() => setShowAddSection(false)} title="Add a section">
        <div className="flex flex-col gap-3">
          <input
            value={sectionName}
            onChange={(e) => setSectionName(e.target.value)}
            autoFocus
            placeholder="Section heading"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          />
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAddSection(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => sectionName.trim() && addSection.mutate()}
              disabled={!sectionName.trim() || addSection.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {addSection.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete line"
        message="Remove this line from the estimate? This cannot be undone."
        pending={remove.isPending}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </section>
  );
}

// ── Tasks ────────────────────────────────────────────────────────────────────

function TasksTable({
  estimateId,
  lines,
  readOnly,
  onChanged,
}: {
  estimateId: string;
  lines: CostTaskLine[];
  readOnly: boolean;
  onChanged: () => void;
}) {
  const [draft, setDraft] = useState<Record<string, { repeat: string; hours: string; ftes: string }>>({});
  const [showAddLine, setShowAddLine] = useState(false);
  const [showAddSection, setShowAddSection] = useState(false);
  const [phaseId, setPhaseId] = useState("");
  const [taskId, setTaskId] = useState("");
  const [sectionName, setSectionName] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<CostTaskLine | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: phases = [] } = useQuery({
    queryKey: queryKeys.ptCosting.phases(),
    queryFn: fetchPhases,
    staleTime: 60_000,
  });
  const { data: tasks = [] } = useQuery({
    queryKey: queryKeys.ptCosting.tasks(),
    queryFn: fetchTasks,
    staleTime: 60_000,
  });
  const phaseName = (id: string | null) => (id ? phases.find((p) => p.id === id)?.name ?? "—" : "—");
  const taskName = (id: string | null) => (id ? tasks.find((t) => t.id === id)?.name ?? "—" : "—");
  const tasksForPhase = tasks.filter((t) => t.phase_id === phaseId);

  const nextSequence = () => (lines.length ? Math.max(...lines.map((l) => l.sequence)) + 10 : 10);

  const addLine = useMutation({
    mutationFn: () =>
      addTaskLine(estimateId, { phase_id: phaseId, task_id: taskId, sequence: nextSequence() }),
    onSuccess: () => {
      onChanged();
      setShowAddLine(false);
      setPhaseId("");
      setTaskId("");
    },
    onError: (err) => setError(messageFor(err)),
  });

  const addSection = useMutation({
    mutationFn: () =>
      addTaskLine(estimateId, {
        display_type: "section",
        name: sectionName.trim(),
        sequence: nextSequence(),
      }),
    onSuccess: () => {
      onChanged();
      setShowAddSection(false);
      setSectionName("");
    },
    onError: (err) => setError(messageFor(err)),
  });

  const updateLine = useMutation({
    mutationFn: ({
      id,
      repeat,
      hour_per_repeat,
      num_of_workers,
    }: {
      id: string;
      repeat?: number;
      hour_per_repeat?: string;
      num_of_workers?: number;
    }) => updateTaskLine(estimateId, id, { repeat, hour_per_repeat, num_of_workers }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });

  const resequence = useMutation({
    mutationFn: ({ id, sequence }: { id: string; sequence: number }) =>
      updateTaskLine(estimateId, id, { sequence }),
    onSuccess: () => onChanged(),
    onError: (err) => setError(messageFor(err)),
  });

  const remove = useMutation({
    mutationFn: (id: string) => deleteTaskLine(estimateId, id),
    onSuccess: () => {
      onChanged();
      setDeleteTarget(null);
    },
    onError: (err) => setError(messageFor(err)),
  });

  function swap(a: CostTaskLine, b: CostTaskLine) {
    resequence.mutate({ id: a.id, sequence: b.sequence });
    resequence.mutate({ id: b.id, sequence: a.sequence });
  }

  function rowDraft(line: CostTaskLine) {
    return (
      draft[line.id] ?? {
        repeat: String(line.repeat ?? ""),
        hours: String(line.hour_per_repeat ?? ""),
        ftes: String(line.num_of_workers ?? ""),
      }
    );
  }

  function commit(line: CostTaskLine) {
    const d = rowDraft(line);
    const repeat = d.repeat === "" ? undefined : Number(d.repeat);
    const hours = d.hours === "" ? undefined : d.hours;
    const ftes = d.ftes === "" ? undefined : Number(d.ftes);
    if (
      repeat !== (line.repeat ?? undefined) ||
      hours !== (line.hour_per_repeat ?? undefined) ||
      ftes !== (line.num_of_workers ?? undefined)
    ) {
      updateLine.mutate({ id: line.id, repeat, hour_per_repeat: hours, num_of_workers: ftes });
    }
  }

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">Tasks</h3>
        {!readOnly && (
          <div className="flex gap-2">
            <button
              onClick={() => setShowAddSection(true)}
              className="text-xs text-primary hover:underline"
            >
              + Add a section
            </button>
            <button
              onClick={() => setShowAddLine(true)}
              className="text-xs text-primary hover:underline"
            >
              + Add a line
            </button>
          </div>
        )}
      </div>

      {error && (
        <div className="mb-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}

      {lines.length === 0 ? (
        <p className="text-xs text-muted-foreground">No task lines yet.</p>
      ) : (
        <ListTable
          head={
            <>
              <Th>Phase</Th>
              <Th>Sub Task</Th>
              <Th align="right">Repeat</Th>
              <Th align="right">Hours/Repeat</Th>
              <Th align="right">Total Hours</Th>
              <Th align="right"># of FTEs</Th>
              <Th align="right">Total Cost</Th>
              {!readOnly && <Th />}
            </>
          }
        >
          {lines.map((line, idx) => {
            if (line.display_type === "section") {
              return (
                <Tr key={line.id} className="bg-muted/30">
                  <Td colSpan={readOnly ? 7 : 8} className="font-semibold">
                    <div className="flex items-center justify-between">
                      <span>{line.name}</span>
                      {!readOnly && (
                        <div className="flex items-center gap-1">
                          <SequenceButtons
                            disabled={resequence.isPending}
                            onUp={idx > 0 ? () => swap(line, lines[idx - 1]) : undefined}
                            onDown={
                              idx < lines.length - 1 ? () => swap(line, lines[idx + 1]) : undefined
                            }
                          />
                          <button
                            onClick={() => setDeleteTarget(line)}
                            className="text-xs text-destructive hover:underline"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      )}
                    </div>
                  </Td>
                </Tr>
              );
            }
            const d = rowDraft(line);
            return (
              <Tr key={line.id}>
                <Td className="text-xs text-muted-foreground">{phaseName(line.phase_id)}</Td>
                <Td className="text-xs text-muted-foreground">{taskName(line.task_id)}</Td>
                <Td align="right">
                  <input
                    value={d.repeat}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((prev) => ({ ...prev, [line.id]: { ...d, repeat: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="numeric"
                    className="w-16 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right">
                  <input
                    value={d.hours}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((prev) => ({ ...prev, [line.id]: { ...d, hours: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="decimal"
                    className="w-20 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.total_hours)}
                </Td>
                <Td align="right">
                  <input
                    value={d.ftes}
                    disabled={readOnly}
                    onChange={(e) =>
                      setDraft((prev) => ({ ...prev, [line.id]: { ...d, ftes: e.target.value } }))
                    }
                    onBlur={() => commit(line)}
                    inputMode="numeric"
                    className="w-16 rounded-md border border-input bg-background px-2 py-1 text-right text-sm disabled:border-transparent disabled:bg-transparent"
                  />
                </Td>
                <Td align="right" className="tabular-nums">
                  {money(line.total_cost)}
                </Td>
                {!readOnly && (
                  <Td align="right">
                    <div className="flex items-center justify-end gap-1">
                      <SequenceButtons
                        disabled={resequence.isPending}
                        onUp={idx > 0 ? () => swap(line, lines[idx - 1]) : undefined}
                        onDown={
                          idx < lines.length - 1 ? () => swap(line, lines[idx + 1]) : undefined
                        }
                      />
                      <button
                        onClick={() => setDeleteTarget(line)}
                        className="text-xs text-destructive hover:underline"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </div>
                  </Td>
                )}
              </Tr>
            );
          })}
        </ListTable>
      )}

      <Modal open={showAddLine} onClose={() => setShowAddLine(false)} title="Add a line">
        <div className="flex flex-col gap-3">
          <select
            value={phaseId}
            onChange={(e) => {
              setPhaseId(e.target.value);
              setTaskId("");
            }}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          >
            <option value="">Select a phase…</option>
            {phases.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <select
            value={taskId}
            onChange={(e) => setTaskId(e.target.value)}
            disabled={!phaseId}
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm disabled:opacity-50"
          >
            <option value="">Select a sub task…</option>
            {tasksForPhase.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAddLine(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => taskId && addLine.mutate()}
              disabled={!taskId || addLine.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {addLine.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <Modal open={showAddSection} onClose={() => setShowAddSection(false)} title="Add a section">
        <div className="flex flex-col gap-3">
          <input
            value={sectionName}
            onChange={(e) => setSectionName(e.target.value)}
            autoFocus
            placeholder="Section heading"
            className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
          />
          <div className="flex justify-end gap-2">
            <button
              onClick={() => setShowAddSection(false)}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50"
            >
              Cancel
            </button>
            <button
              onClick={() => sectionName.trim() && addSection.mutate()}
              disabled={!sectionName.trim() || addSection.isPending}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60"
            >
              {addSection.isPending && <Loader2 className="size-3.5 animate-spin" />}
              Add
            </button>
          </div>
        </div>
      </Modal>

      <ConfirmDialog
        open={!!deleteTarget}
        title="Delete line"
        message="Remove this line from the estimate? This cannot be undone."
        pending={remove.isPending}
        error={null}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => deleteTarget && remove.mutate(deleteTarget.id)}
      />
    </section>
  );
}

function SequenceButtons({
  onUp,
  onDown,
  disabled,
}: {
  onUp?: () => void;
  onDown?: () => void;
  disabled?: boolean;
}) {
  return (
    <>
      <button
        type="button"
        onClick={onUp}
        disabled={!onUp || disabled}
        aria-label="Move up"
        className="text-muted-foreground hover:text-foreground disabled:opacity-30"
      >
        <ArrowUp className="size-3.5" />
      </button>
      <button
        type="button"
        onClick={onDown}
        disabled={!onDown || disabled}
        aria-label="Move down"
        className="text-muted-foreground hover:text-foreground disabled:opacity-30"
      >
        <ArrowDown className="size-3.5" />
      </button>
    </>
  );
}
