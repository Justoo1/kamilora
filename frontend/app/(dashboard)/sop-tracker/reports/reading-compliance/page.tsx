"use client";

import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { AlertCircle, Loader2, Printer, Search } from "lucide-react";

import { cn } from "@/lib/utils";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Input } from "@/components/ui/input";
import { ReportTable, formatReportDate } from "@/components/sop-tracker/ReportShell";
import {
  fetchReadingCompliancePdf,
  getReadingComplianceReport,
  listAllUsers,
  readStatusLabel,
  userListErrorMessage,
} from "@/lib/sop-tracker";

export default function ReadingCompliancePage() {
  return (
    <PermissionGate appId="sop_tracker" action="manage_readings" fallback={<AccessDenied />}>
      <ReadingCompliance />
    </PermissionGate>
  );
}

function ReadingCompliance() {
  const [search, setSearch] = useState("");
  const [includeUpdated, setIncludeUpdated] = useState(false);
  const [includeBusiness, setIncludeBusiness] = useState(false);
  const [selectedUserId, setSelectedUserId] = useState<string | null>(null);

  const { data: users = [], error: usersError } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listAllUsers(),
    staleTime: 5 * 60 * 1000,
  });
  const usersMessage = userListErrorMessage(usersError);
  const selectedUser = users.find((u) => u.id === selectedUserId) ?? null;

  const filteredUsers = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return users;
    return users.filter((u) => (u.full_name ?? u.email).toLowerCase().includes(q));
  }, [users, search]);

  const { data, isLoading: loading, error } = useQuery({
    queryKey: queryKeys.sopTracker.reports.readingCompliance({
      includeUpdated,
      includeBusiness,
      selectedUserId,
    }),
    queryFn: () =>
      getReadingComplianceReport({
        include_updated: includeUpdated,
        include_business_procedures: includeBusiness,
        user_id: selectedUserId ?? undefined,
      }),
  });
  const rows = data?.items ?? [];

  const [pdfLoading, setPdfLoading] = useState(false);
  async function handleViewPdf() {
    if (pdfLoading) return;
    setPdfLoading(true);
    try {
      const blob = await fetchReadingCompliancePdf({
        include_updated: includeUpdated,
        include_business_procedures: includeBusiness,
        user_id: selectedUserId ?? undefined,
      });
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setPdfLoading(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6 sm:py-3">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Procedures</span>
          <span>/</span>
          <span>Reports</span>
          <span>/</span>
          <span>Reading compliance</span>
        </div>
      </div>

      <div className="flex-1 overflow-hidden grid lg:grid-cols-[18rem_1fr]">
        {/* User picker */}
        <div className="border-r border-border flex flex-col overflow-hidden">
          <div className="p-3 border-b border-border">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search users…"
                className="pl-8 h-8 text-xs"
              />
            </div>
          </div>
          <div className="flex-1 overflow-auto">
            <button
              onClick={() => setSelectedUserId(null)}
              className={cn(
                "w-full text-left px-4 py-2.5 text-sm border-b border-border hover:bg-muted/40 transition-colors",
                selectedUserId === null && "bg-primary/5 text-primary font-medium",
              )}
            >
              All users
            </button>
            {usersMessage ? (
              <p className="px-4 py-3 text-xs text-muted-foreground" title={usersMessage}>
                User list unavailable
              </p>
            ) : (
              filteredUsers.map((u) => (
                <button
                  key={u.id}
                  onClick={() => setSelectedUserId(u.id)}
                  className={cn(
                    "w-full text-left px-4 py-2.5 text-sm border-b border-border hover:bg-muted/40 transition-colors",
                    selectedUserId === u.id && "bg-primary/5 text-primary font-medium",
                  )}
                >
                  <span className="block truncate">{u.full_name ?? u.email}</span>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Report */}
        <div className="overflow-auto px-4 py-5 sm:px-6">
          <div className="flex items-start justify-between gap-4 flex-wrap mb-5">
            <div>
              <h1 className="text-lg font-bold text-foreground">
                {selectedUser ? selectedUser.full_name ?? selectedUser.email : "All users"}
              </h1>
              <p className="text-xs text-muted-foreground mt-0.5 max-w-prose">
                Readers who haven&apos;t acknowledged an SOP whose effective date has passed.
              </p>
            </div>
            <div className="flex items-center gap-2 flex-wrap">
              <Toggle label="Include 'update' readings" checked={includeUpdated} onChange={setIncludeUpdated} />
              <Toggle
                label="Include business procedures"
                checked={includeBusiness}
                onChange={setIncludeBusiness}
              />
              <button
                onClick={handleViewPdf}
                disabled={pdfLoading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-60 transition-colors"
              >
                {pdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
                {pdfLoading ? "Generating…" : "Print"}
              </button>
            </div>
          </div>

          {error ? (
            <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              <AlertCircle className="size-4 shrink-0" />
              {error.message}
            </div>
          ) : loading ? (
            <div className="flex items-center justify-center py-20">
              <Loader2 className="size-6 text-muted-foreground animate-spin" />
            </div>
          ) : rows.length === 0 ? (
            <EmptyNote text="Everyone is up to date 🎉" />
          ) : (
            <ReportTable headers={["Reader", "Document", "Effective", "Overdue", "Status"]}>
              {rows.map((r) => (
                <tr key={`${r.user_id}-${r.version_id}`} className="border-b border-border last:border-0">
                  <td className="px-4 py-2.5 text-foreground">{r.user_email}</td>
                  <td className="px-4 py-2.5">
                    <span className="font-mono text-xs text-primary">{r.document_code ?? "—"}</span>
                    <span className="block text-xs text-muted-foreground truncate max-w-xs">
                      {r.document_name}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-muted-foreground">
                    {formatReportDate(r.date_effective)}
                  </td>
                  <td className="px-4 py-2.5">
                    <span
                      className={cn(
                        "font-medium",
                        r.days_overdue > 0 ? "text-destructive" : "text-muted-foreground",
                      )}
                    >
                      {r.days_overdue > 0 ? `${r.days_overdue}d` : "—"}
                    </span>
                  </td>
                  <td className="px-4 py-2.5 text-muted-foreground">
                    {readStatusLabel(r.read_status)}
                  </td>
                </tr>
              ))}
            </ReportTable>
          )}
        </div>
      </div>
    </div>
  );
}

function Toggle({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="size-3.5 rounded border-input"
      />
      {label}
    </label>
  );
}

function EmptyNote({ text }: { text: string }) {
  return (
    <div className="rounded-xl border border-border bg-muted/30 p-10 text-center text-sm text-muted-foreground">
      {text}
    </div>
  );
}
