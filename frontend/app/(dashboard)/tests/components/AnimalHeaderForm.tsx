"use client";

import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";

import { queryKeys } from "@/lib/query-keys";
import { todayIsoInZone } from "@/lib/format";
import { useOptionalSettings } from "@/context/settings-context";
import { createSpecies, getSpeciesList } from "@/lib/hr";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  createColonyStatus,
  createLocation,
  createTestSystem,
  getClientOptions,
  getColonyStatuses,
  getLocations,
  getStrains,
  getTestSystems,
  updateTestSystem,
  type TestSystem,
  type TestSystemCreate,
  type TestSystemUpdate,
} from "@/lib/test-management";
import { ErrorState, todayISO } from "./shared";
import { QuickCreate } from "./QuickCreate";
import { SuggestInput } from "./SuggestInput";

/**
 * The upper section of the animal's page — Odoo's form, field for field — as
 * a form. One component for creating and for editing, so the two never drift
 * apart and the staff type into the same layout either way.
 *
 * Editing locks the identity fields. Which animal a record IS — ID number,
 * species, sex, date of birth — needs `amend_identity`, which only Admin
 * holds; the rest is a running record anyone with `update` may correct. Locked
 * fields are shown and disabled rather than hidden: a vet who cannot change the
 * species still needs to see it.
 *
 * Species, status and location can be created from here (the "+" beside the
 * picker), which is what Odoo's `can_create` on those fields did.
 *
 * Protein dosed and surgery attempted are not on this form: the users removed
 * them. They are left out of the draft too, so a save never sends them and
 * the record keeps whatever it holds. (Implant date is gone from Kamilora
 * altogether, 2026-11-08.)
 *
 * Date of arrival, supplier and PO number are back (user feedback,
 * 2026-11-18). Like the strain, the arrival date and the supplier are locked
 * once recorded and open to anyone while blank: the person unpacking the
 * crate fills them in. The PO number is never locked, so a typo can be put
 * right by whoever made it (Nii, 2026-11-18).
 */
const FORM_ID = "animal-header-form";
/** The server's rule: no real chip ID is shorter (Nii, 2026-10-12). */
const MIN_CHIP_ID_LENGTH = 4;

export function AnimalHeaderForm({
  animal,
  onSaved,
  onCancel,
  actionsIn,
  onSpeciesChange,
  onBirthDateChange,
  onLocationChange,
}: {
  /** Omitted when creating. */
  animal?: TestSystem;
  onSaved: (saved: TestSystem) => void;
  onCancel: () => void;
  /** Where the Save and Cancel buttons go. The create and edit pages both
   *  pass a slot in their sticky page header, so the buttons sit top right
   *  and the form runs straight into the tabs (Nii, 2026-10-06 and
   *  2026-10-09). `null` while that slot mounts: nothing is drawn rather
   *  than a flash of buttons under the form. Left out, they go under it. */
  actionsIn?: HTMLElement | null;
  /** The create page listens, so the tabs below can take the species' unit
   *  (grams for marmosets) and vaccine list before the animal exists. */
  onSpeciesChange?: (speciesId: string | undefined) => void;
  /** The create page listens, so no line below can be dated before birth. */
  onBirthDateChange?: (date: string | undefined) => void;
  /** The create page listens: a cage movement added below starts there. */
  onLocationChange?: (name: string | undefined) => void;
}) {
  const qc = useQueryClient();
  const perms = useAppPermissions("test_management");
  // Nothing is locked on a new animal: there is no identity yet to protect.
  const locked = Boolean(animal) && !perms.has("amend_identity");
  const [error, setError] = useState<string | null>(null);

  const [draft, setDraft] = useState<TestSystemUpdate>(
    animal
      ? {
          name: animal.name,
          species_id: animal.species?.id ?? undefined,
          strain_id: animal.strain?.id ?? null,
          sex: animal.sex,
          status_id: animal.status?.id ?? null,
          location_id: animal.location?.id ?? null,
          maternal_chip_id: animal.maternal_chip_id,
          paternal_chip_id: animal.paternal_chip_id,
          born_in_house: animal.born_in_house,
          date_of_birth: animal.date_of_birth,
          date_of_death: animal.date_of_death,
          date_of_arrival: animal.date_of_arrival,
          vendor_id: animal.vendor?.id ?? null,
          po_number: animal.po_number,
          chip_id: animal.chip_id,
          temperament: animal.temperament,
          additional_notes: animal.additional_notes,
        }
      : { species_id: "" },
  );

  const set = <K extends keyof TestSystemUpdate>(key: K, value: TestSystemUpdate[K]) =>
    setDraft((d) => ({ ...d, [key]: value }));

  // Species is HR's catalogue — one species list per company, shared with
  // facility and hands-on training rather than a second list to keep in step.
  const species = useQuery({
    queryKey: queryKeys.hr.species(),
    queryFn: () => getSpeciesList(),
    enabled: !locked,
  });
  // A strain says which animal this is, like the species: once recorded it
  // needs "amend identity" to change; a missing one anyone may fill in.
  const strainLocked = locked && Boolean(animal?.strain);
  const strains = useQuery({
    queryKey: queryKeys.testManagement.strains({ species_id: draft.species_id }),
    queryFn: () => getStrains({ species_id: draft.species_id ?? undefined }),
    enabled: Boolean(draft.species_id) && !strainLocked,
  });
  const statuses = useQuery({
    queryKey: queryKeys.testManagement.statuses(false),
    queryFn: () => getColonyStatuses(false),
  });
  const locations = useQuery({
    queryKey: queryKeys.testManagement.locations(false),
    queryFn: () => getLocations(false),
  });
  // Contacts under this module's read right (the Client picker's list).
  const supplierLocked = locked && Boolean(animal?.vendor);
  const suppliers = useQuery({
    queryKey: queryKeys.testManagement.clientOptions(),
    queryFn: getClientOptions,
    enabled: !supplierLocked,
  });
  // The company's today; the browser's where no settings are loaded.
  const company = useOptionalSettings();
  const today = company ? todayIsoInZone(company.settings.timezone) : todayISO();
  const locationName = locations.data?.find((l) => l.id === draft.location_id)?.name;
  useEffect(() => {
    onLocationChange?.(locationName);
  }, [locationName, onLocationChange]);

  const save = useMutation({
    mutationFn: () =>
      animal
        ? updateTestSystem(animal.id, draft)
        : createTestSystem(withoutBlanks(draft) as TestSystemCreate),
    onSuccess: (saved) => {
      setError(null);
      qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
      onSaved(saved);
    },
    onError: (e: unknown) =>
      setError(e instanceof Error ? e.message : "That test system could not be saved."),
  });

  // `form=` ties the buttons to the form wherever they are rendered: a
  // portalled submit button is not a DOM descendant of the form.
  const actions = (
    <div className={actionsIn ? "flex items-center gap-2" : "mt-4 flex items-center gap-2"}>
      <button
        type="submit"
        form={FORM_ID}
        disabled={save.isPending || (!animal && !draft.species_id)}
        className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
      >
        {save.isPending ? "Saving…" : animal ? "Save changes" : "Create test system"}
      </button>
      <button
        type="button"
        onClick={onCancel}
        className="rounded-lg border border-border px-4 py-2 text-sm hover:bg-muted"
      >
        Cancel
      </button>
    </div>
  );

  return (
    <form
      id={FORM_ID}
      onSubmit={(e) => {
        e.preventDefault();
        // The server refuses it too; said here before the request.
        if (draft.date_of_birth && draft.date_of_death && draft.date_of_death < draft.date_of_birth) {
          setError("The date of death is before the date of birth.");
          return;
        }
        // As the server: checked when the arrival date is set or changed.
        const arrival = draft.date_of_arrival;
        if (arrival && arrival !== (animal?.date_of_arrival ?? null)) {
          if (arrival > today) {
            setError("Date of arrival can't be in the future.");
            return;
          }
          if (draft.date_of_birth && arrival < draft.date_of_birth) {
            setError("Date of arrival must be on or after Date of birth.");
            return;
          }
        }
        // As the server: when a chip ID is set or changed (Nii, 2026-10-12).
        const chip = (draft.chip_id ?? "").trim();
        if (chip && chip !== (animal?.chip_id ?? "") && chip.length < MIN_CHIP_ID_LENGTH) {
          setError(`A chip ID is at least ${MIN_CHIP_ID_LENGTH} characters.`);
          return;
        }
        save.mutate();
      }}
      className="mb-6 rounded-xl border border-border bg-card p-4"
    >
      {error ? (
        <div className="mb-4">
          <ErrorState message={error} />
        </div>
      ) : null}

      {/* Odoo's fields in Odoo's order (evidence/live-screenshots/02), laid
          three across on a wide screen so the whole header fits above the
          tabs without scrolling (Nii, 2026-10-06); two across on a tablet,
          one on a phone. The two groups flow into one grid. */}
      <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 lg:grid-cols-3">
        <div className="contents">
          <Select
            label="Species"
            required={!animal}
            value={draft.species_id ?? ""}
            onChange={(v) => {
              set("species_id", v || undefined);
              onSpeciesChange?.(v || undefined);
              // A strain belongs to one species, and the animal may still hold
              // one from before. The server refuses a mismatched pair, so the
              // strain is cleared whenever the species moves.
              set("strain_id", null);
            }}
            locked={locked}
            lockedLabel={animal?.species?.name ?? "—"}
            options={(species.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            create={
              <QuickCreate
                label="species"
                appId="hr_training_config"
                action="create"
                create={(name) => createSpecies({ name })}
                invalidate={[queryKeys.hr.species()]}
                onCreated={(id) => set("species_id", id)}
              />
            }
          />
          {/* The strains configured for the species picked above (QA,
              2026-10-12: Strains could be configured but never used). */}
          <Select
            label="Strain"
            value={draft.strain_id ?? ""}
            onChange={(v) => set("strain_id", v || null)}
            locked={strainLocked}
            lockedLabel={animal?.strain?.name ?? "—"}
            options={(strains.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
          />
          {/* Everything without a lock is the running record. */}
          <Select
            label="Current Status"
            value={draft.status_id ?? ""}
            onChange={(v) => set("status_id", v || null)}
            options={(statuses.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
            create={
              <QuickCreate
                label="status"
                appId="test_management"
                action="configure"
                create={(name) => createColonyStatus({ name })}
                invalidate={[queryKeys.testManagement.statuses(false)]}
                onCreated={(id) => set("status_id", id)}
              />
            }
          />
          <Text
            label="ID number"
            hint={animal ? undefined : "Leave blank to auto-generate the animal number"}
            value={draft.name ?? ""}
            onChange={(v) => set("name", v)}
            locked={locked}
          />
          <Select
            label="Sex"
            value={draft.sex ?? ""}
            onChange={(v) => set("sex", (v || null) as TestSystemUpdate["sex"])}
            locked={locked}
            lockedLabel={animal?.sex ? (animal.sex === "male" ? "Male" : "Female") : "—"}
            options={[
              { value: "male", label: "Male" },
              { value: "female", label: "Female" },
            ]}
          />
          <DateField
            label="Date of birth"
            value={draft.date_of_birth ?? ""}
            onChange={(v) => {
              set("date_of_birth", v || null);
              onBirthDateChange?.(v || undefined);
            }}
            locked={locked}
          />
          <DateField
            label="Date of death"
            value={draft.date_of_death ?? ""}
            min={draft.date_of_birth ?? undefined}
            onChange={(v) => set("date_of_death", v || null)}
          />
          <Text
            label="Chip ID"
            hint={animal ? undefined : "Matched by the weight import"}
            value={draft.chip_id ?? ""}
            onChange={(v) => set("chip_id", v)}
          />
        </div>

        <div className="contents">
          <Select
            label="Born In House"
            value={
              draft.born_in_house === null || draft.born_in_house === undefined
                ? ""
                : draft.born_in_house
                  ? "yes"
                  : "no"
            }
            // Blank stays blank: "nobody wrote it down" is not "bought in".
            onChange={(v) => set("born_in_house", v === "" ? null : v === "yes")}
            options={[
              { value: "yes", label: "Yes" },
              { value: "no", label: "No" },
            ]}
          />
          <ChipSearch
            label="Maternal Chip ID"
            sex="female"
            excludeId={animal?.id}
            value={draft.maternal_chip_id ?? ""}
            onChange={(v) => set("maternal_chip_id", v)}
          />
          <ChipSearch
            label="Paternal Chip ID"
            sex="male"
            excludeId={animal?.id}
            value={draft.paternal_chip_id ?? ""}
            onChange={(v) => set("paternal_chip_id", v)}
          />
          <DateField
            label="Date of arrival"
            value={draft.date_of_arrival ?? ""}
            min={draft.date_of_birth ?? undefined}
            max={today}
            onChange={(v) => set("date_of_arrival", v || null)}
            locked={locked && Boolean(animal?.date_of_arrival)}
          />
          {/* Every contact, so it is searched rather than scrolled. */}
          {supplierLocked ? (
            <Select
              label="Supplier"
              value={draft.vendor_id ?? ""}
              onChange={() => undefined}
              locked
              lockedLabel={animal?.vendor?.name ?? "—"}
              options={[]}
            />
          ) : (
            <div className="flex flex-col gap-1">
              <label htmlFor="animal-supplier">
                <Label>Supplier</Label>
              </label>
              <SearchableSelect
                id="animal-supplier"
                value={draft.vendor_id ?? ""}
                onChange={(v) => set("vendor_id", v || null)}
                options={[
                  { value: "", label: "—" },
                  // The supplier on record stays offered when the list (active
                  // contacts) no longer carries it.
                  ...(animal?.vendor && !(suppliers.data ?? []).some((p) => p.id === animal.vendor?.id)
                    ? [{ value: animal.vendor.id, label: animal.vendor.name }]
                    : []),
                  ...(suppliers.data ?? []).map((p) => ({ value: p.id, label: p.name })),
                ]}
                placeholder="—"
              />
            </div>
          )}
          <Text
            label="PO number"
            value={draft.po_number ?? ""}
            maxLength={64}
            onChange={(v) => set("po_number", v)}
          />
          {/* Archive is a button beside Edit on the animal's page, not a
              field here (Nii, 2026-10-12). */}
        </div>

        <div className="flex flex-col gap-4 sm:col-span-2 lg:col-span-3">
          <Area
            label="Additional Notes"
            value={draft.additional_notes ?? ""}
            onChange={(v) => set("additional_notes", v || null)}
          />
          <Select
            label="Location"
            value={draft.location_id ?? ""}
            onChange={(v) => set("location_id", v || null)}
            options={(locations.data ?? []).map((l) => ({ value: l.id, label: l.name }))}
            create={
              <QuickCreate
                label="location"
                appId="test_management"
                action="create"
                create={(name) => createLocation({ name })}
                invalidate={[queryKeys.testManagement.locations(false)]}
                onCreated={(id) => set("location_id", id)}
              />
            }
          />
          <Area
            label="Temperament"
            value={draft.temperament ?? ""}
            onChange={(v) => set("temperament", v || null)}
          />
        </div>
      </div>

      {actionsIn === undefined ? actions : actionsIn ? createPortal(actions, actionsIn) : null}
    </form>
  );
}

/**
 * Drop the keys the user never filled in.
 *
 * Sending "" for every untouched field would write empty strings where the
 * record means "unknown", and the backend's `exclude_unset` could no longer
 * tell the two apart.
 */
function withoutBlanks<T extends object>(value: T): T {
  return Object.fromEntries(
    Object.entries(value).filter(([, v]) => v !== "" && v !== undefined && v !== null),
  ) as T;
}

// ── Fields ────────────────────────────────────────────────────────────────────

function Label({
  children,
  locked,
  required,
}: {
  children: string;
  locked?: boolean;
  required?: boolean;
}) {
  return (
    <span className="flex items-center gap-1 text-xs text-muted-foreground">
      {children}
      {required ? " *" : ""}
      {locked ? <Lock className="size-3" aria-label="Needs amend identity" /> : null}
    </span>
  );
}

function Text({
  label,
  value,
  onChange,
  locked,
  hint,
  maxLength,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  locked?: boolean;
  hint?: string;
  maxLength?: number;
}) {
  return (
    <label className="flex flex-col gap-1">
      <Label locked={locked}>{label}</Label>
      <input
        type="text"
        value={value}
        maxLength={maxLength}
        disabled={locked}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-border bg-background px-3 py-2 text-sm disabled:opacity-60"
      />
      {hint ? <span className="text-xs text-muted-foreground">{hint}</span> : null}
    </label>
  );
}

/**
 * A parent's chip ID, picked from the colony as you type (Nii, 2026-10-09) so
 * a mistyped digit does not record a parent that does not exist. From the
 * third character, the colony's animals whose chip ID or ID number contains
 * what was typed are listed — the right sex, or no sex recorded (a blank is
 * not the other sex). Typing on is still allowed: a dam bought in is not in
 * the colony.
 */
function ChipSearch({
  label,
  sex,
  excludeId,
  value,
  onChange,
}: {
  label: string;
  sex: "female" | "male";
  /** The animal being edited, which cannot be its own parent. */
  excludeId?: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [needle, setNeedle] = useState(value.trim());
  // One request when typing pauses, not one per key.
  useEffect(() => {
    const timer = setTimeout(() => setNeedle(value.trim()), 250);
    return () => clearTimeout(timer);
  }, [value]);

  const search = useQuery({
    queryKey: queryKeys.testManagement.list({ chipSearch: needle }),
    queryFn: () => getTestSystems({ q: needle, size: 25, include_archived: true }),
    enabled: open && needle.length >= 3,
    staleTime: 30_000,
  });
  const suggestions = (search.data?.items ?? [])
    .filter((a) => a.chip_id && a.id !== excludeId && (a.sex === sex || !a.sex))
    .map((a) => ({
      value: a.chip_id as string,
      label: `${a.chip_id} · ${a.name}${a.sex ? "" : " (sex not recorded)"}`,
    }));

  return (
    <label className="flex flex-col gap-1">
      <Label>{label}</Label>
      <SuggestInput
        value={value}
        onChange={onChange}
        suggestions={suggestions}
        minChars={3}
        onQueryOpen={setOpen}
        className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
      />
    </label>
  );
}

function Area({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <label className="flex flex-col gap-1">
      <Label>{label}</Label>
      <textarea
        rows={2}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
      />
    </label>
  );
}

function DateField({
  label,
  value,
  onChange,
  locked,
  min,
  max,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  locked?: boolean;
  /** Earlier days are greyed out in the picker. */
  min?: string;
  /** Later days are greyed out in the picker. */
  max?: string;
}) {
  return (
    <label className="flex flex-col gap-1">
      <Label locked={locked}>{label}</Label>
      <input
        type="date"
        value={value}
        min={min}
        max={max}
        disabled={locked}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-border bg-background px-3 py-2 text-sm disabled:opacity-60"
      />
    </label>
  );
}

function Select({
  label,
  value,
  onChange,
  options,
  locked,
  lockedLabel,
  required,
  create,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  locked?: boolean;
  /** What to show when locked. The option list is not fetched for somebody who
   *  cannot use it, and a <select> whose value matches no option silently
   *  displays the FIRST one — which would show the wrong species as though it
   *  were the truth. */
  lockedLabel?: string;
  required?: boolean;
  /** The "+ New" button, for pickers whose list can be added to from here. */
  create?: React.ReactNode;
}) {
  // Shown as stored: a strain such as "Common marmoset (C. jacchus)" was
  // title-cased here by a capitalize meant for Sex (QA, 2026-10-12).
  if (locked) {
    return (
      <label className="flex flex-col gap-1">
        <Label locked>{label}</Label>
        <input
          type="text"
          value={lockedLabel ?? value}
          disabled
          className="rounded-lg border border-border bg-background px-3 py-2 text-sm opacity-60"
        />
      </label>
    );
  }
  return (
    <label className="flex flex-col gap-1">
      <Label required={required}>{label}</Label>
      <span className="flex items-center gap-2">
        <select
          value={value}
          required={required}
          onChange={(e) => onChange(e.target.value)}
          className="min-w-0 flex-1 rounded-lg border border-border bg-background px-3 py-2 text-sm"
        >
          <option value="">—</option>
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        {create}
      </span>
    </label>
  );
}
