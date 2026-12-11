"use client";

import { useCallback, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { Loader2, Printer, Search } from "lucide-react";

import { cn } from "@/lib/utils";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Input } from "@/components/ui/input";
import { ReportTable, formatReportDate } from "@/components/sop-tracker/ReportShell";
import { displayName, getEmployees, type EmployeeListItem } from "@/lib/hr";
import {
  fetchAllPages,
  fetchEmployeeRecordPdf,
  fetchEmployeeUnreadPdf,
  getEmployeeHistory,
  getEmployeeReadings,
  getEmployeeUnread,
  readStatusLabel,
} from "@/lib/sop-tracker";

export default function EmployeeRecordPage() {
  return (
    <PermissionGate appId="sop_tracker" action="read" fallback={<AccessDenied />}>
      <EmployeeRecord />
    </PermissionGate>
  );
}

type Mode = "readings" | "history" | "unread";

function EmployeeRecord() {
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<EmployeeListItem | null>(null);
  const [mode, setMode] = useState<Mode>("readings");
  const [recordSearch, setRecordSearch] = useState("");

  const { data: employees = [], isLoading: empLoading } = useQuery({
    queryKey: queryKeys.hr.employees.all(),
    queryFn: () => fetchAllPages((page) => getEmployees({ page, size: 100 })),
    staleTime: 5 * 60 * 1000,
  });

  const selectedId = selected?.id ?? null;

  const { data: readings, isLoading: readingsLoading } = useQuery({
    queryKey: queryKeys.sopTracker.reports.employeeReadings(selectedId ?? ""),
    queryFn: () => getEmployeeReadings(selectedId!),
    enabled: !!selectedId,
    select: (data) => data.items,
  });

  const { data: history, isLoading: historyLoading, error: recordError } = useQuery({
    queryKey: queryKeys.sopTracker.reports.employeeHistory(selectedId ?? ""),
    queryFn: () => getEmployeeHistory(selectedId!),
    enabled: !!selectedId,
    select: (data) => data.items,
  });

  const { data: unread, isLoading: unreadLoading, error: unreadError } = useQuery({
    queryKey: queryKeys.sopTracker.reports.employeeUnread(selectedId ?? ""),
    queryFn: () => getEmployeeUnread(selectedId!),
    enabled: !!selectedId,
    select: (data) => data.items,
  });

  const dataLoading =
    mode === "unread" ? unreadLoading : readingsLoading || historyLoading;

  const [pdfLoading, setPdfLoading] = useState(false);
  async function handleViewPdf() {
    if (!selectedId || pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob =
        mode === "unread"
          ? await fetchEmployeeUnreadPdf(selectedId)
          : await fetchEmployeeRecordPdf(selectedId, mode);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = q
      ? employees.filter((e) =>
          displayName(e.first_name, e.last_name, e.preferred_name)
            .toLowerCase()
            .includes(q),
        )
      : employees;
    return list.slice(0, 100);
  }, [employees, search]);

  const matchesRecordSearch = useCallback(
    (doc: { document_code?: string | null; document_name?: string | null }) => {
      const q = recordSearch.trim().toLowerCase();
      if (!q) return true;
      return (
        (doc.document_code ?? "").toLowerCase().includes(q) ||
        (doc.document_name ?? "").toLowerCase().includes(q)
      );
    },
    [recordSearch],
  );

  const filteredReadings = useMemo(
    () => (readings ?? []).filter(matchesRecordSearch),
    [readings, matchesRecordSearch],
  );
  const filteredUnread = useMemo(
    () => (unread ?? []).filter(matchesRecordSearch),
    [unread, matchesRecordSearch],
  );
  const filteredHistory = useMemo(
    () => (history ?? []).filter(matchesRecordSearch),
    [history, matchesRecordSearch],
  );

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Reports</span>
          <span>/</span>
          <span>Employee record</span>
        </div>
      </div>

      <div className="flex-1 overflow-hidden grid lg:grid-cols-[18rem_1fr]">
        {/* Employee picker */}
        <div className="border-r border-border flex flex-col overflow-hidden">
          <div className="p-3 border-b border-border">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search employees…"
                className="pl-8 h-8 text-xs"
              />
            </div>
          </div>
          <div className="flex-1 overflow-auto">
            {empLoading ? (
              <div className="flex items-center justify-center py-10">
                <Loader2 className="size-5 animate-spin text-muted-foreground" />
              </div>
            ) : (
              filtered.map((e) => (
                <button
                  key={e.id}
                  onClick={() => {
                    setSelected(e);
                    setRecordSearch("");
                  }}
                  className={cn(
                    "w-full text-left px-4 py-2.5 text-sm border-b border-border hover:bg-muted/40 transition-colors",
                    selected?.id === e.id && "bg-primary/5 text-primary font-medium",
                  )}
                >
                  <span className="block truncate">
                    {displayName(e.first_name, e.last_name, e.preferred_name)}
                  </span>
                  {e.job_title && (
                    <span className="block text-xs text-muted-foreground truncate">
                      {e.job_title}
                    </span>
                  )}
                </button>
              ))
            )}
          </div>
        </div>

        {/* Record */}
        <div className="overflow-auto px-4 py-5 sm:px-6">
          {!selected ? (
            <div className="flex items-center justify-center h-full text-sm text-muted-foreground">
              Select an employee to view their SOP record.
            </div>
          ) : (
            <>
              <div className="flex items-center justify-between gap-3 mb-3">
                <h1 className="text-lg font-bold text-foreground">
                  {displayName(selected.first_name, selected.last_name, selected.preferred_name)}
                </h1>
                <button
                  onClick={handleViewPdf}
                  disabled={pdfLoading}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors shrink-0"
                >
                  {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
                  {pdfLoading ? "Generating…" : "Print"}
                </button>
              </div>

              <div className="flex items-center gap-1 border-b border-border mb-4">
                {(["readings", "unread", "history"] as Mode[]).map((m) => (
                  <button
                    key={m}
                    onClick={() => {
                      setMode(m);
                      setRecordSearch("");
                    }}
                    className={cn(
                      "px-3 py-2 text-sm font-medium border-b-2 -mb-px transition-colors",
                      mode === m
                        ? "border-primary text-primary"
                        : "border-transparent text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {m === "readings" ? "Read SOPs" : m === "unread" ? "Not Read" : "Full history"}
                  </button>
                ))}
              </div>

              <div className="relative mb-4 max-w-xs">
                <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                <Input
                  value={recordSearch}
                  onChange={(e) => setRecordSearch(e.target.value)}
                  placeholder="Search by code or name…"
                  className="pl-8 h-8 text-xs"
                />
              </div>

              {(mode === "unread" ? unreadError : recordError) ? (
                <p className="text-sm text-destructive">
                  {(mode === "unread" ? unreadError : recordError)!.message}
                </p>
              ) : dataLoading ? (
                <div className="flex items-center justify-center py-16">
                  <Loader2 className="size-6 animate-spin text-muted-foreground" />
                </div>
              ) : mode === "readings" ? (
                filteredReadings.length === 0 ? (
                  <EmptyNote
                    text={
                      (readings?.length ?? 0) === 0
                        ? "No acknowledged SOPs yet."
                        : "No SOPs match your search."
                    }
                  />
                ) : (
                  <ReportTable headers={["Document", "Version", "Date read", "Printed"]}>
                    {filteredReadings.map((r) => (
                      <tr key={r.version_id} className="border-b border-border last:border-0">
                        <td className="px-4 py-2.5">
                          <span className="font-mono text-xs text-primary">
                            {r.document_code ?? "—"}
                          </span>
                          <span className="block text-xs text-muted-foreground truncate max-w-xs">
                            {r.document_name}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-muted-foreground">
                          {r.version_code ?? "—"}
                        </td>
                        <td className="px-4 py-2.5 text-muted-foreground">
                          {formatReportDate(r.date_read)}
                        </td>
                        <td className="px-4 py-2.5 text-muted-foreground">
                          {r.is_printed ? "Yes" : "No"}
                        </td>
                      </tr>
                    ))}
                  </ReportTable>
                )
              ) : mode === "unread" ? (
                filteredUnread.length === 0 ? (
                  <EmptyNote
                    text={
                      (unread?.length ?? 0) === 0
                        ? "Nothing outstanding — every assigned SOP has been read."
                        : "No SOPs match your search."
                    }
                  />
                ) : (
                  <ReportTable headers={["Document", "Version", "Status", "Effective date"]}>
                    {filteredUnread.map((u) => (
                      <tr key={u.version_id} className="border-b border-border last:border-0">
                        <td className="px-4 py-2.5">
                          <span className="font-mono text-xs text-primary">
                            {u.document_code ?? "—"}
                          </span>
                          <span className="block text-xs text-muted-foreground truncate max-w-xs">
                            {u.document_name}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-mono text-xs text-muted-foreground">
                          {u.version_code ?? "—"}
                        </td>
                        <td className="px-4 py-2.5 text-muted-foreground">
                          {readStatusLabel(u.read_status)}
                        </td>
                        <td className="px-4 py-2.5 text-muted-foreground">
                          {formatReportDate(u.date_effective)}
                          {u.days_overdue != null && u.days_overdue > 0 && (
                            <span className="ml-1.5 text-[10px] font-semibold text-destructive">
                              {u.days_overdue}d overdue
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </ReportTable>
                )
              ) : filteredHistory.length === 0 ? (
                <EmptyNote
                  text={
                    (history?.length ?? 0) === 0
                      ? "No reading history yet."
                      : "No SOPs match your search."
                  }
                />
              ) : (
                <ReportTable headers={["Document", "Version", "Status", "Date read", "Active"]}>
                  {filteredHistory.map((h) => (
                    <tr key={h.version_id} className="border-b border-border last:border-0">
                      <td className="px-4 py-2.5">
                        <span className="font-mono text-xs text-primary">
                          {h.document_code ?? "—"}
                        </span>
                        <span className="block text-xs text-muted-foreground truncate max-w-xs">
                          {h.document_name}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-xs text-muted-foreground">
                        {h.version_code ?? "—"}
                      </td>
                      <td className="px-4 py-2.5 text-muted-foreground">
                        {readStatusLabel(h.read_status)}
                      </td>
                      <td className="px-4 py-2.5 text-muted-foreground">
                        {formatReportDate(h.date_read)}
                      </td>
                      <td className="px-4 py-2.5 text-muted-foreground">
                        {h.active ? "Yes" : "No"}
                      </td>
                    </tr>
                  ))}
                </ReportTable>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function EmptyNote({ text }: { text: string }) {
  return (
    <div className="rounded-xl border border-border bg-muted/30 p-10 text-center text-sm text-muted-foreground">
      {text}
    </div>
  );
}
