"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, AlertCircle, Search } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { StudyCombobox, type StudyRef } from "@/components/shared/StudyCombobox";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createReservation,
  getReservation,
  getReservations,
  getSpecies,
  getRoomAvailability,
  RESERVATION_STATE_LABELS,
  setTentativeReservation,
  updateReservation,
  type ReservationListItem,
  FACILITY_LIMITS,
  numberFieldError,
  type StudyType,
} from "@/lib/facility";
import { cn } from "@/lib/utils";

import { roomCapacityLabel } from "./ReservationLineEditor";

const inputClass =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** ERP-537 — a one-screen fast-book path: create in draft, immediately call
 * set-tentative in the same action, then hand off to the full detail page
 * (which already offers inline "Edit" — no separate confirmation screen
 * needed to reach ERP-523's full form).
 *
 * "Add to existing" mode (QA) instead books the room onto a reservation that
 * already exists — e.g. an ongoing study's — so the booking stays connected to
 * it rather than becoming a second, unrelated reservation. Only Draft and
 * Tentative reservations are offered: a Confirmed one's rooms are locked, the
 * same rule the reservation's own edit form follows. */
export function QuickReservationModal({
  open,
  onClose,
  initialRoomId,
  initialCheckinDate,
}: {
  open: boolean;
  onClose: () => void;
  initialRoomId?: string;
  initialCheckinDate?: string;
}) {
  const router = useRouter();
  const qc = useQueryClient();

  const [partner, setPartner] = useState<PartnerRef | null>(null);
  const [roomId, setRoomId] = useState(initialRoomId ?? "");
  const [checkinDate, setCheckinDate] = useState(initialCheckinDate ?? "");
  const [checkoutDate, setCheckoutDate] = useState(initialCheckinDate ?? "");
  const [noOfTestSystems, setNoOfTestSystems] = useState("");
  // The "Is Study Related" gate applies to every create path, quick-book
  // included — a study-related booking cannot be saved without its sponsor,
  // study number and study type, so those are asked for here too.
  const [isStudyRelated, setIsStudyRelated] = useState(true);
  const [study, setStudy] = useState<StudyRef | null>(null);
  const [manualStudyEntry, setManualStudyEntry] = useState(false);
  const [studyNumber, setStudyNumber] = useState("");
  const [noneStudyNumber, setNoneStudyNumber] = useState("");
  const [studyType, setStudyType] = useState<StudyType | "">("");
  const [speciesId, setSpeciesId] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [mode, setMode] = useState<"new" | "existing">("new");
  const [reservationSearch, setReservationSearch] = useState("");
  const [target, setTarget] = useState<ReservationListItem | null>(null);

  const linking = mode === "existing";
  // In "existing" mode the room is booked over the target's own window.
  const windowFrom = linking ? (target?.checkin_date ?? "") : checkinDate;
  const windowTo = linking ? (target?.checkout_date ?? "") : checkoutDate;

  const { data: speciesOptions = [] } = useQuery({
    queryKey: queryKeys.facility.species(),
    queryFn: () => getSpecies(),
    enabled: open,
    staleTime: 5 * 60 * 1000,
  });

  // A new booking's own species and headcount decide which shared rooms can
  // still take it; when adding a room to an existing reservation the list
  // item carries neither, so the picker falls back to "any space left".
  const pickerSpeciesId = linking ? undefined : speciesId || undefined;
  const pickerTestSystems = linking ? undefined : Number(noOfTestSystems) || undefined;
  const { data: availability = [] } = useQuery({
    queryKey: queryKeys.facility.rooms.availability({
      date_from: windowFrom,
      date_to: windowTo,
      excludeReservationId: target?.id,
      speciesId: pickerSpeciesId,
      testSystems: pickerTestSystems,
    }),
    queryFn: () =>
      getRoomAvailability({
        date_from: windowFrom,
        date_to: windowTo,
        exclude_reservation_id: linking ? target?.id : undefined,
        species_id: pickerSpeciesId,
        test_systems: pickerTestSystems,
      }),
    enabled: open && !!windowFrom && !!windowTo,
  });

  const search = reservationSearch.trim();
  const { data: candidates = [], isLoading: candidatesLoading } = useQuery({
    queryKey: queryKeys.facility.reservations.list({ quickReserveLink: true, q: search }),
    queryFn: async () => {
      // Only editable reservations can take another room.
      const pages = await Promise.all(
        (["draft", "tentative"] as const).map((state) =>
          getReservations({ state, q: search || undefined, size: 20 }),
        ),
      );
      return pages
        .flatMap((p) => p.items)
        .sort((a, b) => b.checkin_date.localeCompare(a.checkin_date));
    },
    enabled: open && linking && !target,
  });

  const { data: targetDetail } = useQuery({
    queryKey: queryKeys.facility.reservations.detail(target?.id ?? ""),
    queryFn: () => getReservation(target!.id),
    enabled: open && !!target,
  });
  const targetRoomIds = new Set(targetDetail?.lines.map((l) => l.room_id) ?? []);

  const { mutate: quickReserve, isPending, error: saveError } = useMutation({
    mutationFn: async () => {
      if (linking && target) {
        // Re-read rather than trusting the cached detail, so a room another
        // user added in the meantime isn't dropped by this replace-all update.
        const current = await getReservation(target.id);
        return updateReservation(target.id, {
          room_ids: [...current.lines.map((l) => l.room_id), roomId],
        });
      }
      const reservation = await createReservation({
        partner_id: partner?.id ?? null,
        checkin_date: checkinDate,
        checkout_date: checkoutDate,
        no_of_test_systems: Number(noOfTestSystems),
        species_id: speciesId,
        is_study_related: isStudyRelated,
        study_reference_id: manualStudyEntry ? null : (study?.id ?? null),
        study_number: studyNumber || null,
        none_study_number: noneStudyNumber || null,
        study_type: studyType || null,
        lines: [{ room_id: roomId, check_in: checkinDate, check_out: checkoutDate }],
      });
      return setTentativeReservation(reservation.id);
    },
    onSuccess: (reservation) => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.reservations.all() });
      reset();
      onClose();
      router.push(`/facility/reservations/${reservation.id}`);
    },
  });

  function reset() {
    setPartner(null);
    setRoomId("");
    setCheckinDate("");
    setCheckoutDate("");
    setNoOfTestSystems("");
    setIsStudyRelated(true);
    setStudy(null);
    setManualStudyEntry(false);
    setStudyNumber("");
    setNoneStudyNumber("");
    setStudyType("");
    setSpeciesId("");
    setFormError(null);
    setMode("new");
    setReservationSearch("");
    setTarget(null);
  }

  // A study-related booking takes its species from the picked study (Study
  // Radar's species, matched to HR's by name) and locks it there. Without a
  // picked study — not study-related, a manually typed study number, or a
  // study whose species has no HR match — the species is chosen by hand.
  const speciesFromStudy =
    isStudyRelated && !manualStudyEntry && study?.species_id ? study.species_id : null;
  const unmatchedStudySpecies =
    isStudyRelated && !manualStudyEntry && study && !study.species_id
      ? study.study_species_name ?? null
      : null;

  // Sponsor first, then one of its studies — same rule as the full form. A
  // study that doesn't belong to a newly picked sponsor is cleared.
  function handlePartnerChange(next: PartnerRef | null) {
    setPartner(next);
    if (next?.id === partner?.id) return;
    const belongs = !!next && !!study && (study.sponsor_id === next.id || study.client_id === next.id);
    if (study && !belongs) {
      setStudy(null);
      if (!manualStudyEntry) setStudyNumber("");
    }
  }

  function handleStudySelect(selected: StudyRef | null) {
    setStudy(selected);
    setStudyNumber(selected?.study_number ?? "");
    if (selected?.species_id) setSpeciesId(selected.species_id);
  }

  const testSystemsError = numberFieldError(noOfTestSystems, {
    min: 1,
    max: FACILITY_LIMITS.count,
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (linking) {
      if (!target) return setFormError("Select the reservation to add this room to.");
      if (!roomId) return setFormError("Select a room.");
      if (targetRoomIds.has(roomId))
        return setFormError("That room is already on this reservation.");
      setFormError(null);
      quickReserve();
      return;
    }
    if (isStudyRelated) {
      if (!partner) return setFormError("Sponsor/partner is required for a study-related reservation.");
      if (!studyNumber.trim()) return setFormError("Study number is required for a study-related reservation.");
      if (!studyType) return setFormError("Study type is required for a study-related reservation.");
    } else if (!noneStudyNumber.trim()) {
      return setFormError("Reference number is required when the reservation is not study related.");
    }
    if (!speciesId) return setFormError("Species is required.");
    if (!noOfTestSystems.trim()) return setFormError("Number of Test Systems is required.");
    if (!roomId) return setFormError("Select a room.");
    if (!checkinDate || !checkoutDate) return setFormError("Check-in and check-out dates are required.");
    if (checkoutDate < checkinDate) return setFormError("Checkout date must be on or after check-in date.");
    if (testSystemsError) return setFormError(`Number of Test Systems: ${testSystemsError}`);
    setFormError(null);
    quickReserve();
  }

  const errorMessage =
    formError ?? (saveError instanceof ApiError ? saveError.message : saveError ? "Failed to save." : null);

  return (
    <Modal open={open} onClose={() => { reset(); onClose(); }} title="Quick Reserve">
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        {errorMessage && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {errorMessage}
          </div>
        )}

        <div className="flex items-center gap-1 self-start rounded-lg border border-border bg-muted/40 p-1">
          {(
            [
              { value: "new", label: "New reservation" },
              { value: "existing", label: "Add to existing reservation" },
            ] as const
          ).map((tab) => (
            <button
              key={tab.value}
              type="button"
              onClick={() => {
                setMode(tab.value);
                setFormError(null);
              }}
              className={cn(
                "rounded-md px-3 py-1 text-xs font-medium transition-colors",
                mode === tab.value
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:text-foreground",
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {linking ? (
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Reservation<span className="text-destructive ml-0.5">*</span>
            </label>
            {target ? (
              <div className="flex items-start justify-between gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs">
                <div className="flex flex-col gap-0.5">
                  <span className="font-medium text-foreground">
                    {target.reservation_no}
                    {target.study_number ? ` · ${target.study_number}` : ""}
                  </span>
                  <span className="text-muted-foreground">
                    {target.partner_name || "No sponsor"} · {target.checkin_date} →{" "}
                    {target.checkout_date} · {RESERVATION_STATE_LABELS[target.state]}
                  </span>
                  {targetDetail && (
                    <span className="text-muted-foreground">
                      Rooms: {targetDetail.lines.map((l) => l.room_name).join(", ") || "none"}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setTarget(null);
                    setRoomId(initialRoomId ?? "");
                  }}
                  className="shrink-0 text-primary hover:underline"
                >
                  Change
                </button>
              </div>
            ) : (
              <>
                <div className="relative">
                  <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                  <input
                    type="text"
                    value={reservationSearch}
                    onChange={(e) => setReservationSearch(e.target.value)}
                    placeholder="Search by reservation or study number…"
                    className={cn(inputClass, "w-full pl-8")}
                  />
                </div>
                <div className="flex max-h-48 flex-col overflow-auto rounded-lg border border-border">
                  {candidatesLoading ? (
                    <p className="flex items-center gap-1.5 px-3 py-2 text-xs text-muted-foreground">
                      <Loader2 className="size-3.5 animate-spin" /> Searching…
                    </p>
                  ) : candidates.length === 0 ? (
                    <p className="px-3 py-2 text-xs text-muted-foreground">
                      No Draft or Tentative reservations match. A Confirmed reservation must be
                      set back to Draft before rooms can be added.
                    </p>
                  ) : (
                    candidates.map((r) => (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => setTarget(r)}
                        className="flex flex-col items-start gap-0.5 border-b border-border px-3 py-2 text-left text-xs last:border-0 hover:bg-muted/40 transition-colors"
                      >
                        <span className="font-medium text-foreground">
                          {r.reservation_no}
                          {r.study_number ? ` · ${r.study_number}` : ""}
                        </span>
                        <span className="text-muted-foreground">
                          {r.partner_name || "No sponsor"} · {r.checkin_date} → {r.checkout_date} ·{" "}
                          {RESERVATION_STATE_LABELS[r.state]}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              </>
            )}
          </div>
        ) : (
          <>
          <label className="flex items-start gap-2 rounded-lg border border-border bg-muted/20 px-3 py-2.5 text-xs text-foreground">
            <input
              type="checkbox"
              checked={isStudyRelated}
              onChange={(e) => setIsStudyRelated(e.target.checked)}
              className="mt-0.5 size-3.5 rounded border-border"
            />
            <span>
              Is Study Related
              <span className="block text-muted-foreground">
                Uncheck to book against a plain reference number with no sponsor or study.
              </span>
            </span>
          </label>

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Sponsor / Partner
              {isStudyRelated && <span className="text-destructive ml-0.5">*</span>}
            </label>
            <PartnerCombobox value={partner} onChange={handlePartnerChange} />
          </div>

          {isStudyRelated ? (
            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">
                  Study<span className="text-destructive ml-0.5">*</span>
                </label>
                {manualStudyEntry ? (
                  <>
                    <input
                      type="text"
                      value={studyNumber}
                      onChange={(e) => setStudyNumber(e.target.value)}
                      placeholder={partner ? "e.g. STU-2026-014" : "Select a sponsor first"}
                      disabled={!partner}
                      className={`${inputClass} disabled:cursor-not-allowed disabled:opacity-50`}
                    />
                    <button
                      type="button"
                      onClick={() => setManualStudyEntry(false)}
                      className="self-start text-xs text-primary hover:underline"
                    >
                      Search studies instead
                    </button>
                  </>
                ) : (
                  <>
                    <StudyCombobox
                      value={study}
                      onChange={handleStudySelect}
                      partnerId={partner?.id}
                      disabled={!partner}
                      placeholder={partner ? `Search ${partner.name}'s studies…` : "Select a sponsor first"}
                    />
                    <button
                      type="button"
                      onClick={() => setManualStudyEntry(true)}
                      className="self-start text-xs text-muted-foreground hover:text-foreground hover:underline"
                    >
                      No matching study? Enter manually
                    </button>
                  </>
                )}
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs font-medium text-muted-foreground">
                  Study Type<span className="text-destructive ml-0.5">*</span>
                </label>
                <select
                  value={studyType}
                  onChange={(e) => setStudyType(e.target.value as StudyType | "")}
                  className={inputClass}
                >
                  <option value="">Select a study type</option>
                  <option value="in_life">In-Life</option>
                  <option value="histo">Histo</option>
                </select>
              </div>
            </div>
          ) : (
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">
                Reference Number<span className="text-destructive ml-0.5">*</span>
              </label>
              <input
                type="text"
                value={noneStudyNumber}
                onChange={(e) => setNoneStudyNumber(e.target.value)}
                placeholder="e.g. REF-2026-014"
                className={inputClass}
              />
            </div>
          )}

          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Species<span className="text-destructive ml-0.5">*</span>
            </label>
            <select
              value={speciesFromStudy ?? speciesId}
              onChange={(e) => setSpeciesId(e.target.value)}
              disabled={!!speciesFromStudy}
              title={speciesFromStudy ? "Set by the selected study" : undefined}
              className={`${inputClass} disabled:cursor-not-allowed disabled:opacity-70`}
            >
              <option value="">Select a species</option>
              {speciesOptions.map((sp) => (
                <option key={sp.id} value={sp.id}>
                  {sp.name}
                </option>
              ))}
            </select>
            {speciesFromStudy ? (
              <p className="text-xs text-muted-foreground">Filled in from the selected study.</p>
            ) : unmatchedStudySpecies ? (
              <p className="text-xs text-amber-600 dark:text-amber-400">
                The study&apos;s species ({unmatchedStudySpecies}) has no matching species in HR — pick one.
              </p>
            ) : null}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Check-in</label>
              <input type="date" value={checkinDate} onChange={(e) => setCheckinDate(e.target.value)} className={inputClass} />
            </div>
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-muted-foreground">Check-out</label>
              <input type="date" value={checkoutDate} onChange={(e) => setCheckoutDate(e.target.value)} className={inputClass} />
            </div>
          </div>
          </>
        )}

        <div className="flex flex-col gap-1">
          <label className="text-xs font-medium text-muted-foreground">Room</label>
          <select value={roomId} onChange={(e) => setRoomId(e.target.value)} className={inputClass}>
            <option value="">Select a room</option>
            {availability.map((a) => {
              const alreadyOn = linking && targetRoomIds.has(a.room_id);
              return (
                <option
                  key={a.room_id}
                  value={a.room_id}
                  disabled={(!a.available && a.room_id !== roomId) || alreadyOn}
                >
                  {alreadyOn
                    ? `${a.room_name} — already on this reservation`
                    : roomCapacityLabel(a.room_name, a)}
                </option>
              );
            })}
          </select>
        </div>

        {!linking && (
          <div className="flex flex-col gap-1">
            <label className="text-xs font-medium text-muted-foreground">
              Number of Test Systems<span className="text-destructive ml-0.5">*</span>
            </label>
            <input
              type="number"
              min={1}
              max={FACILITY_LIMITS.count}
              value={noOfTestSystems}
              onChange={(e) => setNoOfTestSystems(e.target.value)}
              aria-invalid={!!testSystemsError}
              className={inputClass}
            />
            {testSystemsError && <p className="text-xs text-destructive">{testSystemsError}</p>}
          </div>
        )}

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => { reset(); onClose(); }}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={isPending}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {isPending && <Loader2 className="size-3.5 animate-spin" />}
            {linking ? "Add Room" : "Reserve"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
