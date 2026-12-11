"use client";

/**
 * The status ladder.
 *
 * Not a plain pick-list: these percentages are what the revenue engine sums, so
 * the page leads with whether they still total 100. A ladder that has drifted
 * silently misstates every study's recognised revenue, and the person editing a
 * percentage is the person who needs to be told (spec 9.10).
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Plus, Pencil, Trash2, Loader2, AlertCircle } from "lucide-react";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { DecimalInput } from "@/components/shared/DecimalInput";
import { Modal } from "@/components/shared/Modal";
import { ListPage, ListTable, StatusPill, Td, Th, Tr } from "@/components/erp";
import { queryKeys } from "@/lib/query-keys";
import {
  createStatus,
  deleteStatus,
  fetchStatusLadderCheck,
  fetchStatuses,
  updateStatus,
  type StatusOperation,
  type StudyState,
  type StudyStatus,
} from "@/lib/study-radar";

const OPERATION_LABELS: Record<string, string> = {
  sales: "Sales",
  operational: "Operational",
  post_operational: "Post-operational",
};

const STUDY_STATES: StudyState[] = [
  "new", "negotiation", "blue_sky", "won", "uninitiated", "protocol_issued",
  "experimental", "report_typing", "unaudited_draft_report_delivered",
  "draft_report_delivered", "final_report_delivered", "completed", "cancelled",
];

type FormState = {
  code: string;
  name: string;
  sequence: string;
  percentage: string;
  operation: StatusOperation;
  state_association: string;
  next_status_id: string;
  previous_status_id: string;
  valid_for_reporting: boolean;
  is_active: boolean;
};

const EMPTY_FORM: FormState = {
  code: "",
  name: "",
  sequence: "10",
  percentage: "0",
  operation: "operational",
  state_association: "",
  next_status_id: "",
  previous_status_id: "",
  valid_for_reporting: true,
  is_active: true,
};

function StudyStatusContent() {
  const qc = useQueryClient();
  const [editing, setEditing] = useState<StudyStatus | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [showForm, setShowForm] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<StudyStatus | null>(null);

  const { data: statuses = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.config.statuses(),
    queryFn: () => fetchStatuses({ include_inactive: true }),
  });

  const { data: ladder } = useQuery({
    queryKey: queryKeys.studyRadar.config.statusLadderCheck(),
    queryFn: fetchStatusLadderCheck,
  });

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: queryKeys.studyRadar.config.statuses() });
    qc.invalidateQueries({ queryKey: queryKeys.studyRadar.config.statusLadderCheck() });
  };

  const { mutate: save, isPending: saving, error: saveError } = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name,
        sequence: Number(form.sequence),
        percentage: Number(form.percentage),
        operation: form.operation,
        state_association: form.state_association || null,
        valid_for_reporting: form.valid_for_reporting,
        is_active: form.is_active,
      };
      if (editing) {
        return updateStatus(editing.id, {
          ...payload,
          next_status_id: form.next_status_id || null,
          previous_status_id: form.previous_status_id || null,
        });
      }
      return createStatus({ ...payload, code: form.code });
    },
    onSuccess: () => {
      invalidate();
      closeForm();
    },
  });

  const {
    mutate: remove,
    isPending: deleting,
    error: removeError,
    reset: resetRemove,
  } = useMutation({
    mutationFn: (id: string) => deleteStatus(id),
    onSuccess: () => {
      invalidate();
      setDeleteTarget(null);
    },
  });

  function openDelete(status: StudyStatus) {
    resetRemove();
    setDeleteTarget(status);
  }

  function openCreate() {
    setEditing(null);
    setForm(EMPTY_FORM);
    setShowForm(true);
  }

  function openEdit(status: StudyStatus) {
    setEditing(status);
    setForm({
      code: status.code,
      name: status.name,
      sequence: String(status.sequence),
      percentage: String(status.percentage),
      operation: status.operation,
      state_association: status.state_association ?? "",
      next_status_id: status.next_status_id ?? "",
      previous_status_id: status.previous_status_id ?? "",
      valid_for_reporting: status.valid_for_reporting,
      is_active: status.is_active,
    });
    setShowForm(true);
  }

  function closeForm() {
    setShowForm(false);
    setEditing(null);
  }

  return (
    <ListPage
      title="Study Status"
      crumbs={[{ label: "Projects", href: "/study-radar/studies" }]}
      status={
        ladder ? (
          <span
            className={
              ladder.is_balanced
                ? "inline-flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400"
                : "inline-flex items-center gap-1.5 text-xs text-amber-600 dark:text-amber-400"
            }
          >
            {ladder.is_balanced ? (
              <CheckCircle2 className="h-3.5 w-3.5" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5" />
            )}
            {ladder.message}
          </span>
        ) : undefined
      }
      actions={
        <PermissionGate appId="study_radar" action="configure">
          <button
            onClick={openCreate}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 transition-colors"
          >
            <Plus className="size-3.5" />
            New Status
          </button>
        </PermissionGate>
      }
      footer={
        <span className="text-xs text-muted-foreground">
          {statuses.length} statuses · percentages drive revenue recognition
        </span>
      }
    >
      {isLoading ? (
        <div className="p-6 text-sm text-muted-foreground">Loading statuses…</div>
      ) : (
        <ListTable
          head={
            <>
              <Th>Seq</Th>
              <Th>Status</Th>
              <Th>Code</Th>
              <Th>Percentage</Th>
              <Th>Phase</Th>
              <Th>Lifecycle state</Th>
              <Th>Active</Th>
              <Th />
            </>
          }
        >
          {statuses.map((status) => (
            <Tr key={status.id}>
              <Td>{status.sequence}</Td>
              <Td>{status.name}</Td>
              {/* The stable identifier business logic keys on — shown in mono
                  so it reads as an identifier rather than as prose. */}
              <Td>
                <span className="font-mono text-xs text-muted-foreground">
                  {status.code}
                </span>
              </Td>
              <Td>{Number(status.percentage).toFixed(2)}%</Td>
              <Td>{OPERATION_LABELS[status.operation] ?? status.operation}</Td>
              <Td>
                <span className="font-mono text-xs text-muted-foreground">
                  {status.state_association ?? "—"}
                </span>
              </Td>
              <Td>
                <StatusPill tone={status.is_active ? "good" : "neutral"}>
                  {status.is_active ? "Active" : "Inactive"}
                </StatusPill>
              </Td>
              <Td>
                <PermissionGate appId="study_radar" action="configure">
                  <div className="flex items-center justify-end gap-1">
                    <button
                      onClick={() => openEdit(status)}
                      className="flex items-center justify-center size-7 rounded-md hover:bg-muted/50 transition-colors text-muted-foreground"
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      onClick={() => openDelete(status)}
                      className="flex items-center justify-center size-7 rounded-md hover:bg-destructive/10 transition-colors text-destructive"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                </PermissionGate>
              </Td>
            </Tr>
          ))}
        </ListTable>
      )}

      <Modal
        open={showForm}
        onClose={closeForm}
        title={editing ? "Edit Status" : "New Status"}
        maxWidth="max-w-lg"
      >
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Name</label>
              <input
                value={form.name}
                onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Code</label>
              <input
                value={form.code}
                onChange={(e) => setForm((f) => ({ ...f, code: e.target.value }))}
                disabled={!!editing}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm font-mono focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-60"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Sequence</label>
              <input
                type="number"
                value={form.sequence}
                onChange={(e) => setForm((f) => ({ ...f, sequence: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Percentage</label>
              <DecimalInput
                value={form.percentage}
                onChange={(value) => setForm((f) => ({ ...f, percentage: value }))}
                decimalPlaces={2}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Phase</label>
              <select
                value={form.operation}
                onChange={(e) => setForm((f) => ({ ...f, operation: e.target.value as StatusOperation }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              >
                {Object.entries(OPERATION_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Lifecycle state</label>
              <select
                value={form.state_association}
                onChange={(e) => setForm((f) => ({ ...f, state_association: e.target.value }))}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
              >
                <option value="">— None —</option>
                {STUDY_STATES.map((state) => (
                  <option key={state} value={state}>{state}</option>
                ))}
              </select>
            </div>
          </div>

          {editing && (
            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Previous status</label>
                <select
                  value={form.previous_status_id}
                  onChange={(e) => setForm((f) => ({ ...f, previous_status_id: e.target.value }))}
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  <option value="">— None —</option>
                  {statuses.filter((s) => s.id !== editing.id).map((s) => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </select>
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">Next status</label>
                <select
                  value={form.next_status_id}
                  onChange={(e) => setForm((f) => ({ ...f, next_status_id: e.target.value }))}
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary"
                >
                  <option value="">— None —</option>
                  {statuses.filter((s) => s.id !== editing.id).map((s) => (
                    <option key={s.id} value={s.id}>{s.name}</option>
                  ))}
                </select>
              </div>
            </div>
          )}

          <div className="flex items-center gap-4">
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.valid_for_reporting}
                onChange={(e) => setForm((f) => ({ ...f, valid_for_reporting: e.target.checked }))}
                className="rounded border-border"
              />
              Valid for reporting
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <input
                type="checkbox"
                checked={form.is_active}
                onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))}
                className="rounded border-border"
              />
              Active
            </label>
          </div>

          {saveError && <p className="text-xs text-destructive">{saveError.message}</p>}
          <div className="flex justify-end gap-2 pt-1">
            <button
              onClick={closeForm}
              className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => form.name.trim() && form.code.trim() && save()}
              disabled={saving || !form.name.trim() || !form.code.trim()}
              className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground disabled:opacity-60 transition-colors"
            >
              {saving && <Loader2 className="size-3.5 animate-spin" />}
              Save
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        open={!!deleteTarget}
        onClose={() => {
          setDeleteTarget(null);
          resetRemove();
        }}
        title="Delete Status"
      >
        <p className="text-sm text-muted-foreground">
          Delete status <strong>{deleteTarget?.name}</strong>? This cannot be undone.
        </p>
        {deleteTarget && Number(deleteTarget.percentage) > 0 && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-600 dark:text-amber-400">
            <AlertCircle className="size-3.5 shrink-0" />
            This status carries {Number(deleteTarget.percentage).toFixed(2)}% of the ladder — removing it will unbalance revenue recognition.
          </div>
        )}
        {removeError && (
          <div className="mt-3 flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
            {removeError.message}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => {
              setDeleteTarget(null);
              resetRemove();
            }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={() => deleteTarget && remove(deleteTarget.id)}
            disabled={deleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </ListPage>
  );
}

export default function StudyStatusPage() {
  return (
    <PermissionGate appId="study_radar" action="read" fallback={<AccessDenied />}>
      <StudyStatusContent />
    </PermissionGate>
  );
}
