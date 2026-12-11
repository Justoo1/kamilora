"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, AlertCircle } from "lucide-react";

import { PartnerCombobox, type PartnerRef } from "@/components/shared/PartnerCombobox";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { StudyCombobox, type StudyRef } from "@/components/shared/StudyCombobox";
import { useSettings } from "@/context/settings-context";
import { getPartner } from "@/lib/partners";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  createColorScheme,
  createReservation,
  getSpecies,
  updateReservation,
  type ReservationResponse,
  type StudyType,
  FACILITY_LIMITS,
  FACILITY_TEXT_LIMITS,
  numberFieldError,
} from "@/lib/facility";

import { ColorSchemeEditor, type ColorRow } from "./ColorSchemeEditor";
import { refreshReservationChatter } from "./ListControls";
import { ReservationLineEditor, newLine, type LineItem } from "./ReservationLineEditor";

function Field({
  label,
  required,
  error,
  children,
}: {
  label: string;
  required?: boolean;
  /** The API's or the client check's message for this field (CB-18). */
  error?: string | null;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  );
}

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">{title}</h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

const inputClass =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

type Props =
  | { mode: "create" }
  | { mode: "edit"; reservation: ReservationResponse; onSaved?: (r: ReservationResponse) => void; onCancel?: () => void };

export function ReservationFormContent(props: Props) {
  const router = useRouter();
  const qc = useQueryClient();
  const isEdit = props.mode === "edit";
  const existing = isEdit ? props.reservation : undefined;

  const { formatDateTime } = useSettings();
  const [partner, setPartner] = useState<PartnerRef | null>(null);
  // Until the user picks a sponsor, the form still holds the stored one (the
  // combobox fills in asynchronously) — so it doesn't read as an edit.
  const [partnerTouched, setPartnerTouched] = useState(false);

  // Edit mode starts with only partner_id (ReservationResponse has no
  // partner_name) — fetch the partner once to populate the combobox's
  // display value. A non-study-related reservation may have no sponsor at all,
  // hence the partner_id guard rather than just `!!existing`.
  const { data: existingPartner } = useQuery({
    queryKey: queryKeys.partners.detail(existing?.partner_id ?? ""),
    queryFn: () => getPartner(existing!.partner_id!),
    enabled: isEdit && !!existing?.partner_id,
  });
  useEffect(() => {
    if (existingPartner) setPartner({ id: existingPartner.id, name: existingPartner.name });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [existingPartner?.id]);
  const [checkinDate, setCheckinDate] = useState(existing?.checkin_date ?? "");
  const [checkoutDate, setCheckoutDate] = useState(existing?.checkout_date ?? "");
  const [lines, setLines] = useState<LineItem[]>(
    existing
      ? existing.lines.map((l) => ({
          _key: l.id,
          room_type_id: l.room_type_id ?? "",
          room_id: l.room_id,
          check_in: l.check_in,
          check_out: l.check_out,
        }))
      : [newLine("", "")],
  );
  // Blank (not "0") on a new reservation, so the required check catches it.
  const [noOfTestSystems, setNoOfTestSystems] = useState(
    existing?.no_of_test_systems ? String(existing.no_of_test_systems) : "",
  );
  const [speciesId, setSpeciesId] = useState(existing?.species_id ?? "");
  // Legacy Odoo's `is_study`. New reservations default to study-related, which
  // is what nearly every booking in this vivarium is.
  const [isStudyRelated, setIsStudyRelated] = useState(existing?.is_study_related ?? true);
  const [study, setStudy] = useState<StudyRef | null>(
    existing?.study_reference_id
      ? {
          id: existing.study_reference_id,
          study_number: existing.study_number,
          title: existing.study_title ?? existing.study_number ?? "",
          // Not carried on ReservationResponse — only used to re-trigger
          // auto-population on a fresh handleStudySelect, not needed here.
          sponsor_id: null,
          sponsor_name: null,
          client_id: null,
          client_name: null,
          study_director_id: null,
          study_director_name: null,
          study_coordinator_id: null,
          study_coordinator_name: null,
          lead_technician_id: null,
          lead_technician_name: null,
        }
      : null,
  );
  // Not every legitimate study-related booking has a Projects record yet
  // (legacy studies, or studies predating Projects) — the picker is the
  // default, but an editor can drop back to a free-text reference.
  const [manualStudyEntry, setManualStudyEntry] = useState(
    !!existing && !existing.study_reference_id && !!existing.study_number,
  );
  const [studyNumber, setStudyNumber] = useState(existing?.study_number ?? "");
  const [noneStudyNumber, setNoneStudyNumber] = useState(existing?.none_study_number ?? "");
  const [studyType, setStudyType] = useState<StudyType | "">(existing?.study_type ?? "");
  const [studyDirector, setStudyDirector] = useState(existing?.study_director ?? "");
  const [coordinator, setCoordinator] = useState(existing?.coordinator ?? "");
  const [leadTechnician, setLeadTechnician] = useState(existing?.lead_technician ?? "");
  // Create mode only — a colour scheme is a nested row under a reservation that
  // does not exist yet, so these are posted right after the create returns.
  const [colorRows, setColorRows] = useState<ColorRow[]>([]);
  const [routeSc, setRouteSc] = useState(String(existing?.route_sc_count ?? 0));
  const [routeIv, setRouteIv] = useState(String(existing?.route_iv_count ?? 0));
  const [routePo, setRoutePo] = useState(String(existing?.route_po_count ?? 0));
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  /** Wrap a field setter so editing it clears that field's error (CB-20). */
  function edit<T>(setter: (v: T) => void, ...apiFields: string[]) {
    return (v: T) => {
      setter(v);
      setFieldErrors((prev) => apiFields.reduce((acc, f) => clearField(acc, f), prev));
    };
  }

  // Species is HR master data (HR → Training Setup → Species), read through
  // facility's own `facility:read`-gated projection.
  const { data: speciesOptions = [] } = useQuery({
    queryKey: queryKeys.facility.species(),
    queryFn: () => getSpecies(),
    staleTime: 5 * 60 * 1000,
  });

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: async () => {
      const shared = {
        no_of_test_systems: Number(noOfTestSystems),
        species_id: speciesId,
        is_study_related: isStudyRelated,
        study_reference_id: manualStudyEntry ? null : (study?.id ?? null),
        // Sent as typed either way — the backend never clears the study fields
        // implicitly, so unchecking the toggle keeps whatever was entered and
        // re-checking it brings the values straight back.
        study_number: studyNumber.trim() || null,
        none_study_number: noneStudyNumber.trim() || null,
        study_type: studyType || null,
        study_director: studyDirector.trim() || null,
        coordinator: coordinator.trim() || null,
        lead_technician: leadTechnician.trim() || null,
        // Blank means none; anything else was already checked to be a whole
        // number in range, so what's sent is what's shown (CB-08).
        route_sc_count: routeSc.trim() === "" ? 0 : Number(routeSc),
        route_iv_count: routeIv.trim() === "" ? 0 : Number(routeIv),
        route_po_count: routePo.trim() === "" ? 0 : Number(routePo),
        notes: notes.trim() || null,
      };
      if (isEdit && existing) {
        // Only sent when the set of rooms actually changed, so an unrelated
        // edit never trips the room checks.
        const roomIds = lines.map((l) => l.room_id);
        const roomsChanged =
          [...roomIds].sort().join() !== existing.lines.map((l) => l.room_id).sort().join();
        return updateReservation(existing.id, {
          partner_id: partner?.id ?? null,
          checkin_date: checkinDate,
          checkout_date: checkoutDate,
          ...shared,
          ...(roomsChanged ? { room_ids: roomIds } : {}),
        });
      }
      let created = await createReservation({
        partner_id: partner?.id ?? null,
        checkin_date: checkinDate,
        checkout_date: checkoutDate,
        // Per-line dates are no longer editable (they never were in legacy) —
        // every room takes the header window. The API still requires them.
        lines: lines.map((l) => ({
          room_id: l.room_id,
          check_in: checkinDate,
          check_out: checkoutDate,
        })),
        ...shared,
      });
      // Sequential: each POST returns the whole reservation, so the last
      // response is the one carrying every colour scheme.
      for (const row of colorRows) {
        created = await createColorScheme(created.id, {
          study_number: row.study_number.trim() || null,
          color: row.color,
        });
      }
      return created;
    },
    onSuccess: (saved) => {
      qc.invalidateQueries({ queryKey: queryKeys.facility.reservations.all() });
      // The record's chatter (tracked field changes) refreshes too (CB-25).
      refreshReservationChatter(saved.id);
      setFieldErrors({});
      setFormError(null);
      toast("Saved");
      if (isEdit) {
        props.onSaved?.(saved);
      } else {
        router.push(`/facility/reservations/${saved.id}`);
      }
    },
    onError: (err) => {
      const fields = fieldErrorsFrom(err);
      // The API names rooms "room_ids"/"lines"; the form shows them under Rooms.
      if (fields.room_ids) fields.lines = fields.room_ids;
      setFieldErrors(fields);
      setFormError(formErrorFrom(err));
    },
  });

  const countLimit = { min: 0, max: FACILITY_LIMITS.count };
  const numberErrors = {
    noOfTestSystems: numberFieldError(noOfTestSystems, { min: 1, max: FACILITY_LIMITS.count }),
    routeSc: numberFieldError(routeSc, countLimit),
    routeIv: numberFieldError(routeIv, countLimit),
    routePo: numberFieldError(routePo, countLimit),
  };

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every problem at once, each under its own field (CB-18). Mirrors the
    // backend's conditional gate exactly
    // (facility/services._validate_study_related_requirements).
    const errors: FieldErrors = {};
    if (isStudyRelated) {
      if (!partner) errors.partner_id = "Sponsor/partner is required for a study-related reservation.";
      if (!studyNumber.trim()) errors.study_number = "Study number is required for a study-related reservation.";
      if (!studyType) errors.study_type = "Study type is required for a study-related reservation.";
    } else if (!noneStudyNumber.trim()) {
      errors.none_study_number = "Reference number is required when the reservation is not study related.";
    }
    if (!checkinDate) errors.checkin_date = "Check-in is required.";
    if (!checkoutDate) errors.checkout_date = "Check-out is required.";
    else if (checkinDate && checkoutDate < checkinDate) {
      errors.checkout_date = "Check-out must be on or after Check-in.";
    }
    if (!(speciesFromStudy ?? speciesId)) errors.species_id = "Species is required.";
    if (!noOfTestSystems.trim()) errors.no_of_test_systems = "Number of Test Systems is required.";
    else if (numberErrors.noOfTestSystems) errors.no_of_test_systems = numberErrors.noOfTestSystems;
    if (numberErrors.routeSc) errors.route_sc_count = numberErrors.routeSc;
    if (numberErrors.routeIv) errors.route_iv_count = numberErrors.routeIv;
    if (numberErrors.routePo) errors.route_po_count = numberErrors.routePo;
    if (lines.length === 0) errors.lines = "Add at least one room.";
    else if (lines.some((l) => !l.room_id)) errors.lines = "Every room line needs a room selected.";
    // A colour row with no study number falls back to the reservation's own; if
    // that is blank too the backend has nothing to key the colour on.
    if (!isEdit && !studyNumber.trim() && colorRows.some((r) => !r.study_number.trim()))
      errors.color_schemes = "Every colour needs a study number.";
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save();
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

  // The sponsor is picked first and the Study picker only offers that
  // sponsor's studies, so a study chosen under one sponsor can't silently
  // stay attached after the sponsor changes — it is cleared instead.
  function handlePartnerChange(next: PartnerRef | null) {
    setPartner(next);
    setPartnerTouched(true);
    setFieldErrors((prev) => clearField(prev, "partner_id"));
    if (next?.id === partner?.id) return;
    const belongs = !!next && !!study && (study.sponsor_id === next.id || study.client_id === next.id);
    if (study && !belongs) {
      setStudy(null);
      if (!manualStudyEntry) setStudyNumber("");
    }
  }

  function handleStudySelect(selected: StudyRef | null) {
    setStudy(selected);
    setFieldErrors((prev) => clearField(clearField(prev, "study_number"), "species_id"));
    setStudyNumber(selected?.study_number ?? "");
    if (selected?.species_id) setSpeciesId(selected.species_id);
    // Auto-populate the study team from the study, but only as a convenience
    // default — every field stays freely editable afterward. The sponsor is
    // not touched: it was chosen first, and the picker only lists its studies.
    if (selected) {
      setStudyDirector(selected.study_director_name ?? "");
      setCoordinator(selected.study_coordinator_name ?? "");
      setLeadTechnician(selected.lead_technician_name ?? "");
    }
  }

  // Unsaved-changes guard (CB-22): compare what the form holds now with
  // what it opened with.
  const snapshot = JSON.stringify({
    partner: partnerTouched ? (partner?.id ?? null) : (existing?.partner_id ?? null),
    checkinDate,
    checkoutDate,
    rooms: lines.map((l) => l.room_id),
    noOfTestSystems,
    speciesId,
    isStudyRelated,
    study: study?.id ?? null,
    studyNumber,
    noneStudyNumber,
    studyType,
    studyDirector,
    coordinator,
    leadTechnician,
    colors: colorRows.map((r) => [r.study_number, r.color]),
    routeSc,
    routeIv,
    routePo,
    notes,
  });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const initialSnapshot = useMemo(() => snapshot, []);
  const dirty = snapshot !== initialSnapshot;
  const { guard, dialog: unsavedDialog } = useUnsavedChanges(dirty && !saving);

  function handleCancel() {
    guard(() => {
      if (isEdit) props.onCancel?.();
      else router.back();
    });
  }

  const errorMessage = formError;

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full" noValidate>
      {unsavedDialog}
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Facility / {isEdit ? "Edit Reservation" : "New Reservation"}</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            {isEdit ? existing!.reservation_no : "New Reservation"}
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={handleCancel}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving || (isEdit && !dirty)}
            title={isEdit && !dirty ? "Nothing has changed yet" : undefined}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            {isEdit ? "Save Changes" : "Save"}
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {errorMessage && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {errorMessage}
          </div>
        )}

        <SectionCard title="Study Information">
          <div className="pt-4">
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
                  A study-related reservation needs a sponsor, a study number and a study
                  type. Uncheck it to book against a plain reference number instead.
                </span>
              </span>
            </label>
          </div>
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field label="Sponsor / Partner" required={isStudyRelated} error={fieldErrors.partner_id}>
              <PartnerCombobox value={partner} onChange={handlePartnerChange} />
            </Field>
            {isStudyRelated ? (
              <>
                <Field label="Study" required error={fieldErrors.study_number ?? fieldErrors.study_reference_id}>
                  {manualStudyEntry ? (
                    <div className="flex flex-col gap-1">
                      <input
                        type="text"
                        value={studyNumber}
                        maxLength={FACILITY_TEXT_LIMITS.studyNumber}
                        onChange={(e) => edit(setStudyNumber, "study_number")(e.target.value)}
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
                    </div>
                  ) : (
                    <div className="flex flex-col gap-1">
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
                    </div>
                  )}
                </Field>
                <Field label="Study Type" required error={fieldErrors.study_type}>
                  <select
                    value={studyType}
                    onChange={(e) => edit(setStudyType, "study_type")(e.target.value as StudyType | "")}
                    className={inputClass}
                  >
                    <option value="">Select a study type</option>
                    <option value="in_life">In-Life</option>
                    <option value="histo">Histo</option>
                  </select>
                </Field>
              </>
            ) : (
              <Field label="Reference Number" required error={fieldErrors.none_study_number}>
                <input
                  type="text"
                  value={noneStudyNumber}
                  maxLength={FACILITY_TEXT_LIMITS.studyNumber}
                  onChange={(e) => edit(setNoneStudyNumber, "none_study_number")(e.target.value)}
                  placeholder="e.g. REF-2026-014"
                  className={inputClass}
                />
              </Field>
            )}
            <Field label="Study Director" error={fieldErrors.study_director}>
              <input
                type="text"
                value={studyDirector}
                maxLength={FACILITY_TEXT_LIMITS.person}
                onChange={(e) => edit(setStudyDirector, "study_director")(e.target.value)}
                placeholder="Optional"
                className={inputClass}
              />
            </Field>
            <Field label="Coordinator" error={fieldErrors.coordinator}>
              <input
                type="text"
                value={coordinator}
                maxLength={FACILITY_TEXT_LIMITS.person}
                onChange={(e) => edit(setCoordinator, "coordinator")(e.target.value)}
                placeholder="Optional"
                className={inputClass}
              />
            </Field>
            <Field label="Lead Technician" error={fieldErrors.lead_technician}>
              <input
                type="text"
                value={leadTechnician}
                maxLength={FACILITY_TEXT_LIMITS.person}
                onChange={(e) => edit(setLeadTechnician, "lead_technician")(e.target.value)}
                placeholder="Optional"
                className={inputClass}
              />
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Reservation Details">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Field
              label="Number of Test Systems"
              required
              error={numberErrors.noOfTestSystems ?? fieldErrors.no_of_test_systems}
            >
              <input
                type="number"
                min={1}
                max={FACILITY_LIMITS.count}
                step={1}
                value={noOfTestSystems}
                onChange={(e) => edit(setNoOfTestSystems, "no_of_test_systems")(e.target.value)}
                aria-invalid={!!(numberErrors.noOfTestSystems ?? fieldErrors.no_of_test_systems)}
                className={inputClass}
              />
            </Field>
            <Field label="Check-in Date" required error={fieldErrors.checkin_date}>
              <input
                type="date"
                value={checkinDate}
                max={checkoutDate || undefined}
                onChange={(e) => edit(setCheckinDate, "checkin_date", "checkout_date")(e.target.value)}
                className={inputClass}
              />
            </Field>
            <Field label="Check-out Date" required error={fieldErrors.checkout_date}>
              <input
                type="date"
                value={checkoutDate}
                min={checkinDate || undefined}
                onChange={(e) => edit(setCheckoutDate, "checkout_date")(e.target.value)}
                aria-invalid={!!fieldErrors.checkout_date}
                className={inputClass}
              />
            </Field>
            <Field label="Species" required error={fieldErrors.species_id}>
              {speciesFromStudy ? (
                <p
                  className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-sm text-muted-foreground"
                  title="Set by the selected study"
                >
                  {speciesOptions.find((sp) => sp.id === speciesFromStudy)?.name ?? "—"}
                </p>
              ) : (
                <SearchableSelect
                  value={speciesId}
                  onChange={edit(setSpeciesId, "species_id")}
                  options={speciesOptions.map((sp) => ({ value: sp.id, label: sp.name }))}
                  placeholder="Select a species"
                />
              )}
              {speciesFromStudy ? (
                <p className="text-xs text-muted-foreground">Filled in from the selected study.</p>
              ) : unmatchedStudySpecies ? (
                <p className="text-xs text-amber-600 dark:text-amber-400">
                  The study&apos;s species ({unmatchedStudySpecies}) has no matching species in HR — pick one.
                </p>
              ) : null}
            </Field>
            <Field label="Reservation Entered">
              <p className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-sm text-muted-foreground">
                {existing?.created_at ? formatDateTime(existing.created_at) : "Set automatically on save"}
              </p>
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Rooms">
          <div className="py-4">
            <ReservationLineEditor
              lines={lines}
              onChange={setLines}
              headerCheckIn={checkinDate}
              headerCheckOut={checkoutDate}
              excludeReservationId={existing?.id}
              speciesId={speciesId}
              testSystems={Number(noOfTestSystems) || undefined}
            />
            {fieldErrors.lines && <p className="mt-2 text-xs text-destructive">{fieldErrors.lines}</p>}
            {isEdit && (
              <p className="mt-2 text-xs text-muted-foreground">
                Rooms can be changed while the reservation is Draft or Tentative. Once
                it&apos;s Confirmed they&apos;re locked — set it back to Draft to change them.
              </p>
            )}
          </div>
        </SectionCard>

        {!isEdit && (
          <SectionCard title="Study Colour">
            <div className="py-4">
              <ColorSchemeEditor
                rows={colorRows}
                onChange={setColorRows}
                defaultStudyNumber={studyNumber}
              />
              {fieldErrors.color_schemes && (
                <p className="mt-2 text-xs text-destructive">{fieldErrors.color_schemes}</p>
              )}
            </div>
          </SectionCard>
        )}

        <SectionCard title="Dosing Routes">
          <div className="py-4 grid grid-cols-3 gap-4">
            <Field label="SC" error={numberErrors.routeSc ?? fieldErrors.route_sc_count}>
              <input
                type="number"
                min={0}
                max={FACILITY_LIMITS.count}
                step={1}
                value={routeSc}
                onChange={(e) => edit(setRouteSc, "route_sc_count")(e.target.value)}
                aria-invalid={!!(numberErrors.routeSc ?? fieldErrors.route_sc_count)}
                className={inputClass}
              />
            </Field>
            <Field label="IV" error={numberErrors.routeIv ?? fieldErrors.route_iv_count}>
              <input
                type="number"
                min={0}
                max={FACILITY_LIMITS.count}
                step={1}
                value={routeIv}
                onChange={(e) => edit(setRouteIv, "route_iv_count")(e.target.value)}
                aria-invalid={!!(numberErrors.routeIv ?? fieldErrors.route_iv_count)}
                className={inputClass}
              />
            </Field>
            <Field label="PO" error={numberErrors.routePo ?? fieldErrors.route_po_count}>
              <input
                type="number"
                min={0}
                max={FACILITY_LIMITS.count}
                step={1}
                value={routePo}
                onChange={(e) => edit(setRoutePo, "route_po_count")(e.target.value)}
                aria-invalid={!!(numberErrors.routePo ?? fieldErrors.route_po_count)}
                className={inputClass}
              />
            </Field>
          </div>
        </SectionCard>

        <SectionCard title="Notes">
          <div className="py-4">
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              rows={4}
              className={`${inputClass} w-full`}
            />
          </div>
        </SectionCard>
      </div>
    </form>
  );
}
