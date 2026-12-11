"use client";

/**
 * Grading scales: the grade bands a class's subject totals are graded on.
 * One is the school's default; a grade level can use its own (Primary on
 * A–F, JHS on 1–9). A row opens the scale's form. The default scale can't
 * be deleted (make another the default first).
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  FilterInput,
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
import {
  EXM_LIMITS,
  deleteGradingScale,
  formatMark,
  listGradingScales,
  type GradingScaleListItem,
} from "@/lib/exams";
import { nextSort, sortRows, type SortDir } from "@/lib/list-sort";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

const FILTER_DEFAULTS = { q: "", sort: "", dir: "asc" as SortDir };

/** "A1 75–100 · B2 70–74.99 · …", the bands in one line. */
export function bandSummary(scale: GradingScaleListItem): string {
  return scale.bands
    .map((b) => `${b.grade} ${formatMark(b.min_score)}–${formatMark(b.max_score)}`)
    .join(" · ");
}

function GradingScaleInner() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const canConfigure = useAppPermissions("exams").has("configure");
  const [toDelete, setToDelete] = useState<GradingScaleListItem | null>(null);

  const { data: scales, error } = useQuery({
    queryKey: queryKeys.exams.scales.list(),
    queryFn: listGradingScales,
  });

  const sortState = { sort: filters.sort, dir: filters.dir };
  const rows = useMemo(() => {
    const q = filters.q.trim().toLowerCase();
    const matched = (scales ?? []).filter(
      (s) =>
        !q ||
        s.name.toLowerCase().includes(q) ||
        (s.description ?? "").toLowerCase().includes(q),
    );
    if (!filters.sort) return matched;
    return sortRows(matched, { sort: filters.sort, dir: filters.dir }, {
      name: (s) => s.name,
      bands: (s) => s.bands.length,
      grade_levels: (s) => s.grade_levels.length,
      is_default: (s) => s.is_default,
      show_aggregate: (s) => s.show_aggregate,
    });
  }, [scales, filters.q, filters.sort, filters.dir]);

  const onSort = (field: string) => setFilters(nextSort(sortState, field));

  const deleteMutation = useMutation({
    mutationFn: (id: string) => deleteGradingScale(id),
    onSuccess: () => {
      setToDelete(null);
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.scales.all() });
      queryClient.invalidateQueries({ queryKey: queryKeys.exams.settings() });
      toast("Deleted");
    },
  });

  return (
    <>
      <ListPage
        title="Grading scales"
        crumbs={[{ label: "Exams", href: "/exams" }]}
        actions={
          canConfigure ? (
            <PrimaryButton onClick={() => router.push("/exams/config/grading-scales/new")}>
              New Scale
            </PrimaryButton>
          ) : undefined
        }
        filters={
          <FilterInput
            type="search"
            placeholder="Search by name…"
            aria-label="Search grading scales"
            maxLength={EXM_LIMITS.search}
            value={filters.q}
            onChange={(e) => setFilters({ q: e.target.value })}
          />
        }
      >
        {error && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {formErrorFrom(error, "Couldn't load the grading scales.")}
          </div>
        )}
        <p className="border-b border-border px-6 py-2.5 text-[13px] text-muted-foreground">
          A grade level&apos;s classes are graded on the scale it is linked to, or on the default
          scale when it has none.
        </p>
        <ListTable
          minWidth="min-w-[960px]"
          head={
            <>
              <SortableTh field="name" state={sortState} onSort={onSort}>Name</SortableTh>
              <SortableTh field="bands" state={sortState} onSort={onSort}>Bands</SortableTh>
              <SortableTh field="grade_levels" state={sortState} onSort={onSort}>
                Grade levels
              </SortableTh>
              <SortableTh field="show_aggregate" state={sortState} onSort={onSort}>
                Aggregate
              </SortableTh>
              <SortableTh field="is_default" state={sortState} onSort={onSort}>Default</SortableTh>
              <Th className="w-0"><span className="sr-only">Actions</span></Th>
            </>
          }
        >
          {rows.map((s) => {
            const summary = bandSummary(s);
            const levels = s.grade_levels.map((g) => g.name).join(", ");
            return (
              <Tr key={s.id} onClick={() => router.push(`/exams/config/grading-scales/${s.id}`)}>
                <Td className="max-w-[16rem]">
                  <p className="truncate font-medium" title={s.name}>{s.name}</p>
                  {s.description && (
                    <p className="truncate text-xs text-muted-foreground" title={s.description}>
                      {s.description}
                    </p>
                  )}
                </Td>
                <Td className="max-w-[24rem] truncate text-[13px]" title={summary}>
                  {s.bands.length} · {summary}
                </Td>
                <Td className="max-w-[14rem] truncate" title={levels || undefined}>
                  {levels || <span className="text-muted-foreground">None</span>}
                </Td>
                <Td>
                  {s.show_aggregate ? (
                    <StatusPill tone="info">Shown</StatusPill>
                  ) : (
                    <span className="text-muted-foreground">No</span>
                  )}
                </Td>
                <Td>{s.is_default && <StatusPill tone="good">Default</StatusPill>}</Td>
                <Td>
                  {canConfigure && (
                    <button
                      type="button"
                      aria-label={`Delete ${s.name}`}
                      title={
                        s.is_default
                          ? "The default scale can't be deleted. Make another scale the default first."
                          : "Delete"
                      }
                      disabled={s.is_default}
                      onClick={(e) => {
                        e.stopPropagation();
                        deleteMutation.reset();
                        setToDelete(s);
                      }}
                      className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-destructive disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  )}
                </Td>
              </Tr>
            );
          })}
          {rows.length === 0 && (
            <Tr>
              <Td colSpan={6} align="center">
                <span className="text-muted-foreground">
                  {scales === undefined && !error
                    ? "Loading grading scales…"
                    : filters.q
                      ? "No grading scale matches this search."
                      : "No grading scales yet."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete ${toDelete?.name ?? "grading scale"}?`}
        message={
          toDelete && toDelete.grade_levels.length > 0
            ? `${toDelete.grade_levels.map((g) => g.name).join(", ")} will be graded on the default scale instead.`
            : "The scale is removed for good."
        }
        confirmLabel="Delete"
        destructive
        pending={deleteMutation.isPending}
        error={deleteMutation.error ?? undefined}
        onConfirm={() => toDelete && deleteMutation.mutate(toDelete.id)}
        onCancel={() => setToDelete(null)}
      />
    </>
  );
}

export function GradingScaleList() {
  return (
    <PermissionGate appId="exams" action="read" fallback={<AccessDenied />}>
      <GradingScaleInner />
    </PermissionGate>
  );
}
