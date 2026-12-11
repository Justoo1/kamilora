"use client";

import { useState, useEffect, useCallback, useMemo } from "react";
import Link from "next/link";
import { AlertCircle, Coins, Loader2 } from "lucide-react";
import { Breadcrumbs, EmptyState, ListTable, Td, Th, Tr } from "@/components/erp";
import {
  fetchValuationAccounts,
  fetchValuationCategories,
  VALUATION_ACCOUNT_FIELDS,
  type CategoryValuation,
  type ValuationAccountOption,
} from "@/lib/inventory";
import { INVENTORY_CRUMB } from "@/lib/inventory-crumbs";

/**
 * Which categories value their stock, and into which accounts.
 *
 * **Read-only, on purpose.** These fields are edited on the category itself —
 * Odoo keeps them on `product.category` and so do we, where they sit beside the
 * costing method that goes with them and appear only once valuation is
 * Automated. Two screens writing one column meant the same setting could be
 * changed from two places with different surrounding context, and only one of
 * them showed what turning it on implied.
 *
 * What is left here is the thing the category form cannot do: every category at
 * once, so a gap in the setup is visible without opening fifteen records.
 */
export default function StockValuationPage() {
  const [categories, setCategories] = useState<CategoryValuation[]>([]);
  const [accounts, setAccounts] = useState<ValuationAccountOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [cats, accs] = await Promise.all([
        fetchValuationCategories(),
        fetchValuationAccounts(),
      ]);
      setCategories(cats);
      setAccounts(accs);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Failed to load valuation settings.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const accountById = useMemo(
    () => new Map(accounts.map((a) => [a.id, a])),
    [accounts],
  );

  /** The code, because a column of full account names is unreadable at seven
   *  across. The name is on the cell for anyone who needs it. */
  function accountCell(id: string | null) {
    if (!id) return <span className="text-muted-foreground">—</span>;
    const account = accountById.get(id);
    if (!account) return <span className="text-muted-foreground">—</span>;
    return (
      <span
        className="font-mono text-xs text-foreground"
        title={`${account.code} · ${account.name}`}
      >
        {account.code}
      </span>
    );
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-border bg-card px-6 py-3 shrink-0">
        <Breadcrumbs className="flex-1" trail={[INVENTORY_CRUMB]} current="Valuation Accounts" />
        <Link
          href="/products/config/categories"
          className="shrink-0 text-[13px] font-medium text-primary hover:underline"
        >
          Edit on Product Categories
        </Link>
      </div>

      <div className="flex-1 overflow-auto">
        {error && (
          <div className="flex items-center gap-2 border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-16 text-muted-foreground">
            <Loader2 className="size-5 animate-spin" />
          </div>
        ) : (
          <div className="px-6 py-5">
            <p className="mb-4 max-w-prose text-xs text-muted-foreground">
              Every category at once, so a category set to post with an account
              missing is visible without opening each one. Change any of it on
              the category itself — turning valuation on decides what{" "}
              <em>future</em> movements post, and never rewrites what already
              happened.
            </p>

            {categories.length === 0 ? (
              <EmptyState
                icon={<Coins className="size-5 text-muted-foreground" />}
                title="No product categories yet"
                hint="Categories carry the valuation settings, so there is nothing to show until one exists."
              />
            ) : (
              <div className="overflow-x-auto rounded-md border border-border">
                <ListTable
                  head={
                    <>
                      <Th>Category</Th>
                      <Th>Inventory Valuation</Th>
                      {VALUATION_ACCOUNT_FIELDS.map((field) => (
                        <Th key={field.key}>{field.label}</Th>
                      ))}
                    </>
                  }
                >
                  {categories.map((category) => (
                    <Tr key={category.id}>
                      <Td className="font-medium text-foreground">
                        {category.complete_name ?? category.name}
                      </Td>
                      <Td>
                        {/* Odoo's own two words. "Off" would read as broken
                            rather than as a deliberate periodic setup. */}
                        {category.stock_valuation ? (
                          <span className="rounded-md bg-emerald-100 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300">
                            Automated
                          </span>
                        ) : (
                          <span className="text-[13px] text-muted-foreground">
                            Manual
                          </span>
                        )}
                      </Td>
                      {VALUATION_ACCOUNT_FIELDS.map((field) => (
                        <Td key={field.key}>
                          {/* Manual posts nothing, so a blank is the correct
                              answer rather than a gap to chase. */}
                          {category.stock_valuation ? (
                            accountCell(category[field.key])
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </Td>
                      ))}
                    </Tr>
                  ))}
                </ListTable>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
