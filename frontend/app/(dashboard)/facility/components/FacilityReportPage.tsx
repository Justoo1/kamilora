"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import { AlertCircle, Download, Printer } from "lucide-react";

import { getRooms } from "@/lib/facility";
import { queryKeys } from "@/lib/query-keys";
import { apiClient } from "@/lib/api-client";
import { listUserDirectory } from "@/lib/user-directory";
import { cn } from "@/lib/utils";

const fieldClass =
  "h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/**
 * One frame for every Facility PDF report (ERP-531 parity work) — date range
 * plus optional room/personnel narrowing, same blob-open idiom as
 * `tests/components/ReportPage.tsx`. The PDF is fetched through `apiClient`
 * rather than a plain `<a href>`: the endpoints are bearer-authenticated and
 * a bare link sends no Authorization header.
 */
export function FacilityReportPage({
  title,
  subtitle,
  path,
  filename,
  roomSelector = "none",
  personnelSelector = false,
}: {
  title: string;
  subtitle: string;
  /** Path segment under `/facility/reports/`, e.g. "check-in-detail". */
  path: string;
  filename: string;
  roomSelector?: "none" | "optional" | "required";
  personnelSelector?: boolean;
}) {
  // Start date defaults to today (local date, not UTC) so a report can be
  // opened straight away for the current day.
  const [dateFrom, setDateFrom] = useState(() => format(new Date(), "yyyy-MM-dd"));
  const [dateTo, setDateTo] = useState("");
  const [roomId, setRoomId] = useState("");
  const [userId, setUserId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: rooms = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.list(),
    queryFn: () => getRooms(),
    enabled: roomSelector !== "none",
    staleTime: 5 * 60 * 1000,
  });
  const { data: personnel = [] } = useQuery({
    queryKey: queryKeys.users.directory(),
    queryFn: () => listUserDirectory(),
    enabled: personnelSelector,
    staleTime: 5 * 60 * 1000,
  });

  // ISO yyyy-MM-dd strings compare correctly as plain strings.
  const rangeInvalid = !!dateFrom && !!dateTo && dateTo < dateFrom;

  async function open(inline: boolean) {
    setError(null);
    if (!dateFrom || !dateTo) {
      setError("Select a start and end date.");
      return;
    }
    if (rangeInvalid) return;
    if (roomSelector === "required" && !roomId) {
      setError("Select a room.");
      return;
    }

    setBusy(true);
    try {
      const qs = new URLSearchParams({
        date_from: dateFrom,
        date_to: dateTo,
        inline: String(inline),
      });
      if (roomId) qs.set("room_id", roomId);
      if (userId) qs.set("user_id", userId);

      const blob = await apiClient.getBlob(`/facility/reports/${path}?${qs.toString()}`);
      const url = URL.createObjectURL(blob);
      if (inline) {
        window.open(url, "_blank", "noopener");
      } else {
        const link = document.createElement("a");
        link.href = url;
        link.download = `${filename}.pdf`;
        link.click();
      }
      // Revoked on the next tick so the new tab and the download both have
      // time to take the URL.
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      setError(e instanceof Error ? e.message : "That report could not be generated.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility / Reports</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">{title}</h1>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-4 max-w-2xl mx-auto w-full">
        <p className="text-xs text-muted-foreground">{subtitle}</p>

        <div className="rounded-xl border border-border bg-card p-4 flex flex-col gap-4">
          <div className="flex flex-wrap gap-4">
            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted-foreground">From</span>
              <input
                type="date"
                value={dateFrom}
                max={dateTo || undefined}
                onChange={(e) => setDateFrom(e.target.value)}
                className={fieldClass}
              />
            </label>
            <label className="flex flex-col gap-1 text-xs">
              <span className="text-muted-foreground">To</span>
              <input
                type="date"
                value={dateTo}
                min={dateFrom || undefined}
                onChange={(e) => setDateTo(e.target.value)}
                aria-invalid={rangeInvalid}
                className={cn(fieldClass, rangeInvalid && "border-destructive")}
              />
              {rangeInvalid && (
                <span className="text-destructive">End date must be on or after the start date.</span>
              )}
            </label>

            {roomSelector !== "none" && (
              <label className="flex flex-col gap-1 text-xs">
                <span className="text-muted-foreground">Room</span>
                <select
                  value={roomId}
                  onChange={(e) => setRoomId(e.target.value)}
                  className={fieldClass}
                >
                  <option value="">
                    {roomSelector === "required" ? "Select a room" : "All rooms"}
                  </option>
                  {rooms.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </label>
            )}

            {personnelSelector && (
              <label className="flex flex-col gap-1 text-xs">
                <span className="text-muted-foreground">Personnel</span>
                <select
                  value={userId}
                  onChange={(e) => setUserId(e.target.value)}
                  className={fieldClass}
                >
                  <option value="">Everyone</option>
                  {personnel.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.full_name ?? p.email}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => open(true)}
              disabled={busy || rangeInvalid}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-50 transition-colors"
            >
              <Printer className="size-3.5" />
              {busy ? "Generating…" : "Open"}
            </button>
            <button
              type="button"
              onClick={() => open(false)}
              disabled={busy || rangeInvalid}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors"
            >
              <Download className="size-3.5" />
              Download
            </button>
          </div>
        </div>

        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {error}
          </div>
        )}
      </div>
    </div>
  );
}
