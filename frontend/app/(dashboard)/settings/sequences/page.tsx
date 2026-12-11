"use client";

import { useState, useRef } from "react";
import { Hash, Loader2, AlertCircle, Plus, Edit2, Trash2, X, Search } from "lucide-react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { queryKeys } from "@/lib/query-keys";
import {
  listSequences,
  updateSequence,
  createSequence,
  deleteSequence,
  SequenceResponse,
  SequenceUpdateRequest,
  SequenceCreateRequest,
  SequenceRestartNumber,
} from "@/lib/sequences";

const MODEL_LABELS: Record<string, string> = {
  po: "Purchase Orders",
  so: "Sales Orders",
  bill: "Bills",
  rinv: "Customer Credit Notes",
  rbill: "Vendor Credit Notes",
  pay: "Payments",
  stm: "Bank Statements",
  misc: "Miscellaneous Entries",
  invoice: "Invoices",
};

// CB-17: labels, not codes — shown in the table, the edit row and the
// create dialog, never the raw "daily"/"monthly"/"yearly" enum value.
const RESTART_NUMBER_LABELS: Record<SequenceRestartNumber, string> = {
  false: "Never",
  daily: "Daily",
  monthly: "Monthly",
  yearly: "Yearly",
};
const RESTART_NUMBER_OPTIONS = Object.keys(
  RESTART_NUMBER_LABELS,
) as SequenceRestartNumber[];

interface EditableSequence extends SequenceResponse {
  isEditing?: boolean;
  unsavedChanges?: SequenceUpdateRequest;
}

/** Every editable field on a sequence is one of these. */
type SequenceFieldValue = SequenceUpdateRequest[keyof SequenceUpdateRequest];

function SequenceRow({
  sequence,
  isEditing,
  unsavedChanges,
  onEdit,
  onSave,
  onCancel,
  onDelete,
  onFieldChange,
}: {
  sequence: EditableSequence;
  isEditing: boolean;
  unsavedChanges?: SequenceUpdateRequest;
  onEdit: () => void;
  onSave: () => void;
  onCancel: () => void;
  onDelete: () => void;
  onFieldChange: (field: keyof SequenceUpdateRequest, value: SequenceFieldValue) => void;
}) {
  const current = unsavedChanges || {};
  const prefix = current.prefix !== undefined ? current.prefix : sequence.prefix;
  const suffix = current.suffix !== undefined ? current.suffix : sequence.suffix;
  const padding = current.padding !== undefined ? current.padding : sequence.padding;
  const number_next = current.number_next !== undefined ? current.number_next : sequence.number_next;
  const restart_number =
    current.restart_number !== undefined ? current.restart_number : sequence.restart_number;
  const label = MODEL_LABELS[sequence.code || ""] || sequence.code || sequence.name;

  if (isEditing) {
    return (
      <tr className="border-b border-border bg-muted/20">
        <td className="py-4 px-3 font-medium text-foreground">{label}</td>
        <td className="py-4 px-3">
          <Input
            value={sequence.code || ""}
            disabled
            title="Code is fixed once a sequence exists — other modules draw numbers by this value."
            className="h-8 text-sm font-mono"
          />
        </td>
        <td className="py-4 px-3">
          <Input
            value={prefix}
            onChange={(e) => onFieldChange("prefix", e.target.value)}
            maxLength={100}
            className="h-8 text-sm"
          />
        </td>
        <td className="py-4 px-3">
          <Input
            value={suffix}
            onChange={(e) => onFieldChange("suffix", e.target.value)}
            maxLength={100}
            className="h-8 text-sm"
          />
        </td>
        <td className="py-4 px-3">
          <Input
            type="number"
            value={padding}
            onChange={(e) => onFieldChange("padding", Math.max(0, parseInt(e.target.value) || 0))}
            min={0}
            max={20}
            className="h-8 text-sm w-20"
          />
        </td>
        <td className="py-4 px-3">
          <Input
            type="number"
            value={number_next}
            onChange={(e) => onFieldChange("number_next", Math.max(1, parseInt(e.target.value) || 1))}
            min={1}
            className="h-8 text-sm w-24"
          />
        </td>
        <td className="py-4 px-3 text-sm text-muted-foreground">
          <span className="px-2 py-1 rounded bg-muted text-xs font-medium">
            {sequence.next_number_formatted_preview || "N/A"}
          </span>
        </td>
        <td className="py-4 px-3">
          <span className="px-2 py-1 rounded bg-muted text-xs font-medium">{sequence.implementation}</span>
        </td>
        <td className="py-4 px-3">
          <select
            value={restart_number}
            onChange={(e) =>
              onFieldChange("restart_number", e.target.value as SequenceRestartNumber)
            }
            aria-label="Restart number"
            className="h-8 w-28 rounded-md border border-input bg-background px-2 text-sm"
          >
            {RESTART_NUMBER_OPTIONS.map((value) => (
              <option key={value} value={value}>
                {RESTART_NUMBER_LABELS[value]}
              </option>
            ))}
          </select>
        </td>
        <td className="py-4 px-3 flex gap-2">
          <Button size="sm" variant="outline" onClick={onSave} className="h-7 text-xs">
            Save
          </Button>
          <Button size="sm" variant="ghost" onClick={onCancel} className="h-7 text-xs">
            Cancel
          </Button>
        </td>
      </tr>
    );
  }

  return (
    <tr className="border-b border-border hover:bg-muted/30">
      <td className="py-4 px-3 font-medium text-foreground">{label}</td>
      <td className="py-4 px-3 text-sm font-mono text-muted-foreground">
        {sequence.code || "—"}
      </td>
      <td className="py-4 px-3 text-sm text-muted-foreground">{sequence.prefix}</td>
      <td className="py-4 px-3 text-sm text-muted-foreground">{sequence.suffix}</td>
      <td className="py-4 px-3 text-sm text-muted-foreground text-center">{sequence.padding}</td>
      <td className="py-4 px-3 text-sm text-muted-foreground text-center">{sequence.number_next}</td>
      <td className="py-4 px-3 text-sm text-muted-foreground">
        <span className="px-2 py-1 rounded bg-muted text-xs font-medium">
          {sequence.next_number_formatted_preview || "N/A"}
        </span>
      </td>
      <td className="py-4 px-3 text-sm text-muted-foreground">
        <span className="px-2 py-1 rounded bg-muted text-xs font-medium">{sequence.implementation}</span>
      </td>
      <td className="py-4 px-3 text-sm text-muted-foreground">
        {RESTART_NUMBER_LABELS[sequence.restart_number]}
      </td>
      <td className="py-4 px-3 flex gap-2">
        <Button size="sm" variant="ghost" onClick={onEdit} className="h-7 text-xs">
          <Edit2 className="size-3" />
        </Button>
        <Button size="sm" variant="ghost" onClick={onDelete} className="h-7 text-xs text-destructive hover:text-destructive">
          <Trash2 className="size-3" />
        </Button>
      </td>
    </tr>
  );
}

export default function SequencesPage() {
  const queryClient = useQueryClient();
  const [editingId, setEditingId] = useState<string | null>(null);
  const [unsavedChanges, setUnsavedChanges] = useState<Record<string, SequenceUpdateRequest>>({});
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [showCreateDialog, setShowCreateDialog] = useState(false);
  const [deleteTargetId, setDeleteTargetId] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [newSequence, setNewSequence] = useState<SequenceCreateRequest>({
    name: "",
    code: "",
    implementation: "no_gap",
    prefix: "",
    suffix: "",
    number_next: 1,
    padding: 0,
    restart_number: "false",
  });
  const saveTimeoutRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const { data: sequences = [], isLoading } = useQuery({
    queryKey: queryKeys.sequences.list(),
    queryFn: () => listSequences(),
  });

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: SequenceUpdateRequest }) =>
      updateSequence(id, data),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.sequences.list() });
      queryClient.setQueryData(queryKeys.sequences.detail(updated.id), updated);
      setEditingId(null);
      setUnsavedChanges({});
      setSuccess(true);
      if (saveTimeoutRef.current) clearTimeout(saveTimeoutRef.current);
      saveTimeoutRef.current = setTimeout(() => setSuccess(false), 3000);
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : "Failed to update sequence");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteSequence(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.sequences.list() });
      setSuccess(true);
      setDeleteTargetId(null);
      if (saveTimeoutRef.current) clearTimeout(saveTimeoutRef.current);
      saveTimeoutRef.current = setTimeout(() => setSuccess(false), 3000);
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : "Failed to delete sequence");
    },
  });

  const createMutation = useMutation({
    mutationFn: (data: SequenceCreateRequest) => createSequence(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.sequences.list() });
      setShowCreateDialog(false);
      setNewSequence({
        name: "",
        code: "",
        implementation: "no_gap",
        prefix: "",
        suffix: "",
        number_next: 1,
        padding: 0,
        restart_number: "false",
      });
      setSuccess(true);
      if (saveTimeoutRef.current) clearTimeout(saveTimeoutRef.current);
      saveTimeoutRef.current = setTimeout(() => setSuccess(false), 3000);
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : "Failed to create sequence");
    },
  });

  const handleEdit = (id: string) => {
    setEditingId(id);
    setUnsavedChanges({});
    setError(null);
  };

  const handleSave = (id: string) => {
    const changes = unsavedChanges[id];
    if (changes && Object.keys(changes).length > 0) {
      updateMutation.mutate({ id, data: changes });
    } else {
      setEditingId(null);
    }
  };

  const handleCancel = () => {
    setEditingId(null);
    setUnsavedChanges({});
    setError(null);
  };

  const handleFieldChange = (id: string, field: keyof SequenceUpdateRequest, value: SequenceFieldValue) => {
    setUnsavedChanges((prev) => ({
      ...prev,
      [id]: {
        ...(prev[id] || {}),
        [field]: value,
      },
    }));
  };

  const handleDelete = (id: string) => {
    setError(null);
    setDeleteTargetId(id);
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <Loader2 className="size-6 animate-spin text-primary" />
      </div>
    );
  }

  const sortedSequences = [...sequences].sort((a, b) => {
    const orderA = Object.keys(MODEL_LABELS).indexOf(a.code || "");
    const orderB = Object.keys(MODEL_LABELS).indexOf(b.code || "");
    if (orderA !== -1 && orderB !== -1) return orderA - orderB;
    if (orderA !== -1) return -1;
    if (orderB !== -1) return 1;
    return (a.name || "").localeCompare(b.name || "");
  });

  const needle = search.trim().toLowerCase();
  const visibleSequences = needle
    ? sortedSequences.filter((seq) => {
        const label = MODEL_LABELS[seq.code || ""] || seq.code || seq.name;
        return (
          label.toLowerCase().includes(needle) ||
          (seq.code || "").toLowerCase().includes(needle) ||
          (seq.prefix || "").toLowerCase().includes(needle) ||
          (seq.suffix || "").toLowerCase().includes(needle)
        );
      })
    : sortedSequences;

  return (
    <div className="space-y-6 p-6 max-w-7xl mx-auto">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-foreground">Sequence Numbers</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Configure number formats for each document type across your organization
          </p>
        </div>
        <Button className="gap-2" onClick={() => setShowCreateDialog(true)}>
          <Plus className="size-4" />
          New Sequence
        </Button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
          <AlertCircle className="size-4 shrink-0" />
          {error}
        </div>
      )}

      {success && (
        <div className="flex items-center gap-2 rounded-lg border border-green-500/30 bg-green-50 px-4 py-3 text-sm text-green-700 dark:bg-green-950/30 dark:text-green-400">
          Changes saved successfully
        </div>
      )}

      <div className="rounded-xl border border-border bg-card overflow-hidden">
        <div className="flex items-center gap-3 px-5 py-4 border-b border-border bg-muted/20">
          <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/20">
            <Hash className="size-4 text-primary" />
          </div>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-semibold text-foreground">Sequence Configuration</p>
            <p className="text-xs text-muted-foreground">Manage prefixes, suffixes, padding, and number sequences</p>
          </div>
          <div className="relative w-64 shrink-0">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search document type, code, prefix…"
              className="h-8 pl-8 text-sm"
              aria-label="Search sequences"
            />
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/30">
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Document Type</th>
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Code</th>
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Prefix</th>
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Suffix</th>
                <th className="text-center py-3 px-3 font-medium text-muted-foreground">Padding</th>
                <th className="text-center py-3 px-3 font-medium text-muted-foreground">Next #</th>
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Preview</th>
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Type</th>
                <th className="text-left py-3 px-3 font-medium text-muted-foreground">Restarts</th>
                <th className="text-center py-3 px-3 font-medium text-muted-foreground">Actions</th>
              </tr>
            </thead>
            <tbody>
              {visibleSequences.length === 0 ? (
                <tr>
                  <td
                    colSpan={10}
                    className="py-8 px-3 text-center text-sm text-muted-foreground"
                  >
                    {search
                      ? "No sequences match your search."
                      : "No sequences configured yet."}
                  </td>
                </tr>
              ) : (
                visibleSequences.map((seq) => (
                  <SequenceRow
                    key={seq.id}
                    sequence={seq}
                    isEditing={editingId === seq.id}
                    unsavedChanges={unsavedChanges[seq.id]}
                    onEdit={() => handleEdit(seq.id)}
                    onSave={() => handleSave(seq.id)}
                    onCancel={handleCancel}
                    onDelete={() => handleDelete(seq.id)}
                    onFieldChange={(field, value) => handleFieldChange(seq.id, field, value)}
                  />
                ))
              )}
            </tbody>
          </table>
        </div>

        <div className="px-5 py-4 border-t border-border bg-muted/20 text-xs text-muted-foreground">
          <p>
            Use dynamic tokens in prefix: %(year)s, %(month)s, %(day)s, %(doy)s, %(range_year)s, %(current_year)s, etc.
          </p>
        </div>
      </div>

      {showCreateDialog && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-card border border-border rounded-lg max-w-md w-full p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-semibold">Create New Sequence</h2>
              <button
                onClick={() => setShowCreateDialog(false)}
                className="text-muted-foreground hover:text-foreground"
              >
                <X className="size-4" />
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label className="text-sm font-medium text-muted-foreground">Name *</label>
                <Input
                  value={newSequence.name || ""}
                  onChange={(e) => setNewSequence({ ...newSequence, name: e.target.value })}
                  placeholder="e.g., Custom Order Numbers"
                  className="h-9 text-sm mt-1"
                />
              </div>

              <div>
                <label className="text-sm font-medium text-muted-foreground">Code</label>
                <Input
                  value={newSequence.code || ""}
                  onChange={(e) => setNewSequence({ ...newSequence, code: e.target.value })}
                  placeholder="e.g., cust_order"
                  className="h-9 text-sm mt-1"
                />
              </div>

              <div>
                <label className="text-sm font-medium text-muted-foreground">Implementation</label>
                <select
                  value={newSequence.implementation}
                  onChange={(e) =>
                    setNewSequence({
                      ...newSequence,
                      implementation: e.target.value as "standard" | "no_gap",
                    })
                  }
                  className="h-9 w-full rounded-md border border-input bg-background px-2 py-1 text-sm mt-1"
                >
                  <option value="standard">Standard (Lock-free)</option>
                  <option value="no_gap">No Gap (Row-locked)</option>
                </select>
              </div>

              <div>
                <label className="text-sm font-medium text-muted-foreground">Restart number</label>
                <select
                  value={newSequence.restart_number}
                  onChange={(e) =>
                    setNewSequence({
                      ...newSequence,
                      restart_number: e.target.value as SequenceRestartNumber,
                    })
                  }
                  aria-label="Restart number"
                  className="h-9 w-full rounded-md border border-input bg-background px-2 py-1 text-sm mt-1"
                >
                  {RESTART_NUMBER_OPTIONS.map((value) => (
                    <option key={value} value={value}>
                      {RESTART_NUMBER_LABELS[value]}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-sm font-medium text-muted-foreground">Prefix</label>
                  <Input
                    value={newSequence.prefix || ""}
                    onChange={(e) => setNewSequence({ ...newSequence, prefix: e.target.value })}
                    placeholder="e.g., ORD-"
                    className="h-9 text-sm mt-1"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-muted-foreground">Suffix</label>
                  <Input
                    value={newSequence.suffix || ""}
                    onChange={(e) => setNewSequence({ ...newSequence, suffix: e.target.value })}
                    placeholder="e.g., /Y"
                    className="h-9 text-sm mt-1"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-sm font-medium text-muted-foreground">Padding</label>
                  <Input
                    type="number"
                    value={newSequence.padding || 0}
                    onChange={(e) => setNewSequence({ ...newSequence, padding: parseInt(e.target.value) || 0 })}
                    min={0}
                    max={20}
                    className="h-9 text-sm mt-1"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-muted-foreground">Next Number</label>
                  <Input
                    type="number"
                    value={newSequence.number_next || 1}
                    onChange={(e) => setNewSequence({ ...newSequence, number_next: Math.max(1, parseInt(e.target.value) || 1) })}
                    min={1}
                    className="h-9 text-sm mt-1"
                  />
                </div>
              </div>
            </div>

            <div className="flex gap-2 pt-4 border-t border-border">
              <Button
                variant="outline"
                onClick={() => setShowCreateDialog(false)}
                className="flex-1"
              >
                Cancel
              </Button>
              <Button
                onClick={() => createMutation.mutate(newSequence)}
                disabled={!newSequence.name || createMutation.isPending}
                className="flex-1"
              >
                {createMutation.isPending ? "Creating..." : "Create"}
              </Button>
            </div>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={deleteTargetId != null}
        title="Delete sequence"
        message="Are you sure you want to delete this sequence? This action cannot be undone."
        confirmLabel="Delete"
        pending={deleteMutation.isPending}
        onCancel={() => setDeleteTargetId(null)}
        onConfirm={() => deleteTargetId && deleteMutation.mutate(deleteTargetId)}
      />
    </div>
  );
}
