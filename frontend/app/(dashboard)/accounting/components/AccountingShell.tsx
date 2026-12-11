"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, Keyboard } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { fetchJournals } from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import { AccountingSearch } from "./AccountingSearch";
import { useAccountingShortcuts } from "./useAccountingShortcuts";

const CASH_BANK_JOURNAL_TYPES = new Set(["bank", "cash"]);

const SHORTCUTS: { keys: string; label: string }[] = [
  { keys: "Alt + B", label: "Open the bank account" },
  { keys: "Alt + A", label: "Chart of Accounts" },
  { keys: "Alt + J", label: "Journal Entries" },
  { keys: "Alt + I", label: "Customer Invoices" },
  { keys: "Ctrl / ⌘ + K", label: "Search accounting" },
  { keys: "?", label: "Show this help" },
];

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

/**
 * Client wrapper mounted inside the accounting layout. Renders the always-visible
 * global search bar + shortcuts help, owns their open state, and wires up the
 * keyboard shortcuts so every accounting page inherits them.
 */
export function AccountingShell({ children }: { children: React.ReactNode }) {
  const [searchOpen, setSearchOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);

  const { data: journals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: () => fetchJournals(),
    staleTime: 5 * 60 * 1000,
  });

  const bankAccountId = useMemo(() => {
    const bank = journals.find(
      (j) => CASH_BANK_JOURNAL_TYPES.has(j.type) && j.default_debit_account_id,
    );
    return bank?.default_debit_account_id ?? null;
  }, [journals]);

  useAccountingShortcuts({
    onSearch: () => setSearchOpen(true),
    onHelp: () => setHelpOpen(true),
    bankAccountId,
  });

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Global search toolbar — visible on every accounting page */}
      <div className="flex h-12 shrink-0 items-center gap-3 border-b border-border bg-card/60 px-4 sm:px-6">
        <button
          type="button"
          onClick={() => setSearchOpen(true)}
          className="flex h-9 w-full max-w-md items-center gap-2 rounded-md border border-input bg-background px-3 text-sm text-muted-foreground transition-colors hover:border-ring hover:text-foreground"
        >
          <Search className="size-4 shrink-0" />
          <span className="flex-1 text-left">Search invoices, bills, accounts, partners…</span>
          <kbd className="hidden items-center rounded border border-border bg-muted px-1.5 py-px font-mono text-[10px] sm:inline-flex">
            {isMac ? "⌘" : "Ctrl"} K
          </kbd>
        </button>
        <button
          type="button"
          onClick={() => setHelpOpen(true)}
          aria-label="Keyboard shortcuts"
          title="Keyboard shortcuts"
          className="ml-auto flex size-9 items-center justify-center rounded-md border border-input text-muted-foreground transition-colors hover:text-foreground"
        >
          <Keyboard className="size-4" />
        </button>
      </div>

      {/* Page content */}
      <div className="min-h-0 flex-1">{children}</div>

      <AccountingSearch open={searchOpen} onClose={() => setSearchOpen(false)} />
      <Modal open={helpOpen} onClose={() => setHelpOpen(false)} title="Keyboard shortcuts">
        <ul className="space-y-2.5">
          {SHORTCUTS.map((s) => (
            <li key={s.keys} className="flex items-center justify-between gap-4 text-sm">
              <span className="text-foreground">{s.label}</span>
              <kbd className="inline-flex items-center rounded border border-border bg-muted px-2 py-0.5 font-mono text-xs text-muted-foreground">
                {s.keys}
              </kbd>
            </li>
          ))}
        </ul>
      </Modal>
    </div>
  );
}
