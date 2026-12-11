"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2 } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { ApiError } from "@/lib/api-client";
import { todayIsoInZone } from "@/lib/format";
import { toast } from "@/lib/toast";
import { queryKeys } from "@/lib/query-keys";
import {
  createNecropsy,
  getNecropsies,
  FACILITY_LIMITS,
  numberFieldError,
  type NecropsyGroup,
  type NecropsySex,
  type ReservationResponse,
} from "@/lib/facility";

const inputClass =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

const GROUP_LABELS: Record<NecropsyGroup, string> = { main: "Main", recovery: "Recovery" };
const SEX_LABELS: Record<NecropsySex, string> = { male: "Male", female: "Female", both: "Both" };

/** Recording a necropsy is the mechanism that frees up capacity — it reduces
 * the reservation's occupancy from the chosen date through checkout on the
 * backend (facility/services.py::record_necropsy). "Remaining" below is
 * derived client-side from no_of_test_systems minus every recorded removal,
 * which matches the backend's own running total since over-removal is
 * rejected server-side. */
export function NecropsyPanel({ reservation }: { reservation: ReservationResponse }) {
  const qc = useQueryClient();
  const { formatDate, settings } = useSettings();
  // A necropsy records animals already removed, so its date can't be later
  // than today in the company time zone (CB-02) — nor past checkout.
  const today = todayIsoInZone(settings.timezone);
  const maxDate = reservation.checkout_date < today ? reservation.checkout_date : today;
  const [date, setDate] = useState(reservation.checkin_date);
  const [group, setGroup] = useState<NecropsyGroup>("main");
  const [sex, setSex] = useState<NecropsySex>("male");
  const [count, setCount] = useState("1");
  const [formError, setFormError] = useState<string | null>(null);

  const { data: necropsies = [], isLoading } = useQuery({
    queryKey: queryKeys.facility.reservations.necropsies(reservation.id),
    queryFn: () => getNecropsies(reservation.id),
  });

  const { mutate: record, isPending: saving, error: saveError } = useMutation({
    mutationFn: () =>
      createNecropsy(reservation.id, {
        date,
        group,
        sex,
        count_removed: Number(count) || 0,
      }),
    onSuccess: () => {
      setCount("1");
      toast("Necropsy recorded");
      qc.invalidateQueries({
        queryKey: queryKeys.facility.reservations.necropsies(reservation.id),
      });
    },
  });

  const countError = numberFieldError(count, { min: 1, max: FACILITY_LIMITS.count });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!date) return setFormError("Date is required.");
    if (date > today) return setFormError("Necropsy date can't be in the future.");
    if (!(Number(count) > 0)) return setFormError("Count must be greater than zero.");
    if (countError) return setFormError(`Count: ${countError}`);
    setFormError(null);
    record();
  }

  const removed = necropsies.reduce((sum, n) => sum + n.count_removed, 0);
  const remaining = reservation.no_of_test_systems - removed;
  const errorMessage =
    formError ??
    (saveError instanceof ApiError ? saveError.message : saveError ? "Failed to record necropsy." : null);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between rounded-lg border border-border bg-muted/20 px-3 py-2 text-sm">
        <span className="text-muted-foreground">Remaining test systems</span>
        <span className="font-medium text-foreground">
          {remaining} / {reservation.no_of_test_systems}
        </span>
      </div>

      <form onSubmit={handleSubmit} className="grid grid-cols-2 sm:grid-cols-4 gap-2 items-end">
        <div className="flex flex-col gap-1">
          <label className="text-[11px] text-muted-foreground">Date</label>
          <input
            type="date"
            value={date}
            min={reservation.checkin_date}
            max={maxDate}
            onChange={(e) => setDate(e.target.value)}
            className={inputClass}
          />
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] text-muted-foreground">Group</label>
          <select
            value={group}
            onChange={(e) => setGroup(e.target.value as NecropsyGroup)}
            className={inputClass}
          >
            <option value="main">Main</option>
            <option value="recovery">Recovery</option>
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] text-muted-foreground">Sex</label>
          <select value={sex} onChange={(e) => setSex(e.target.value as NecropsySex)} className={inputClass}>
            <option value="male">Male</option>
            <option value="female">Female</option>
            <option value="both">Both</option>
          </select>
        </div>
        <div className="flex flex-col gap-1">
          <label className="text-[11px] text-muted-foreground">Count</label>
          <input
            type="number"
            min={1}
            max={FACILITY_LIMITS.count}
            value={count}
            onChange={(e) => setCount(e.target.value)}
            aria-invalid={!!countError}
            className={inputClass}
          />
          {countError && <p className="text-[11px] text-destructive">{countError}</p>}
        </div>
        <div className="col-span-2 sm:col-span-4 flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Record Necropsy
          </button>
        </div>
      </form>

      {errorMessage && (
        <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="size-3.5 shrink-0" /> {errorMessage}
        </div>
      )}

      {isLoading ? (
        <div className="h-12 animate-pulse bg-muted rounded-lg" />
      ) : necropsies.length === 0 ? (
        <p className="text-xs text-muted-foreground">No necropsies recorded yet.</p>
      ) : (
        <div className="flex flex-col gap-1.5">
          {necropsies.map((n) => (
            <div
              key={n.id}
              className="flex items-center justify-between rounded-lg border border-border px-3 py-2 text-xs"
            >
              <span className="text-foreground">
                {formatDate(n.date)} · {GROUP_LABELS[n.group]} · {SEX_LABELS[n.sex]}
              </span>
              <span className="text-muted-foreground">
                {n.count_removed} removed{n.recorded_by_name ? ` · ${n.recorded_by_name}` : ""}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
