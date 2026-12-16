"use client";

/**
 * Programmes ("General Science", "Business"): a short config list the API
 * returns whole, searched on the server and sorted here (CB-16). A programme
 * a class uses can't be deleted; mark it inactive instead.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, Wand2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SetupPresetDialog } from "@/components/school/SetupPresetDialog";
import {
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  PrimaryButton,
  SortableTh,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { formErrorFrom } from "@/lib/api-errors";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { MAX_LEN, deleteProgramme, fetchProgrammes, type Programme } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

function ProgrammeListInner() {
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const queryClient = useQueryClient();
  const canConfigure = useAppPermissions("school").has("configure");
  const [toDelete, setToDelete] = useState<Programme | null>(null);
  const [presetOpen, setPresetOpen] = useState(false);
  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.school.programmes.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.subjects.all() });
  };

  const q = filters.q.trim();
  const { data, error, isFetching } = useQuery({
    queryKey: queryKeys.school.programmes.list(q),
    queryFn: () => fetchProgrammes(q || undefined),
    placeholderData: (prev) => prev,
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const all = data ?? [];
    if (!filters.sort) return all;
    return sortRows(all, { sort: filters.sort, dir: filters.dir }, {
      code: (p) => p.code,
      name: (p) => p.name,
      department: (p) => p.department ?? "",
      subjects: (p) => p.subjects.length,
      class_count: (p) => p.class_count,
      is_active: (p) => p.is_active,
    });
  }, [data, filters.sort, filters.dir]);

  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteProgramme(id),
    onSuccess: () => {
      setToDelete(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.school.programmes.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.school.subjects.all() });
      toast("Deleted");
    },
  });

  return (
    <>
      <ListPage
        title="Programmes"
        crumbs={[{ label: "School", href: "/school" }]}
        actions={
          canConfigure ? (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton
                onClick={() => setPresetOpen(true)}
                title="Add Ghana's programmes and their subjects for your school"
              >
                <Wand2 className="size-3.5" />
                Fill in for me
              </GhostButton>
              <Link href="/school/config/programmes/new">
                <PrimaryButton>New Programme</PrimaryButton>
              </Link>
            </div>
          ) : undefined
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search by code, name or department…"
            aria-label="Search programmes"
            maxLength={MAX_LEN.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
        footer={
          <span className="text-[13px] tabular-nums text-muted-foreground" aria-live="polite">
            {data === undefined
              ? isFetching
                ? "Loading…"
                : ""
              : `${rows.length} programme${rows.length === 1 ? "" : "s"}${q ? " matching" : ""}`}
          </span>
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the programmes.")}
          </div>
        )}
        <ListTable
          minWidth="min-w-[820px]"
          head={
            <>
              <SortableTh field="code" state={sortState} onSort={onSort}>Code</SortableTh>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="department" state={sortState} onSort={onSort}>Department</SortableTh>
              <SortableTh field="subjects" state={sortState} onSort={onSort} align="right">
                Subjects
              </SortableTh>
              <SortableTh field="class_count" state={sortState} onSort={onSort} align="right">
                Classes
              </SortableTh>
              <SortableTh field="is_active" state={sortState} onSort={onSort}>Status</SortableTh>
              {canConfigure && <Th className="w-0"><span className="sr-only">Actions</span></Th>}
            </>
          }
        >
          {rows.map((p) => (
            <Tr key={p.id}>
              <Td className="font-mono text-[13px]">
                <Link href={`/school/config/programmes/${p.id}`} className="hover:underline">
                  {p.code}
                </Link>
              </Td>
              <Td className="max-w-[18rem] truncate" title={p.name}>
                <Link href={`/school/config/programmes/${p.id}`} className="text-primary hover:underline">
                  {p.name}
                </Link>
              </Td>
              <Td className="max-w-[14rem] truncate text-muted-foreground" title={p.department ?? undefined}>
                {p.department || "—"}
              </Td>
              <Td align="right" className="tabular-nums">{p.subjects.length}</Td>
              <Td align="right" className="tabular-nums">{p.class_count}</Td>
              <Td>
                {p.is_active ? (
                  <StatusPill tone="good">Active</StatusPill>
                ) : (
                  <StatusPill tone="neutral">Inactive</StatusPill>
                )}
              </Td>
              {canConfigure && (
                <Td>
                  <button
                    type="button"
                    aria-label={`Delete ${p.name}`}
                    title={
                      p.class_count > 0
                        ? `Used by ${p.class_count} class${p.class_count === 1 ? "" : "es"}. Mark it inactive instead.`
                        : "Delete"
                    }
                    disabled={p.class_count > 0}
                    onClick={() => {
                      deleteMutation.reset();
                      setToDelete(p);
                    }}
                    className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </Td>
              )}
            </Tr>
          ))}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={canConfigure ? 7 : 6} align="center">
                <span className="text-muted-foreground">
                  {data === undefined
                    ? "Loading programmes…"
                    : q
                      ? "No programme matches this search."
                      : "No programmes yet."}
                </span>
                {data?.length === 0 && !q && canConfigure && (
                  <div className="mt-3 flex justify-center">
                    <PrimaryButton onClick={() => setPresetOpen(true)}>
                      <Wand2 className="size-3.5" />
                      Fill in the programmes for me
                    </PrimaryButton>
                  </div>
                )}
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "programme"}?`}
        message="The programme is removed for good; its subjects stay. A programme a class uses can't be deleted."
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
      <SetupPresetDialog
        open={presetOpen}
        onClose={() => setPresetOpen(false)}
        kind="programmes"
        title="Fill in the programmes"
        onDone={invalidate}
      />
    </>
  );
}

export function ProgrammeList() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <ProgrammeListInner />
    </PermissionGate>
  );
}
