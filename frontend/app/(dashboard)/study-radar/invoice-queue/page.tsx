"use client";

/**
 * The finance work queue: every billing container waiting to be invoiced.
 *
 * A container reaches this list when its study passes the status it bills at.
 * That rule is evaluated on the server from two facts — the study's status
 * sequence and whether an invoice already exists — so every row here can be
 * explained. The legacy equivalent worked it out by matching invoice subtotals
 * and parsing invoice label text, which meant nobody could say why any
 * particular study was or was not on the list.
 *
 * Selection is per study, not across studies: one run raises one invoice, and
 * an invoice belongs to one customer for one study.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Receipt } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { fetchAccounts, fetchJournals } from "@/lib/accounting";
import { queryKeys } from "@/lib/query-keys";
import {
  fetchInvoiceQueue,
  formatMoney,
  generateStudyInvoice,
  type WorkQueueItem,
} from "@/lib/study-radar";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

interface StudyGroup {
  studyId: string;
  studyNumber: string | null;
  studyTitle: string;
  currency: string;
  rows: WorkQueueItem[];
}

function groupByStudy(items: WorkQueueItem[]): StudyGroup[] {
  const groups = new Map<string, StudyGroup>();
  for (const item of items) {
    const existing = groups.get(item.study_id);
    if (existing) {
      existing.rows.push(item);
    } else {
      groups.set(item.study_id, {
        studyId: item.study_id,
        studyNumber: item.study_number,
        studyTitle: item.study_title,
        currency: item.currency,
        rows: [item],
      });
    }
  }
  return [...groups.values()];
}

function InvoiceDialog({
  group,
  selected,
  pending,
  error,
  onCancel,
  onSubmit,
}: {
  group: StudyGroup;
  selected: Set<string>;
  pending: boolean;
  error: unknown;
  onCancel: () => void;
  onSubmit: (data: {
    journal_id: string;
    account_id: string;
    invoice_date: string;
    post: boolean;
  }) => void;
}) {
  const [journalId, setJournalId] = useState("");
  const [accountId, setAccountId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState(today());
  const [post, setPost] = useState(true);

  // Narrowed to sales journals and income accounts client-side: the accounting
  // endpoints do not filter, and offering a bank journal here would post the
  // study's revenue somewhere it does not belong.
  const { data: allJournals = [] } = useQuery({
    queryKey: queryKeys.accounting.journals(),
    queryFn: fetchJournals,
  });
  const { data: allAccounts = [] } = useQuery({
    queryKey: queryKeys.accounting.accounts(),
    queryFn: fetchAccounts,
  });
  const journals = allJournals.filter((j) => j.type === "sales");
  const accounts = allAccounts.filter(
    (a) => a.type === "income" && a.is_active,
  );

  const chosen = group.rows.filter((r) => selected.has(r.container_id));
  const total = chosen.reduce((sum, r) => sum + Number(r.amount_to_invoice), 0);
  const ready = journalId !== "" && accountId !== "" && chosen.length > 0;

  return (
    <Modal
      open
      onClose={onCancel}
      title={`Invoice ${group.studyNumber ?? group.studyTitle}`}
      maxWidth="max-w-lg"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ready || pending) return;
          onSubmit({
            journal_id: journalId,
            account_id: accountId,
            invoice_date: invoiceDate,
            post,
          });
        }}
      >
        <div className="rounded-md border border-border bg-muted/40 p-3">
          <p className="text-xs font-medium text-muted-foreground">
            {chosen.length} container(s), one invoice
          </p>
          <ul className="mt-1 space-y-0.5">
            {chosen.map((row) => (
              <li
                key={row.container_id}
                className="flex justify-between gap-3 text-sm"
              >
                <span className="text-foreground">{row.name}</span>
                <span className="tabular-nums text-muted-foreground">
                  {formatMoney(row.amount_to_invoice, group.currency)}
                </span>
              </li>
            ))}
          </ul>
          <div className="mt-2 flex justify-between border-t border-border pt-2 text-sm font-semibold">
            <span className="text-foreground">Total</span>
            <span className="tabular-nums text-foreground">
              {formatMoney(total.toFixed(2), group.currency)}
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1.5">
            <label
              htmlFor="sr-inv-journal"
              className="text-xs font-medium text-muted-foreground"
            >
              Journal <span className="text-destructive">*</span>
            </label>
            <select
              id="sr-inv-journal"
              value={journalId}
              onChange={(e) => setJournalId(e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">Choose…</option>
              {journals.map((journal) => (
                <option key={journal.id} value={journal.id}>
                  {journal.code} — {journal.name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1.5">
            <label
              htmlFor="sr-inv-account"
              className="text-xs font-medium text-muted-foreground"
            >
              Revenue account <span className="text-destructive">*</span>
            </label>
            <select
              id="sr-inv-account"
              value={accountId}
              onChange={(e) => setAccountId(e.target.value)}
              className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="">Choose…</option>
              {accounts.map((account) => (
                <option key={account.id} value={account.id}>
                  {account.code} — {account.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="space-y-1.5">
          <label
            htmlFor="sr-inv-date"
            className="text-xs font-medium text-muted-foreground"
          >
            Invoice date
          </label>
          <Input
            id="sr-inv-date"
            type="date"
            value={invoiceDate}
            onChange={(e) => setInvoiceDate(e.target.value)}
            className="h-9"
          />
        </div>

        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            checked={post}
            onChange={(e) => setPost(e.target.checked)}
            className="mt-0.5"
          />
          <span className="text-muted-foreground">
            Post it straight away. Posting is what makes an invoice count towards
            the study&apos;s revenue — a draft is a proposal, and is deliberately
            not counted.
          </span>
        </label>

        {error != null && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{messageFor(error)}</span>
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button
            type="button"
            variant="outline"
            onClick={onCancel}
            disabled={pending}
          >
            Cancel
          </Button>
          <Button type="submit" disabled={!ready || pending}>
            {pending ? "Raising…" : "Raise invoice"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function InvoiceQueuePage() {
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [billing, setBilling] = useState<StudyGroup | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const { data: items = [], isLoading } = useQuery({
    queryKey: queryKeys.studyRadar.invoiceQueue(),
    queryFn: fetchInvoiceQueue,
  });

  const groups = useMemo(() => groupByStudy(items), [items]);

  // Client-side: the whole queue is one fetch already, and a finance user
  // typing a study number wants it narrowed as they type, not after a round
  // trip.
  const visibleGroups = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return groups;
    return groups.filter((group) =>
      (group.studyNumber ?? "").toLowerCase().includes(needle),
    );
  }, [groups, search]);

  const raise = useMutation({
    mutationFn: ({
      group,
      data,
    }: {
      group: StudyGroup;
      data: {
        journal_id: string;
        account_id: string;
        invoice_date: string;
        post: boolean;
      };
    }) =>
      generateStudyInvoice(group.studyId, {
        ...data,
        container_ids: group.rows
          .filter((r) => selected.has(r.container_id))
          .map((r) => r.container_id),
      }),
    onSuccess: (result) => {
      setBanner(
        `Invoice ${result.invoice_number} raised for ${result.container_ids.length} container(s).`,
      );
      setBilling(null);
      setSelected(new Set());
      queryClient.invalidateQueries({
        queryKey: queryKeys.studyRadar.invoiceQueue(),
      });
      queryClient.invalidateQueries({ queryKey: queryKeys.studyRadar.studies.all() });
    },
  });

  function toggle(containerId: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(containerId)) next.delete(containerId);
      else next.add(containerId);
      return next;
    });
  }

  return (
    <PermissionGate
      appId="study_radar"
      action="manage_invoice_schedule"
      fallback={
        <div className="p-8 text-center text-sm text-muted-foreground">
          Invoicing is restricted to the Invoice Schedule Manager role.
        </div>
      }
    >
      <div className="flex flex-1 flex-col gap-4 p-6">
        <div>
          <h1 className="text-lg font-semibold text-foreground">Invoice queue</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Billing stages whose study has reached the status they bill at, and
            that have not been invoiced yet.
          </p>
        </div>

        {banner && (
          <div className="flex items-start justify-between gap-3 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-700 dark:text-emerald-400">
            <span>{banner}</span>
            <button
              type="button"
              onClick={() => setBanner(null)}
              className="text-xs underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {groups.length > 0 && (
          <Input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by study number…"
            aria-label="Search by study number"
            className="h-9 max-w-xs"
          />
        )}

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Loading the queue…</p>
        ) : groups.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-1 py-20 text-center">
            <Receipt className="mb-1 h-6 w-6 text-muted-foreground" />
            <p className="text-sm text-foreground">Nothing is waiting to be invoiced</p>
            <p className="text-xs text-muted-foreground">
              Containers appear here as studies reach the statuses they bill at.
            </p>
          </div>
        ) : visibleGroups.length === 0 ? (
          <div className="flex flex-col items-center justify-center gap-1 py-20 text-center">
            <Receipt className="mb-1 h-6 w-6 text-muted-foreground" />
            <p className="text-sm text-foreground">No study matches “{search}”</p>
          </div>
        ) : (
          <div className="space-y-6">
            {visibleGroups.map((group) => {
              const chosen = group.rows.filter((r) =>
                selected.has(r.container_id),
              );
              const total = chosen.reduce(
                (sum, r) => sum + Number(r.amount_to_invoice),
                0,
              );
              return (
                <div
                  key={group.studyId}
                  className="overflow-hidden rounded-md border border-border"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border bg-muted/40 px-3 py-2">
                    <div className="min-w-0">
                      <Link
                        href={`/study-radar/studies/${group.studyId}`}
                        className="text-sm font-medium text-foreground hover:underline"
                      >
                        {group.studyNumber ?? "Unnumbered"} — {group.studyTitle}
                      </Link>
                      <p className="text-xs text-muted-foreground">
                        {group.rows.length} stage(s) ready
                      </p>
                    </div>
                    <Button
                      size="sm"
                      disabled={chosen.length === 0}
                      onClick={() => setBilling(group)}
                    >
                      Raise invoice
                      {chosen.length > 0 &&
                        ` · ${formatMoney(total.toFixed(2), group.currency)}`}
                    </Button>
                  </div>
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-border">
                        {["", "Stage", "Study status", "%", "Amount"].map(
                          (h, i) => (
                            <th
                              key={h || `spacer-${i}`}
                              scope="col"
                              className="px-3 py-2 text-left text-xs font-semibold text-muted-foreground"
                            >
                              {h}
                            </th>
                          ),
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {group.rows.map((row) => (
                        <tr
                          key={row.container_id}
                          className="border-b border-border last:border-0"
                        >
                          <td className="px-3 py-2">
                            <input
                              type="checkbox"
                              checked={selected.has(row.container_id)}
                              onChange={() => toggle(row.container_id)}
                              aria-label={`Select ${row.name}`}
                            />
                          </td>
                          <td className="px-3 py-2 text-sm text-foreground">
                            {row.name}
                          </td>
                          <td className="px-3 py-2 text-sm text-muted-foreground">
                            {row.status_name ?? "—"}
                          </td>
                          <td className="px-3 py-2 text-sm tabular-nums text-muted-foreground">
                            {row.percentage}%
                          </td>
                          <td className="px-3 py-2 text-sm tabular-nums text-foreground">
                            {formatMoney(row.amount_to_invoice, row.currency)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              );
            })}
          </div>
        )}

        {billing && (
          <InvoiceDialog
            key={billing.studyId}
            group={billing}
            selected={selected}
            pending={raise.isPending}
            error={raise.error}
            onCancel={() => {
              raise.reset();
              setBilling(null);
            }}
            onSubmit={(data) => raise.mutate({ group: billing, data })}
          />
        )}
      </div>
    </PermissionGate>
  );
}
