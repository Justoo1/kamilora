"use client";

import { useEffect, useMemo, useState } from "react";
import { Loader2, Plus, Search, Trash2, UserPlus, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  listAllUsers,
  removeDocumentExternalUser,
  setDocumentExternalUsers,
  type ExternalUserSummary,
  type UserSummary,
} from "@/lib/sop-tracker";

/**
 * Manage the non-employee users granted read access to a document. The add
 * picker needs `users:read`; if that call is forbidden we degrade to view +
 * remove only.
 */
export function ExternalReadersSection({
  documentId,
  users,
  canEdit,
  onChanged,
}: {
  documentId: string;
  users: ExternalUserSummary[];
  canEdit: boolean;
  onChanged: () => Promise<void> | void;
}) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  async function remove(userId: string) {
    setBusyId(userId);
    setError(null);
    try {
      await removeDocumentExternalUser(documentId, userId);
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove reader.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4 max-w-2xl">
      <p className="text-xs text-muted-foreground">
        External readers are non-employee users granted read access to this document
        even when it isn&apos;t assigned through a reading group.
      </p>

      {error && <p className="text-xs text-destructive">{error}</p>}

      <div className="rounded-xl border border-border bg-card">
        <div className="flex items-center justify-between gap-2 px-4 py-2.5 border-b border-border bg-muted/30 rounded-t-xl">
          <h3 className="text-sm font-semibold text-foreground">
            {users.length} external reader{users.length !== 1 ? "s" : ""}
          </h3>
          {canEdit && !adding && (
            <Button size="sm" className="h-7 text-xs" onClick={() => setAdding(true)}>
              <UserPlus className="size-3.5 mr-1.5" />
              Add
            </Button>
          )}
        </div>

        {users.length === 0 ? (
          <p className="px-4 py-8 text-center text-xs text-muted-foreground">
            No external readers assigned.
          </p>
        ) : (
          <ul className="divide-y divide-border">
            {users.map((u) => (
              <li key={u.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                <span className="text-sm text-foreground truncate">{u.email}</span>
                {canEdit && (
                  <button
                    onClick={() => remove(u.id)}
                    disabled={busyId === u.id}
                    className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors"
                    aria-label="Remove"
                  >
                    {busyId === u.id ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Trash2 className="size-3.5" />
                    )}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      {canEdit && adding && (
        <AddExternalReader
          documentId={documentId}
          current={users}
          onClose={() => setAdding(false)}
          onAdded={async () => {
            setAdding(false);
            await onChanged();
          }}
        />
      )}
    </div>
  );
}

function AddExternalReader({
  documentId,
  current,
  onClose,
  onAdded,
}: {
  documentId: string;
  current: ExternalUserSummary[];
  onClose: () => void;
  onAdded: () => Promise<void>;
}) {
  const [allUsers, setAllUsers] = useState<UserSummary[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    listAllUsers()
      .then((users) => {
        if (!cancelled) setAllUsers(users);
      })
      .catch((err) => {
        if (!cancelled)
          setLoadError(
            err instanceof Error
              ? err.message
              : "Couldn't load users. You may lack user-management access.",
          );
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const currentIds = useMemo(() => new Set(current.map((u) => u.id)), [current]);

  const candidates = useMemo(() => {
    if (!allUsers) return [];
    const q = search.trim().toLowerCase();
    return allUsers
      .filter((u) => !currentIds.has(u.id))
      .filter((u) => !q || u.email.toLowerCase().includes(q) || (u.full_name?.toLowerCase().includes(q) ?? false));
  }, [allUsers, currentIds, search]);

  async function add(userId: string) {
    setSaving(true);
    setSaveError(null);
    try {
      // The endpoint replaces the full set, so send existing + the new one.
      const ids = [...current.map((u) => u.id), userId];
      await setDocumentExternalUsers(documentId, ids);
      await onAdded();
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to add reader.");
      setSaving(false);
    }
  }

  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="flex items-center justify-between gap-2 px-4 py-2.5 border-b border-border bg-muted/30 rounded-t-xl">
        <h3 className="inline-flex items-center gap-1.5 text-sm font-semibold text-foreground">
          <Plus className="size-4 text-primary" />
          Add external reader
        </h3>
        <button
          onClick={onClose}
          className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
          aria-label="Close"
        >
          <X className="size-3.5" />
        </button>
      </div>

      {loadError ? (
        <p className="px-4 py-6 text-center text-xs text-muted-foreground">{loadError}</p>
      ) : allUsers === null ? (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      ) : (
        <>
          <div className="p-3 border-b border-border">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search users by name or email…"
                className="pl-8 h-8 text-xs"
              />
            </div>
            {saveError && <p className="mt-2 text-xs text-destructive">{saveError}</p>}
          </div>
          <ul className="max-h-72 overflow-auto divide-y divide-border">
            {candidates.length === 0 ? (
              <li className="px-4 py-6 text-center text-xs text-muted-foreground">
                No matching users.
              </li>
            ) : (
              candidates.map((u) => (
                <li key={u.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                  <span className="min-w-0">
                    <span className="block text-sm text-foreground truncate">
                      {u.full_name || u.email}
                    </span>
                    {u.full_name && (
                      <span className="block text-xs text-muted-foreground truncate">
                        {u.email}
                      </span>
                    )}
                  </span>
                  <Button
                    size="sm"
                    variant="outline"
                    className="h-7 text-xs"
                    disabled={saving}
                    onClick={() => add(u.id)}
                  >
                    Add
                  </Button>
                </li>
              ))
            )}
          </ul>
        </>
      )}
    </div>
  );
}
