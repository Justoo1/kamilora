"use client";

import { useEffect, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import Link from "next/link";
import {
  AlertCircle,
  ChevronRight,
  FileText,
  Loader2,
  Pencil,
  Plus,
  Trash2,
  Users,
  UsersRound,
} from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createReadingGroup,
  deleteReadingGroup,
  getReadingGroups,
  updateReadingGroup,
  type ReadingGroupListItem,
} from "@/lib/sop-tracker";

export default function ReadingGroupsPage() {
  return (
    <PermissionGate appId="sop_tracker" action="manage_readings" fallback={<AccessDenied />}>
      <ReadingGroupsContent />
    </PermissionGate>
  );
}

function ReadingGroupsContent() {
  // Reading-group create/update/delete are ALL gated on `manage_readings` by
  // the backend (require_sop_manage_readings), not on the document CRUD verbs.
  // Reading these as canCreate/canUpdate/canDelete is what hid every button
  // from a Reading Admin: it holds `manage_readings` and no `create`.
  const { has } = useAppPermissions("sop_tracker");
  const canManage = has("manage_readings");
  const qc = useQueryClient();

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ReadingGroupListItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ReadingGroupListItem | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.readingGroups.all(),
    queryFn: () => getReadingGroups(),
  });
  const groups = data?.items ?? [];

  const { mutateAsync: remove, variables: deletingId, isPending: isDeleting } = useMutation({
    mutationFn: (id: string) => deleteReadingGroup(id),
  });

  async function handleDeleteConfirm() {
    if (!deleteTarget) return;
    setDeleteError(null);
    try {
      await remove(deleteTarget.id);
      setDeleteTarget(null);
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.readingGroups.all() });
    } catch (err) {
      // The backend refuses to delete a group that still has readers or documents
      // assigned. That message names what is in the way, so show it verbatim and
      // leave the modal open so it sits next to the action that caused it.
      setDeleteError(
        err instanceof Error ? err.message : "Failed to delete reading group.",
      );
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Reading Groups</span>
        </div>
        {canManage && (
          <Button
            size="sm"
            className="h-8 gap-1.5 text-xs"
            onClick={() => { setEditing(null); setModalOpen(true); }}
          >
            <Plus className="size-3.5" />
            New Group
          </Button>
        )}
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 mb-4 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error.message}
          </div>
        )}

        <div className="flex items-center gap-3 mb-5">
          <div className="flex items-center justify-center size-10 rounded-xl bg-primary/10">
            <UsersRound className="size-5 text-primary" />
          </div>
          <div>
            <p className="text-lg font-bold text-foreground">
              {loading
                ? "—"
                : `${groups.length} Reading Group${groups.length !== 1 ? "s" : ""}`}
            </p>
            <p className="text-xs text-muted-foreground">
              Assign documents to employees — approving a version creates readings for
              each member.
            </p>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="size-6 text-muted-foreground animate-spin" />
          </div>
        ) : groups.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 gap-3 text-center">
            <UsersRound className="size-12 text-primary/20" />
            <p className="text-sm font-semibold text-foreground">No reading groups yet</p>
            <p className="text-xs text-muted-foreground max-w-sm">
              Create a group, then assign employees and documents. Members get a reading
              to acknowledge whenever an assigned document&apos;s version is approved.
            </p>
            {canManage && (
              <Button
                size="sm"
                onClick={() => { setEditing(null); setModalOpen(true); }}
              >
                <Plus className="size-3.5 mr-1.5" />
                New Group
              </Button>
            )}
          </div>
        ) : (
          <div className="rounded-xl border border-border bg-card overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/30 text-xs text-muted-foreground">
                  <th className="px-4 py-2.5 font-semibold">Name</th>
                  <th className="px-4 py-2.5 font-semibold">Employees</th>
                  <th className="px-4 py-2.5 font-semibold">Documents</th>
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody>
                {groups.map((g) => (
                  <tr key={g.id} className="border-b border-border last:border-0">
                    <td className="px-4 py-2.5 font-medium text-foreground">
                      <Link
                        href={`/sop-tracker/reading-groups/${g.id}`}
                        className="inline-flex items-center gap-1.5 hover:text-primary"
                      >
                        {g.name}
                        <ChevronRight className="size-3.5 text-muted-foreground" />
                      </Link>
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">
                      <span className="inline-flex items-center gap-1.5">
                        <Users className="size-3.5" />
                        {g.employee_count}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">
                      <span className="inline-flex items-center gap-1.5">
                        <FileText className="size-3.5" />
                        {g.document_count}
                      </span>
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="flex items-center justify-end gap-1">
                        {canManage && (
                          <button
                            onClick={() => { setEditing(g); setModalOpen(true); }}
                            className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
                            aria-label="Rename"
                          >
                            <Pencil className="size-3.5" />
                          </button>
                        )}
                        {canManage && (
                          <button
                            onClick={() => { setDeleteTarget(g); setDeleteError(null); }}
                            disabled={isDeleting && deletingId === g.id}
                            className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                            aria-label="Delete"
                          >
                            {isDeleting && deletingId === g.id ? (
                              <Loader2 className="size-3.5 animate-spin" />
                            ) : (
                              <Trash2 className="size-3.5" />
                            )}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ReadingGroupModal
        open={modalOpen}
        initial={editing}
        onClose={() => setModalOpen(false)}
        onSaved={() => {
          qc.invalidateQueries({ queryKey: queryKeys.sopTracker.readingGroups.all() });
          setModalOpen(false);
        }}
      />

      <Modal
        open={!!deleteTarget}
        onClose={() => { setDeleteTarget(null); setDeleteError(null); }}
        title="Delete Reading Group"
      >
        <p className="text-sm text-muted-foreground">
          Are you sure you want to delete <strong>{deleteTarget?.name}</strong>? This
          cannot be undone. Groups with readers or documents assigned must have those
          removed first.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {deleteError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => { setDeleteTarget(null); setDeleteError(null); }}
            disabled={isDeleting}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleDeleteConfirm}
            disabled={isDeleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {isDeleting && <Loader2 className="size-3.5 animate-spin" />}
            Delete
          </button>
        </div>
      </Modal>
    </div>
  );
}

function ReadingGroupModal({
  open,
  initial,
  onClose,
  onSaved,
}: {
  open: boolean;
  initial: ReadingGroupListItem | null;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [name, setName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setName(initial?.name ?? "");
      setError(null);
    }
  }, [open, initial]);

  async function submit() {
    if (!name.trim()) {
      setError("Name is required.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      if (initial) {
        await updateReadingGroup(initial.id, name.trim());
      } else {
        await createReadingGroup(name.trim());
      }
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save group.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={initial ? "Rename Reading Group" : "New Reading Group"}
    >
      <div className="space-y-4">
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="space-y-1.5">
          <label className="text-xs font-medium text-muted-foreground">
            Name <span className="text-destructive">*</span>
          </label>
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Lab Technicians"
            disabled={submitting}
            autoFocus
            onKeyDown={(e) => {
              if (e.key === "Enter") submit();
            }}
          />
        </div>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="outline" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button size="sm" onClick={submit} disabled={submitting}>
            {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
            {initial ? "Save" : "Create"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
