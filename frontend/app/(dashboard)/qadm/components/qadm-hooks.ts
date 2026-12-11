"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  getTransitionOptions,
  type QadmTransitionKind,
  type TransitionOption,
} from "@/lib/qadm";
import { queryKeys } from "@/lib/query-keys";
import { listUserDirectory } from "@/lib/user-directory";
import type { SearchableSelectOption } from "@/components/shared/SearchableSelect";

/**
 * The one user source for every QADM picker (QADM-BUG-18).
 *
 * Pickers used to read the directory three different ways (active only, all,
 * role-scoped), so the same field listed different people on different
 * screens. Every assignee/owner/auditor picker now uses this: the full
 * directory for *names* (so a since-deactivated owner still shows by name),
 * and active users for *choices*, plus whoever is already selected. The
 * DM/QA/SD owner pickers stay role-scoped on purpose — they must hold that
 * review permission — and say so under the field.
 */
export function useQadmUsers() {
  const { data: users = [], isLoading } = useQuery({
    queryKey: queryKeys.users.directory(false),
    queryFn: () => listUserDirectory(),
    staleTime: 5 * 60 * 1000,
  });

  return useMemo(() => {
    const names = new Map(users.map((u) => [u.id, u.full_name || u.email]));
    const userName = (id: string | null | undefined, empty = "Unassigned") =>
      id ? (names.get(id) ?? "Unknown user") : empty;
    /** Active users, plus `currentId` when it is an inactive user already set. */
    const options = (currentId?: string | null, emptyLabel = "Unassigned"): SearchableSelectOption[] => [
      { value: "", label: emptyLabel },
      ...users
        .filter((u) => u.active || u.id === currentId)
        .map((u) => ({ value: u.id, label: u.full_name || u.email }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    ];
    return { users, userName, options, isLoading };
  }, [users, isLoading]);
}

/**
 * Which moves the record's state allows right now, from the backend's own
 * state machine (`GET /qadm/<kind>/<id>/transitions`). `blocked(target)` is
 * the reason a button must be disabled, or null when it can be pressed —
 * checked *before* any reason or signature dialog opens (CB-29, QADM-BUG-07).
 */
export function useTransitionGuards(
  kind: QadmTransitionKind,
  id: string,
  queryKey: readonly unknown[],
  { enabled = true, extra = {} }: { enabled?: boolean; extra?: Record<string, string | undefined> } = {},
) {
  const { data = [] } = useQuery({
    queryKey,
    queryFn: () => getTransitionOptions(kind, id, extra),
    enabled,
    staleTime: 0,
  });
  return useMemo(() => {
    const byTarget = new Map<string, TransitionOption>(data.map((o) => [o.target, o]));
    /** The reason `target` is unavailable, or null if it is allowed. */
    const blocked = (target: string): string | null => {
      const option = byTarget.get(target);
      if (!option) return data.length ? "Not available from the current state." : null;
      return option.allowed ? null : option.reason;
    };
    return { options: data, blocked };
  }, [data]);
}
