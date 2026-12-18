"use client";

/**
 * Fees → Reports → Online payouts (`/fees/reports/payouts`): what the
 * gateway paid into the school's bank, payout by payout, matched with the
 * payments it covered, and the clearing account's balance (money taken
 * online and not yet paid out).
 *
 * "Record payout" (`settle`) books one: Dr the bank (what arrived) and Dr
 * gateway charges / Cr clearing. The amounts are filled in from the payout
 * but are the bursar's to confirm against the bank statement. A recorded
 * payout can be undone, with a reason, which removes its journal entry.
 */

import { useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  ErpInput,
  Field,
  FilterInput,
  GhostButton,
  ListPage,
  ListTable,
  Pager,
  PrimaryButton,
  StatusPill,
  Td,
  Th,
  Tr,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { formatMoney } from "@/lib/fees";
import {
  PAYOUT_MAX_DAYS,
  SETTLEMENT_STATUS_LABELS,
  TXN_STATUS_LABELS,
  amountProblem,
  getPayoutJournals,
  getPayoutReport,
  listRecordedPayouts,
  padAmount,
  recordPayout,
  undoPayout,
  type Payout,
  type SettlementListItem,
} from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { ErrorBanner, FieldError, ReasonDialog } from "../FeesShared";

const FILTER_DEFAULTS = { date_from: "", date_to: "", page: 1 };

function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000);
}

function ReportInner() {
  const queryClient = useQueryClient();
  const { formatDate, formatDateTime } = useSettings();
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("fees");
  const canSettle = perms.has("settle");
  const [recording, setRecording] = useState<Payout | null>(null);
  const [undoing, setUndoing] = useState<SettlementListItem | { id: string; label: string } | null>(null);

  const backwards = Boolean(filters.date_from && filters.date_to && filters.date_to < filters.date_from);
  const tooLong = Boolean(
    filters.date_from && filters.date_to && !backwards && daysBetween(filters.date_from, filters.date_to) > PAYOUT_MAX_DAYS,
  );
  const range = { date_from: filters.date_from || undefined, date_to: filters.date_to || undefined };

  const { data, error, isFetching } = useQuery({
    queryKey: queryKeys.fees.online.payouts(range),
    queryFn: () => getPayoutReport(range),
    enabled: !backwards && !tooLong,
  });
  const recordedParams = { page: filters.page, size: 20 };
  const { data: recorded } = useQuery({
    queryKey: queryKeys.fees.online.recorded(recordedParams),
    queryFn: () => listRecordedPayouts(recordedParams),
  });

  const refresh = () => queryClient.invalidateQueries({ queryKey: queryKeys.fees.online.all() });

  return (
    <ListPage
      title="Online payouts"
      crumbs={[
        { label: "Fees", href: "/fees" },
        { label: "Reports", href: "/fees/reports/outstanding" },
      ]}
      filters={
        <>
          <FilterInput
            type="date"
            aria-label="From date"
            title="From date"
            className="sm:w-40"
            value={filters.date_from}
            max={filters.date_to || undefined}
            onChange={(e) => setFilters({ date_from: e.target.value })}
          />
          <FilterInput
            type="date"
            aria-label="To date"
            title="To date"
            className="sm:w-40"
            value={filters.date_to}
            min={filters.date_from || undefined}
            onChange={(e) => setFilters({ date_to: e.target.value })}
          />
          {!filters.date_from && !filters.date_to && (
            <span className="text-[13px] text-muted-foreground">The last 30 days</span>
          )}
        </>
      }
    >
      {backwards && <ErrorBanner className="mx-6 mt-4">The end date is before the start date.</ErrorBanner>}
      {tooLong && <ErrorBanner className="mx-6 mt-4">Pick at most {PAYOUT_MAX_DAYS} days at a time.</ErrorBanner>}
      {error && <ErrorBanner className="mx-6 mt-4">{formErrorFrom(error, "Couldn't ask the gateway for its payouts.")}</ErrorBanner>}

      {data && (
        <div className="grid gap-x-10 gap-y-3 border-b border-border px-6 py-5 text-sm sm:grid-cols-3">
          <Info label="Gateway">{data.provider_label}</Info>
          <Info label="Not yet paid out (clearing balance)">
            <span className="font-semibold">{formatMoney(data.clearing_balance, data.currency)}</span>
            {data.clearing_account && (
              <span className="block text-xs text-muted-foreground">{data.clearing_account.name}</span>
            )}
          </Info>
          <Info label="Payouts in the range">{data.payouts.length}</Info>
        </div>
      )}

      <div className="space-y-6 px-6 py-5">
        {data === undefined && !backwards && !tooLong && !error && (
          <p className="text-sm text-muted-foreground">{isFetching ? "Asking the gateway…" : "Loading…"}</p>
        )}
        {data && data.payouts.length === 0 && (
          <p className="text-sm text-muted-foreground">No payouts in this range.</p>
        )}
        {data?.payouts.map((p) => (
          <section key={p.provider_id} className="rounded-xl border border-border bg-card">
            <header className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-4 py-3">
              <h2 className="text-sm font-semibold">
                Payout {p.provider_id}
                {p.settled_on && <span className="font-normal text-muted-foreground"> · {formatDate(p.settled_on)}</span>}
              </h2>
              {p.recorded ? (
                <StatusPill tone="good">Recorded</StatusPill>
              ) : (
                <StatusPill tone="warn">Not recorded</StatusPill>
              )}
              <span className="text-[13px] text-muted-foreground">
                {formatMoney(p.gross, data.currency)} taken · {formatMoney(p.charges, data.currency)} charges ·{" "}
                {deducted(p) > 0 && <>{formatMoney(deducted(p), data.currency)} refunds and deductions · </>}
                {formatMoney(p.paid ?? p.net, data.currency)} paid out
              </span>
              <div className="ml-auto flex flex-wrap gap-2">
                {!p.recorded && canSettle && (
                  <PrimaryButton onClick={() => setRecording(p)}>Record payout</PrimaryButton>
                )}
                {p.recorded && canSettle && (
                  <GhostButton onClick={() => setUndoing({ id: p.recorded!.id, label: p.provider_id })}>Undo</GhostButton>
                )}
              </div>
            </header>
            {p.recorded && (
              <p className="border-b border-border px-4 py-2 text-[13px] text-muted-foreground">
                Recorded {formatDate(p.recorded.date)} as {p.recorded.move_name ?? "a journal entry"}:{" "}
                {formatMoney(p.recorded.amount_received, data.currency)} into {p.recorded.bank_journal.name},{" "}
                {formatMoney(p.recorded.charges, data.currency)} charges
                {p.recorded.recorded_by ? `, by ${p.recorded.recorded_by}` : ""}.
              </p>
            )}
            {p.unknown_count > 0 && (
              <p className="border-b border-border px-4 py-2 text-[13px] text-amber-700 dark:text-amber-400">
                {p.unknown_count} payment{p.unknown_count === 1 ? " is" : "s are"} not known here (taken outside the app,
                or for another school on the same account).
              </p>
            )}
            <div className="overflow-x-auto">
              <ListTable
                minWidth="min-w-[640px]"
                head={
                  <>
                    <Th>Reference</Th>
                    <Th>For</Th>
                    <Th>Status</Th>
                    <Th align="right">Amount</Th>
                    <Th align="right">Charge</Th>
                  </>
                }
              >
                {p.transactions.map((t) => (
                  <Tr key={t.reference}>
                    <Td className="whitespace-nowrap font-mono text-xs">
                      {t.txn_id ? (
                        <Link href={`/fees/online-payments/${t.txn_id}`} className="text-primary hover:underline">
                          {t.reference}
                        </Link>
                      ) : (
                        t.reference
                      )}
                    </Td>
                    <Td className="max-w-[18rem] truncate" title={t.description ?? undefined}>
                      {t.description ?? <span className="text-muted-foreground">Not known here</span>}
                    </Td>
                    <Td>{t.status ? TXN_STATUS_LABELS[t.status] : "—"}</Td>
                    <Td align="right" className="tabular-nums">{formatMoney(t.amount, data.currency)}</Td>
                    <Td align="right" className="tabular-nums">{formatMoney(t.fee, data.currency)}</Td>
                  </Tr>
                ))}
                {p.transactions.length === 0 && (
                  <Tr>
                    <Td colSpan={5} align="center">
                      <span className="text-muted-foreground">The gateway listed no payments for this payout.</span>
                    </Td>
                  </Tr>
                )}
              </ListTable>
            </div>
          </section>
        ))}

        <section>
          <h2 className="mb-3 text-sm font-semibold">Recorded payouts</h2>
          <div className="overflow-x-auto rounded-xl border border-border bg-card">
            <ListTable
              minWidth="min-w-[760px]"
              head={
                <>
                  <Th>Payout</Th>
                  <Th>Recorded for</Th>
                  <Th>Bank</Th>
                  <Th align="right">Received</Th>
                  <Th align="right">Charges</Th>
                  <Th>Entry</Th>
                  <Th>Status</Th>
                  {canSettle && <Th className="w-20" />}
                </>
              }
            >
              {(recorded?.items ?? []).map((r) => (
                <Tr key={r.id}>
                  <Td className="font-mono text-xs">{r.provider_settlement_id}</Td>
                  <Td className="whitespace-nowrap">
                    {formatDate(r.date)}
                    <span className="block text-xs text-muted-foreground">
                      {r.recorded_by ?? "—"} · {formatDateTime(r.created_at)}
                    </span>
                  </Td>
                  <Td className="max-w-[10rem] truncate" title={r.bank_journal.name}>{r.bank_journal.name}</Td>
                  <Td align="right" className="tabular-nums">{formatMoney(r.amount_received, data?.currency)}</Td>
                  <Td align="right" className="tabular-nums">{formatMoney(r.charges, data?.currency)}</Td>
                  <Td className="font-mono text-xs">{r.move_name ?? "—"}</Td>
                  <Td>
                    <StatusPill tone={r.status === "recorded" ? "good" : "neutral"}>
                      {SETTLEMENT_STATUS_LABELS[r.status]}
                    </StatusPill>
                  </Td>
                  {canSettle && (
                    <Td>
                      {r.status === "recorded" && (
                        <button
                          type="button"
                          onClick={() => setUndoing(r)}
                          className="text-xs text-primary hover:underline"
                        >
                          Undo
                        </button>
                      )}
                    </Td>
                  )}
                </Tr>
              ))}
              {recorded && recorded.items.length === 0 && (
                <Tr>
                  <Td colSpan={canSettle ? 8 : 7} align="center">
                    <span className="text-muted-foreground">No payouts recorded yet.</span>
                  </Td>
                </Tr>
              )}
            </ListTable>
          </div>
          {recorded && recorded.pages > 1 && (
            <Pager
              page={recorded.page}
              pages={recorded.pages}
              size={recorded.size}
              total={recorded.total}
              onPage={(page) => setFilters({ page })}
              noun="payouts"
            />
          )}
        </section>
      </div>

      {recording && data && (
        <RecordDialog
          payout={recording}
          currency={data.currency}
          onDone={() => {
            setRecording(null);
            toast("Payout recorded");
            void refresh();
          }}
          onClose={() => setRecording(null)}
        />
      )}
      {undoing && (
        <ReasonDialog
          title={`Undo payout ${"provider_settlement_id" in undoing ? undoing.provider_settlement_id : undoing.label}`}
          intro="Its journal entry is removed and the money counts as held by the gateway again. Record it again once the amounts are right."
          confirmLabel="Undo payout"
          pendingLabel="Undoing…"
          onSubmit={(reason) => undoPayout(undoing.id, reason)}
          onDone={() => {
            setUndoing(null);
            toast("Payout undone");
            void refresh();
          }}
          onClose={() => setUndoing(null)}
        />
      )}
    </ListPage>
  );
}

function RecordDialog({
  payout,
  currency,
  onDone,
  onClose,
}: {
  payout: Payout;
  currency: string;
  onDone: () => void;
  onClose: () => void;
}) {
  const { settings } = useSettings();
  const today = todayIsoInZone(settings.timezone ?? "UTC");
  const [journalId, setJournalId] = useState("");
  const [date, setDate] = useState(payout.settled_on && payout.settled_on <= today ? payout.settled_on : today);
  const [received, setReceived] = useState((payout.paid ?? payout.net).toFixed(2));
  const [charges, setCharges] = useState(payout.charges.toFixed(2));
  const [errors, setErrors] = useState<FieldErrors>({});

  const { data: journals } = useQuery({
    queryKey: queryKeys.fees.online.payoutJournals(),
    queryFn: getPayoutJournals,
  });
  const journalOptions = useMemo(
    () => (journals ?? []).map((j) => ({ value: j.id, label: j.name })),
    [journals],
  );
  const total = Number(received || 0) + Number(charges || 0);
  const expected = expectedClearing(payout);
  const off = Math.round((total - expected) * 100) / 100;

  const mutation = useMutation({
    mutationFn: () =>
      recordPayout({
        provider_settlement_id: payout.provider_id,
        date,
        bank_journal_id: journalId,
        amount_received: received,
        charges: charges || "0",
        references: payout.transactions.map((t) => t.reference),
        settled_on: payout.settled_on,
      }),
    onSuccess: onDone,
    onError: (err) => setErrors(fieldErrorsFrom(err)),
  });

  const submit = () => {
    const next: FieldErrors = {};
    if (!journalId) next.bank_journal_id = "Bank is required.";
    if (!date) next.date = "Date is required.";
    else if (date > today) next.date = "Date can't be in the future.";
    const receivedProblem = amountProblem(received, "Amount received");
    if (receivedProblem) next.amount_received = receivedProblem;
    const chargesProblem = charges.trim() ? amountProblem(charges, "Gateway charges") : null;
    if (chargesProblem) next.charges = chargesProblem;
    if (!next.amount_received && !next.charges && total <= 0) next.amount_received = "Amount received can't be zero.";
    setErrors(next);
    if (Object.keys(next).length === 0) mutation.mutate();
  };

  const set = (field: string, apply: () => void) => {
    apply();
    setErrors((prev) => clearField(prev, field));
  };
  const banner =
    mutation.error && !Object.keys(fieldErrorsFrom(mutation.error)).length
      ? formErrorFrom(mutation.error, "Couldn't record the payout.")
      : null;

  return (
    <Modal open onClose={onClose} title={`Record payout ${payout.provider_id}`} maxWidth="max-w-lg">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Books Dr the bank and Dr gateway charges / Cr the clearing account. Check the amount against the bank
          statement: the gateway says {formatMoney(payout.paid ?? payout.net, currency)}.
        </p>
        <ErrorBanner>{banner}</ErrorBanner>
        <Field label="Paid into" required>
          <SearchableSelect
            value={journalId}
            onChange={(v) => set("bank_journal_id", () => setJournalId(v))}
            options={journalOptions}
            placeholder={journals === undefined ? "Loading…" : "Pick the bank"}
            searchPlaceholder="Search journals…"
          />
          <FieldError message={errors.bank_journal_id} />
        </Field>
        <Field label="Date in the bank" required>
          <ErpInput type="date" className="w-44" value={date} max={today} onChange={(e) => set("date", () => setDate(e.target.value))} />
          <FieldError message={errors.date} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={`Amount received (${currency})`} required>
            <ErpInput
              inputMode="decimal"
              value={received}
              onChange={(e) => set("amount_received", () => setReceived(e.target.value))}
              onBlur={() => setReceived(padAmount(received))}
            />
            <FieldError message={errors.amount_received} />
          </Field>
          <Field label={`Gateway charges (${currency})`}>
            <ErpInput
              inputMode="decimal"
              value={charges}
              onChange={(e) => set("charges", () => setCharges(e.target.value))}
              onBlur={() => setCharges(padAmount(charges))}
            />
            <FieldError message={errors.charges} />
          </Field>
        </div>
        {off !== 0 && (
          <p className="text-[13px] text-amber-700 dark:text-amber-400">
            Received and charges add up to {formatMoney(total, currency)}, {formatMoney(Math.abs(off), currency)}{" "}
            {off > 0 ? "more" : "less"} than this payout clears ({formatMoney(expected, currency)}). The difference
            stays on the clearing account.
          </p>
        )}
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={mutation.isPending}>
            Back
          </GhostButton>
          <PrimaryButton onClick={submit} disabled={mutation.isPending}>
            {mutation.isPending ? "Recording…" : "Record payout"}
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

/**
 * What recording this payout should take off the clearing account: what the
 * gateway paid out plus its charges. A refund the gateway took out of the
 * payout already left the clearing account when it was made, so it is not
 * counted again; without a paid figure from the gateway, the gross is all
 * there is to go on.
 */
function expectedClearing(payout: Pick<Payout, "paid" | "charges" | "gross">): number {
  if (payout.paid === null || payout.paid === undefined) return payout.gross;
  return Math.round((payout.paid + payout.charges) * 100) / 100;
}

/** Taken out of the payout besides the charges (refunds, chargebacks). */
function deducted(payout: Payout): number {
  return Math.max(Math.round((payout.gross - expectedClearing(payout)) * 100) / 100, 0);
}

function Info({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[13px] text-muted-foreground">{label}</span>
      <div className="text-sm">{children}</div>
    </div>
  );
}

export function PayoutReport() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <ReportInner />
    </PermissionGate>
  );
}
