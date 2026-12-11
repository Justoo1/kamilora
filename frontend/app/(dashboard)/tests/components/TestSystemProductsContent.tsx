"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Search, X } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { getSpeciesList } from "@/lib/hr";
import {
  getTestSystemProducts,
  searchProductOptions,
  updateTestSystemProduct,
  type ProductOption,
} from "@/lib/test-management";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Dash, Panel, Row, Table, Td, Th, inputClass } from "./config-ui";
import { EmptyState, ErrorState, TableSkeleton } from "./shared";

/**
 * Which products in the catalogue are live animals (NAP-212). Receiving a
 * flagged product creates colony records instead of plain stock, so the
 * species has to be known before the first receipt.
 *
 * Only the flagged products are listed. The catalogue used to be loaded whole
 * (hundreds of rows, page after page) so a flag could be ticked on one of
 * them; now a product is found by name and added (Nii, 2026-10-06).
 */
export function TestSystemProductsContent() {
  const qc = useQueryClient();
  const perms = useAppPermissions("test_management");
  const canEdit = perms.has("configure");
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 250);
    return () => clearTimeout(t);
  }, [query]);

  const flagged = useQuery({ queryKey: queryKeys.testManagement.products(), queryFn: getTestSystemProducts });
  const species = useQuery({ queryKey: queryKeys.hr.species(), queryFn: () => getSpeciesList() });
  const matches = useQuery({
    queryKey: queryKeys.testManagement.productOptions(debounced),
    queryFn: () => searchProductOptions(debounced),
    enabled: debounced.length >= 2,
  });

  const save = useMutation({
    mutationFn: ({ id, changes }: { id: string; changes: Parameters<typeof updateTestSystemProduct>[1] }) =>
      updateTestSystemProduct(id, changes),
    onSuccess: () => {
      setError(null);
      qc.invalidateQueries({ queryKey: queryKeys.testManagement.products() });
      qc.invalidateQueries({ queryKey: queryKeys.testManagement.productOptions(debounced) });
    },
    onError: (e: unknown) => setError(e instanceof Error ? e.message : "Could not save that."),
  });

  const rows = flagged.data ?? [];
  const results = (matches.data ?? []).filter((p) => !p.is_test_system);

  return (
    <Panel
      title="Test System Products"
      hint="Products in the catalogue that are live animals. Receiving one creates colony records."
    >
      {canEdit ? (
        <div className="relative mb-4 max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            aria-label="Find a product to add"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Find a product to add…"
            className="h-10 w-full rounded-lg border border-border bg-background pl-9 pr-3 text-sm"
          />
          {debounced.length >= 2 ? (
            <div className="absolute z-10 mt-1 w-full overflow-hidden rounded-xl border border-border bg-card shadow-lg">
              {matches.isLoading ? (
                <div className="flex items-center gap-2 px-3 py-2 text-sm text-muted-foreground">
                  <Loader2 className="size-4 animate-spin" /> Searching…
                </div>
              ) : results.length === 0 ? (
                <div className="px-3 py-2 text-sm text-muted-foreground">
                  {matches.data?.length ? "Already listed below." : "No product by that name."}
                </div>
              ) : (
                <ul role="listbox" aria-label="Matching products" className="max-h-64 overflow-y-auto">
                  {results.map((p) => (
                    <li key={p.id} role="option" aria-selected={false}>
                      <button
                        type="button"
                        onClick={() => {
                          save.mutate({ id: p.id, changes: { is_test_system: true } });
                          setQuery("");
                        }}
                        className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-muted"
                      >
                        <span>
                          {p.name}
                          {p.default_code ? <span className="ml-2 text-xs text-muted-foreground">{p.default_code}</span> : null}
                        </span>
                        <span className="text-xs font-medium text-primary">Add</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <div className="mb-3">
          <ErrorState message={error} />
        </div>
      ) : null}
      {flagged.isLoading ? <TableSkeleton /> : null}
      {flagged.isError ? <ErrorState message="Test system products could not be loaded." /> : null}
      {flagged.data && rows.length === 0 ? (
        <EmptyState title="No test system products yet" detail="Find a product above and add it." />
      ) : null}

      {rows.length > 0 ? (
        <Table
          head={
            <>
              <Th>Product</Th>
              <Th className="w-56">Species</Th>
              <Th className="w-36">Sex</Th>
              <Th className="w-24 text-right">
                <span className="sr-only">Actions</span>
              </Th>
            </>
          }
        >
          {rows.map((product) => (
            <Row key={product.id}>
              <Td className="font-medium text-foreground">
                {product.name}
                {product.default_code ? <span className="ml-2 text-xs text-muted-foreground">{product.default_code}</span> : null}
                {!product.species_id ? (
                  <span className="ml-2 rounded-full bg-amber-500/10 px-2 py-0.5 text-xs text-amber-700 dark:text-amber-400">
                    Species needed
                  </span>
                ) : null}
              </Td>
              <Td>
                {canEdit ? (
                  <select
                    aria-label={`Species for ${product.name}`}
                    value={product.species_id ?? ""}
                    disabled={save.isPending}
                    onChange={(e) => save.mutate({ id: product.id, changes: { species_id: e.target.value || null } })}
                    className={`${inputClass} w-full`}
                  >
                    <option value="">Pick a species</option>
                    {(species.data ?? []).map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </select>
                ) : (
                  product.species?.name ?? <Dash />
                )}
              </Td>
              <Td>
                {canEdit ? (
                  <select
                    aria-label={`Sex for ${product.name}`}
                    value={product.sex ?? ""}
                    disabled={save.isPending}
                    onChange={(e) =>
                      save.mutate({ id: product.id, changes: { sex: (e.target.value || null) as "male" | "female" | null } })
                    }
                    className={`${inputClass} w-full`}
                  >
                    <option value="">—</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                  </select>
                ) : (
                  <span className="capitalize">{product.sex ?? <Dash />}</span>
                )}
              </Td>
              <Td className="text-right">
                {canEdit ? (
                  <button
                    type="button"
                    aria-label={`Remove ${product.name} from test systems`}
                    title="Remove from test systems"
                    // Clearing the flag clears what it carried: a species left
                    // on an unflagged product is read by nothing.
                    onClick={() =>
                      save.mutate({ id: product.id, changes: { is_test_system: false, species_id: null, sex: null } })
                    }
                    className="rounded-lg p-1.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                  >
                    <X className="size-4" />
                  </button>
                ) : null}
              </Td>
            </Row>
          ))}
        </Table>
      ) : null}
    </Panel>
  );
}

export type { ProductOption };
