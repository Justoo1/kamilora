"use client";

/**
 * Outstanding fees (`/fees/reports/outstanding`): every student who owes,
 * as of a date, grouped by class (the class of their latest bill), with
 * subtotals and a grand total. Filters (as-of date, class, term, search)
 * live in the URL. Print it (PDF) or download it (Excel).
 *
 * Tick students and "Send reminders" (`update`) to email their guardians a
 * list of their overdue bills. The server skips, and says why, any student
 * with no overdue bill that may still be reminded (the settings cap the
 * reminders per bill) or no guardian email address; reminders go only when
 * the "Fee reminders" email is switched on.
 */

import { Fragment, useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, FileText, Mail } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { FilterInput, GhostButton, ListPage, ListTable, PrimaryButton, Td, Th, Tr } from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import {
  FEE_LIMITS,
  formatMoney,
  getOutstanding,
  outstandingPdfUrl,
  outstandingXlsxUrl,
  sendReminders,
  type OutstandingParams,
  type ReminderSendResult,
} from "@/lib/fees";
import { todayIsoInZone } from "@/lib/format";
import { queryKeys } from "@/lib/query-keys";
import { fetchAcademicYears, fetchClassOptions, termOptions } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUrlFilters } from "@/lib/use-url-filters";

import { downloadApiFile, openApiPdf } from "./FeesShared";

/** `as_of`: "" = today (the server's default). */
const FILTER_DEFAULTS = { q: "", as_of: "", class_id: "", term_id: "" };

function OutstandingInner() {
  const queryClient = useQueryClient();
  const { settings, formatDate, formatDateTime } = useSettings();
  const today = todayIsoInZone(settings.timezone ?? "UTC");
  const { filters, setFilters } = useUrlFilters(FILTER_DEFAULTS);
  const perms = useAppPermissions("fees");

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [sendResult, setSendResult] = useState<ReminderSendResult | null>(null);
  const [fileBusy, setFileBusy] = useState<"pdf" | "xlsx" | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  const { data: years } = useQuery({
    queryKey: queryKeys.school.years(),
    queryFn: fetchAcademicYears,
  });
  const termOpts = useMemo(() => [{ value: "", label: "All terms" }, ...termOptions(years ?? [])], [years]);
  const { data: classes } = useQuery({
    queryKey: queryKeys.school.classes.options({ limit: 200 }),
    queryFn: () => fetchClassOptions({ limit: 200 }),
  });
  const classOptions = useMemo(
    () => [
      { value: "", label: "All classes" },
      ...(classes ?? []).map((c) => ({ value: c.id, label: `${c.name} · ${c.academic_year}` })),
    ],
    [classes],
  );

  const params: OutstandingParams = {
    as_of: filters.as_of || undefined,
    class_id: filters.class_id || undefined,
    term_id: filters.term_id || undefined,
    q: filters.q.trim() || undefined,
  };
  const { data, isFetching, error } = useQuery({
    queryKey: queryKeys.fees.outstanding(params),
    queryFn: () => getOutstanding(params),
  });
  const cur = data?.currency;
  const allIds = useMemo(() => (data?.groups ?? []).flatMap((g) => g.rows.map((r) => r.student.id)), [data]);
  const allSelected = allIds.length > 0 && allIds.every((id) => selected.has(id));

  const changeFilters = (patch: Partial<typeof FILTER_DEFAULTS>) => {
    setSelected(new Set());
    setFilters(patch);
  };
  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleGroup = (ids: string[]) =>
    setSelected((prev) => {
      const next = new Set(prev);
      const all = ids.every((id) => next.has(id));
      ids.forEach((id) => (all ? next.delete(id) : next.add(id)));
      return next;
    });

  const send = useMutation({
    mutationFn: () => sendReminders([...selected]),
    onSuccess: (res) => {
      setConfirmOpen(false);
      setSendResult(res);
      setSelected(new Set());
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.all() });
      toast(
        res.queued > 0
          ? `Reminders are being emailed for ${res.queued} student${res.queued === 1 ? "" : "s"}`
          : "No reminders could be sent",
        res.queued > 0 ? "success" : "error",
      );
    },
  });

  const file = async (kind: "pdf" | "xlsx") => {
    setFileBusy(kind);
    setFileError(null);
    try {
      if (kind === "pdf") await openApiPdf(outstandingPdfUrl(params));
      else await downloadApiFile(outstandingXlsxUrl(params), `outstanding-fees-${data?.as_of ?? today}.xlsx`);
    } catch (err) {
      setFileError(formErrorFrom(err, "Couldn't create the file."));
    } finally {
      setFileBusy(null);
    }
  };

  const canSend = perms.canUpdate;
  const colSpan = canSend ? 11 : 10;

  return (
    <>
      <ListPage
        title="Outstanding fees"
        crumbs={[{ label: "Fees", href: "/fees" }]}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={() => void file("pdf")} disabled={fileBusy !== null || !data}>
              <FileText className="size-3.5" aria-hidden="true" />
              {fileBusy === "pdf" ? "Preparing…" : "PDF"}
            </GhostButton>
            <GhostButton onClick={() => void file("xlsx")} disabled={fileBusy !== null || !data}>
              <FileSpreadsheet className="size-3.5" aria-hidden="true" />
              {fileBusy === "xlsx" ? "Preparing…" : "Excel"}
            </GhostButton>
            {canSend && (
              <PrimaryButton
                onClick={() => {
                  send.reset();
                  setConfirmOpen(true);
                }}
                disabled={selected.size === 0}
                title={selected.size === 0 ? "Tick the students to remind first" : undefined}
              >
                <Mail className="size-3.5" aria-hidden="true" />
                Send reminders{selected.size > 0 ? ` (${selected.size})` : ""}
              </PrimaryButton>
            )}
          </div>
        }
        filters={
          <>
            <FilterInput
              type="search"
              placeholder="Search student…"
              aria-label="Search students"
              maxLength={FEE_LIMITS.search}
              value={filters.q}
              onChange={(e) => changeFilters({ q: e.target.value })}
            />
            <label className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
              As of
              <FilterInput
                type="date"
                aria-label="As of date"
                className="sm:w-40"
                value={filters.as_of || today}
                max={today}
                onChange={(e) => changeFilters({ as_of: e.target.value === today ? "" : e.target.value })}
              />
            </label>
            <SearchableSelect
              className="sm:w-56"
              value={filters.class_id}
              onChange={(v) => changeFilters({ class_id: v })}
              options={classOptions}
              placeholder="All classes"
              searchPlaceholder="Search classes…"
            />
            <SearchableSelect
              className="sm:w-56"
              value={filters.term_id}
              onChange={(v) => changeFilters({ term_id: v })}
              options={termOpts}
              placeholder="All terms"
              searchPlaceholder="Search terms…"
            />
            {isFetching && (
              <span
                role="status"
                aria-label="Loading"
                className="size-3 animate-spin rounded-full border-2 border-muted-foreground/30 border-t-muted-foreground"
              />
            )}
          </>
        }
        footer={
          data ? (
            <div className="flex w-full flex-wrap gap-x-6 gap-y-1 text-[13px] tabular-nums text-muted-foreground">
              <span>
                {data.students} student{data.students === 1 ? "" : "s"} owing as of {formatDate(data.as_of)}
              </span>
              <span>Billed {formatMoney(data.billed, cur)}</span>
              <span>Paid {formatMoney(data.paid, cur)}</span>
              <span className="font-medium text-foreground">Outstanding {formatMoney(data.outstanding, cur)}</span>
              <span>Overdue {formatMoney(data.overdue, cur)}</span>
            </div>
          ) : undefined
        }
      >
        {(error || fileError) && (
          <div className="border-b border-destructive/30 bg-destructive/5 px-6 py-3 text-sm text-destructive">
            {fileError ?? formErrorFrom(error, "Couldn't load the report.")}
          </div>
        )}
        {sendResult && (
          <div role="status" className="flex items-start justify-between gap-4 border-b border-border bg-muted/40 px-6 py-3 text-sm">
            <div>
              <p className="font-medium text-foreground">
                Reminders queued for {sendResult.queued} student{sendResult.queued === 1 ? "" : "s"}.
                {sendResult.skipped.length > 0 && ` ${sendResult.skipped.length} skipped:`}
              </p>
              {sendResult.skipped.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {sendResult.skipped.map((s) => (
                    <li key={s.student.id}>
                      <span className="font-medium text-foreground">{s.student.full_name}</span>: {s.reason}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSendResult(null)}
              className="shrink-0 text-xs text-muted-foreground hover:text-foreground"
            >
              Dismiss
            </button>
          </div>
        )}

        <ListTable
          minWidth="min-w-[1150px]"
          head={
            <>
              {canSend && (
                <Th className="w-10">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    disabled={allIds.length === 0}
                    onChange={() => setSelected(allSelected ? new Set() : new Set(allIds))}
                    aria-label="Select every student"
                    className="size-3.5 cursor-pointer"
                  />
                </Th>
              )}
              <Th>Student</Th>
              <Th>Guardian</Th>
              <Th align="right">Bills</Th>
              <Th align="right">Billed</Th>
              <Th align="right">Paid</Th>
              <Th align="right">Outstanding</Th>
              <Th align="right">Overdue</Th>
              <Th>Oldest due</Th>
              <Th align="right">Reminders</Th>
              <Th>Last reminded</Th>
            </>
          }
        >
          {(data?.groups ?? []).map((g) => {
            const ids = g.rows.map((r) => r.student.id);
            const groupSelected = ids.every((id) => selected.has(id));
            const label = g.school_class?.name ?? "No class";
            return (
              <Fragment key={g.school_class?.id ?? "none"}>
                <tr className="bg-muted/30">
                  {canSend && (
                    <td className="px-4 py-2">
                      <input
                        type="checkbox"
                        checked={groupSelected}
                        onChange={() => toggleGroup(ids)}
                        aria-label={`Select every student of ${label}`}
                        className="size-3.5 cursor-pointer"
                      />
                    </td>
                  )}
                  <td colSpan={10} className="px-4 py-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    {label}
                  </td>
                </tr>
                {g.rows.map((r) => (
                  <Tr key={r.student.id} highlight={selected.has(r.student.id)}>
                    {canSend && (
                      <Td>
                        <input
                          type="checkbox"
                          checked={selected.has(r.student.id)}
                          onChange={() => toggle(r.student.id)}
                          aria-label={`Select ${r.student.full_name}`}
                          className="size-3.5 cursor-pointer"
                        />
                      </Td>
                    )}
                    <Td className="max-w-[14rem]">
                      <Link
                        href={`/fees/students/${r.student.id}`}
                        className="block truncate font-medium hover:underline"
                        title={r.student.full_name}
                      >
                        {r.student.full_name}
                      </Link>
                      <span className="text-xs text-muted-foreground">{r.student.student_number}</span>
                    </Td>
                    <Td className="max-w-[12rem] truncate" title={r.guardian?.name}>
                      {r.guardian?.name ?? <span className="text-muted-foreground">—</span>}
                    </Td>
                    <Td align="right" className="tabular-nums">{r.bills}</Td>
                    <Td align="right" className="tabular-nums">{formatMoney(r.billed)}</Td>
                    <Td align="right" className="tabular-nums">{formatMoney(r.paid)}</Td>
                    <Td align="right" className="font-medium tabular-nums">{formatMoney(r.outstanding)}</Td>
                    <Td align="right" className={r.overdue > 0 ? "tabular-nums text-rose-600" : "tabular-nums text-muted-foreground"}>
                      {r.overdue > 0 ? formatMoney(r.overdue) : "—"}
                    </Td>
                    <Td className="whitespace-nowrap">{r.oldest_due ? formatDate(r.oldest_due) : "—"}</Td>
                    <Td align="right" className="tabular-nums">{r.reminders || "—"}</Td>
                    <Td className="whitespace-nowrap text-[13px] text-muted-foreground">
                      {r.last_reminded_at ? formatDateTime(r.last_reminded_at) : "—"}
                    </Td>
                  </Tr>
                ))}
                <tr className="border-t border-border bg-muted/10 text-[13px] font-medium">
                  {canSend && <td />}
                  <td colSpan={3} className="px-4 py-2">
                    {label}: {g.rows.length} student{g.rows.length === 1 ? "" : "s"}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatMoney(g.billed)}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatMoney(g.paid)}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatMoney(g.outstanding)}</td>
                  <td className="px-4 py-2 text-right tabular-nums">{formatMoney(g.overdue)}</td>
                  <td colSpan={3} />
                </tr>
              </Fragment>
            );
          })}
          {data && data.groups.length > 0 && (
            <tr className="border-t-2 border-border text-sm font-semibold">
              {canSend && <td />}
              <td colSpan={3} className="px-4 py-2.5">
                Total ({cur})
              </td>
              <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(data.billed)}</td>
              <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(data.paid)}</td>
              <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(data.outstanding)}</td>
              <td className="px-4 py-2.5 text-right tabular-nums">{formatMoney(data.overdue)}</td>
              <td colSpan={3} />
            </tr>
          )}
          {(!data || data.groups.length === 0) && (
            <Tr>
              <Td colSpan={colSpan} align="center">
                <span className="text-muted-foreground">
                  {data === undefined ? "Loading…" : "Nothing is outstanding for these filters."}
                </span>
              </Td>
            </Tr>
          )}
        </ListTable>
      </ListPage>

      <ConfirmDialog
        open={confirmOpen}
        title={`Send fee reminders for ${selected.size} student${selected.size === 1 ? "" : "s"}?`}
        message={
          <>
            Each student&apos;s guardians are emailed a list of their overdue bills and the total. Students with
            no overdue bill that may still be reminded, or no guardian email address, are skipped and listed.
          </>
        }
        confirmLabel="Send reminders"
        destructive={false}
        pending={send.isPending}
        error={send.error ?? undefined}
        onConfirm={() => send.mutate()}
        onCancel={() => setConfirmOpen(false)}
      />
    </>
  );
}

export function OutstandingReport() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <OutstandingInner />
    </PermissionGate>
  );
}
