"use client";

/**
 * New / edit animal order — Odoo's `study.animal_order` form.
 *
 * Odoo raised the order from the study, and its onchange copied species,
 * strain, duration and director from the study. Here the study is picked
 * first (decision A1) and the same fields fill from it, plus GLP and the study
 * start, which Odoo also read from the study. Everything filled can be
 * changed.
 *
 * The Animal Orderer's part (request number, room, scheduled arrival) is on
 * the form new and saved alike, as on Odoo's one form, and only someone
 * holding `animal_order` can fill it; everyone else reads it (Nii,
 * 2026-10-22: "match odoo, so they are readonly"). The director's part locks
 * once the item request exists, as the server refuses it then.
 */

import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus, X } from "lucide-react";
import { Modal } from "@/components/shared/Modal";
import { ErpInput, Field, FormSection, GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { ApiError } from "@/lib/api-client";
import { useSettings } from "@/context/settings-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { queryKeys } from "@/lib/query-keys";
import {
  addStrain,
  createAnimalOrder,
  fetchAnimalOrder,
  fetchStudyAnimalDefaults,
  lookupCharacteristics,
  lookupDurations,
  lookupPeople,
  lookupRooms,
  lookupSpecies,
  lookupStrains,
  lookupStudies,
  updateAnimalOrder,
  type AnimalOrder,
  type AnimalOrderUpdatePayload,
  type RefOption,
} from "@/lib/supply-ordering";
import { LookupPicker, type LookupOption } from "./LookupPicker";

const CRUMBS = [
  { label: "Supply Ordering", href: "/supply/requests?view=board" },
  { label: "Animal Ordering", href: "/supply/animal-orders" },
];

const asOptions = (rows: RefOption[]): LookupOption[] => rows.map((r) => ({ id: r.id, label: r.label }));

async function searchStudies(q: string): Promise<LookupOption[]> {
  return (await lookupStudies(q)).map((s) => ({
    id: s.id,
    label: s.study_number ?? s.title,
    detail: s.study_number ? s.title : null,
  }));
}
const searchPeople = async (q: string) => asOptions(await lookupPeople(q));
const searchSpecies = async (q: string) => asOptions(await lookupSpecies(q));
const searchDurations = async (q: string) => asOptions(await lookupDurations(q));
const searchRooms = async (q: string) => asOptions(await lookupRooms(q));

function todayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

type Draft = {
  study: LookupOption | null;
  isGlp: boolean | null;
  director: LookupOption | null;
  species: LookupOption | null;
  strain: LookupOption | null;
  maleCount: string;
  femaleCount: string;
  maleTags: string[];
  femaleTags: string[];
  duration: LookupOption | null;
  dateNeeded: string;
  dateRelease: string;
  dateStudyStart: string;
  requestNumber: string;
  room: LookupOption | null;
  dateScheduledArrival: string;
};

const EMPTY: Draft = {
  study: null,
  isGlp: null,
  director: null,
  species: null,
  strain: null,
  maleCount: "0",
  femaleCount: "0",
  maleTags: [],
  femaleTags: [],
  duration: null,
  dateNeeded: "",
  dateRelease: "",
  dateStudyStart: "",
  requestNumber: "",
  room: null,
  dateScheduledArrival: "",
};

const ref = (id: string | null, label: string | null): LookupOption | null =>
  id ? { id, label: label ?? "" } : null;

function draftFrom(o: AnimalOrder): Draft {
  return {
    study: { id: o.study_id, label: o.study_number ?? o.study_title ?? "", detail: o.study_number ? o.study_title : null },
    isGlp: o.is_glp,
    director: ref(o.study_director_id, o.study_director_name),
    species: ref(o.species_id, o.species_label),
    strain: ref(o.strain_id, o.strain_label),
    maleCount: String(o.male_count),
    femaleCount: String(o.female_count),
    maleTags: o.male_characteristics,
    femaleTags: o.female_characteristics,
    duration: ref(o.duration_id, o.duration_label),
    dateNeeded: o.date_needed,
    dateRelease: o.date_release ?? "",
    dateStudyStart: o.date_study_start ?? "",
    requestNumber: o.request_number ?? "",
    room: ref(o.room_id, o.room_name),
    dateScheduledArrival: o.date_scheduled_arrival ?? "",
  };
}

function count(value: string): number {
  return value.trim() === "" ? 0 : Number(value);
}

/** The server's rules, so the form refuses before the server has to. */
function validate(draft: Draft, original: AnimalOrder | undefined): Partial<Record<keyof Draft, string>> {
  const errors: Partial<Record<keyof Draft, string>> = {};
  if (!draft.study) errors.study = "Pick the study.";
  if (!draft.director) errors.director = "Pick the study director.";
  if (!draft.species) errors.species = "Pick the species.";
  if (!draft.strain) errors.strain = "Pick the strain.";
  const male = count(draft.maleCount);
  const female = count(draft.femaleCount);
  for (const [key, value] of [["maleCount", male], ["femaleCount", female]] as const) {
    if (!Number.isInteger(value) || value < 0) errors[key] = "A whole number, 0 or more.";
  }
  if (!errors.maleCount && !errors.femaleCount && male + female <= 0) {
    errors.maleCount = "Order at least one animal.";
  }
  if (!draft.dateNeeded) errors.dateNeeded = "Say when the animals are needed.";
  else if (draft.dateNeeded !== original?.date_needed && draft.dateNeeded < todayIso()) {
    errors.dateNeeded = "Date needed cannot be in the past.";
  }
  return errors;
}

export function AnimalOrderFormContent({ orderId }: { orderId?: string }) {
  const { data: existing, isLoading, isError } = useQuery({
    queryKey: queryKeys.supplyOrdering.animalOrder(orderId ?? ""),
    queryFn: () => fetchAnimalOrder(orderId as string),
    enabled: Boolean(orderId),
  });
  if (orderId && isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading animal order…</div>;
  }
  if (orderId && (isError || !existing)) {
    return (
      <div className="m-6 rounded-md border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Could not load this animal order.
      </div>
    );
  }
  // Mounted once the order is in hand, so the draft starts from it.
  return <AnimalOrderForm key={existing?.id ?? "new"} orderId={orderId} existing={existing} />;
}

/** A field only the Animal Orderer fills, as everyone else reads it. */
function ReadOnlyValue({ children }: { children?: string | null }) {
  return children ? (
    <p className="flex h-9 items-center text-sm text-foreground">{children}</p>
  ) : (
    <p className="flex h-9 items-center text-sm text-muted-foreground">—</p>
  );
}

function AnimalOrderForm({ orderId, existing }: { orderId?: string; existing?: AnimalOrder }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const editing = Boolean(orderId);
  const [draft, setDraft] = useState<Draft>(() => (existing ? draftFrom(existing) : EMPTY));
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [filledNote, setFilledNote] = useState<string | null>(null);
  const [addingStrain, setAddingStrain] = useState(false);

  const errors = useMemo(() => validate(draft, existing), [draft, existing]);
  const valid = Object.keys(errors).length === 0;
  const directorLocked = existing ? !existing.can_edit : false;
  const perms = useAppPermissions("supply_ordering");
  const { formatDate } = useSettings();
  const ordererEditable = existing ? Boolean(existing.can_edit_orderer) : perms.has("animal_order");

  function patch(partial: Partial<Draft>) {
    setDraft((prev) => ({ ...prev, ...partial }));
  }

  async function pickStudy(option: LookupOption | null) {
    patch({ study: option, isGlp: null });
    setFilledNote(null);
    if (!option) return;
    try {
      const d = await fetchStudyAnimalDefaults(option.id);
      setDraft((prev) => ({
        ...prev,
        study: option,
        isGlp: d.is_glp,
        director: d.study_director ?? prev.director,
        species: d.species ?? prev.species,
        strain: d.strain ?? prev.strain,
        duration: d.duration ?? prev.duration,
        dateStudyStart: d.date_study_start ?? prev.dateStudyStart,
      }));
      const filled = [
        d.species && "species",
        d.strain && "strain",
        d.duration && "duration",
        d.study_director && "director",
        d.date_study_start && "study start",
      ].filter(Boolean);
      setFilledNote(
        filled.length
          ? `Filled from ${option.label}: ${filled.join(", ")}. Change any of them if this order differs.`
          : `${option.label} has no species, strain or director set in Projects; pick them here.`,
      );
    } catch (err) {
      setFilledNote(messageFor(err));
    }
  }

  async function submit() {
    setTouched(true);
    setSaveError(null);
    if (!valid || !draft.study || !draft.director || !draft.species || !draft.strain) return;
    setSaving(true);
    const director = {
      study_director_id: draft.director.id,
      species_id: draft.species.id,
      strain_id: draft.strain.id,
      male_count: count(draft.maleCount),
      female_count: count(draft.femaleCount),
      male_characteristics: draft.maleTags,
      female_characteristics: draft.femaleTags,
      duration_id: draft.duration?.id ?? null,
      date_needed: draft.dateNeeded,
      date_release: draft.dateRelease || null,
      date_study_start: draft.dateStudyStart || null,
    };
    try {
      let saved: AnimalOrder;
      if (editing) {
        const payload: AnimalOrderUpdatePayload = directorLocked ? {} : { ...director };
        if (ordererEditable) {
          payload.request_number = draft.requestNumber || null;
          payload.room_id = draft.room?.id ?? null;
          payload.date_scheduled_arrival = draft.dateScheduledArrival || null;
        }
        saved = await updateAnimalOrder(orderId as string, payload);
      } else {
        saved = await createAnimalOrder({
          study_id: draft.study.id,
          ...director,
          ...(ordererEditable
            ? {
                request_number: draft.requestNumber || null,
                room_id: draft.room?.id ?? null,
                date_scheduled_arrival: draft.dateScheduledArrival || null,
              }
            : {}),
        });
      }
      queryClient.setQueryData(queryKeys.supplyOrdering.animalOrder(saved.id), saved);
      await queryClient.invalidateQueries({ queryKey: queryKeys.supplyOrdering.all() });
      router.push(`/supply/animal-orders/${saved.id}`);
    } catch (err) {
      setSaveError(messageFor(err));
      setSaving(false);
    }
  }

  const show = (key: keyof Draft) => (touched ? errors[key] : undefined);
  const title = editing ? `Edit animal order ${existing?.study_number ?? ""}`.trim() : "New Animal Order";

  return (
    <form
      className="flex h-full min-h-0 flex-col"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <PageHeader
        crumbs={CRUMBS}
        title={title}
        actions={
          <>
            <GhostButton onClick={() => router.back()} disabled={saving}>
              Cancel
            </GhostButton>
            <PrimaryButton type="submit" disabled={saving || (touched && !valid)}>
              {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
              {editing ? "Save changes" : "Submit animal order"}
            </PrimaryButton>
          </>
        }
      />

      {directorLocked && existing && (
        <div className="mx-6 mt-4 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
          {existing.item_request_id
            ? `Item request ${existing.item_request_name} is raised, so the animals and dates are the ones it carries. Only the Animal Orderer's part can change here.`
            : "Only whoever raised this order, its study director or an Animal Orderer may change it."}
        </div>
      )}
      {saveError && (
        <div className="mx-6 mt-4 flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{saveError}</span>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto bg-card">
        <FormSection heading="Study" columns={2}>
          <Field label="Study" required htmlFor="ao-study" className="md:col-span-2">
            <LookupPicker
              inputId="ao-study"
              value={draft.study}
              onChange={(option) => void pickStudy(option)}
              search={searchStudies}
              placeholder="Search studies by number or title…"
              minChars={0}
              autoFocus={!editing}
              disabled={editing}
              error={show("study")}
            />
            {filledNote && (
              <p className="text-xs text-muted-foreground" role="status">
                {filledNote}
              </p>
            )}
            {draft.isGlp !== null && (
              <p className="text-xs text-muted-foreground">
                <StatusPill tone={draft.isGlp ? "info" : "neutral"}>{draft.isGlp ? "GLP" : "NON-GLP"}</StatusPill>{" "}
                set by the study
              </p>
            )}
          </Field>
          <Field label="Study director" required htmlFor="ao-director">
            <LookupPicker
              inputId="ao-director"
              value={draft.director}
              onChange={(director) => patch({ director })}
              search={searchPeople}
              placeholder="Search people…"
              minChars={0}
              disabled={directorLocked}
              error={show("director")}
            />
          </Field>
          <Field label="Duration" htmlFor="ao-duration">
            <LookupPicker
              inputId="ao-duration"
              value={draft.duration}
              onChange={(duration) => patch({ duration })}
              search={searchDurations}
              placeholder="Search durations…"
              minChars={0}
              disabled={directorLocked}
            />
          </Field>
        </FormSection>

        <FormSection heading="Animals" columns={2}>
          <Field label="Species" required htmlFor="ao-species">
            <LookupPicker
              inputId="ao-species"
              value={draft.species}
              onChange={(species) => patch({ species, strain: species?.id === draft.species?.id ? draft.strain : null })}
              search={searchSpecies}
              placeholder="Search species…"
              minChars={0}
              disabled={directorLocked}
              error={show("species")}
            />
          </Field>
          <Field label="Strain" required htmlFor="ao-strain">
            <div className="flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <LookupPicker
                  inputId="ao-strain"
                  value={draft.strain}
                  onChange={(strain) => patch({ strain })}
                  search={async (q) => asOptions(await lookupStrains(draft.species?.id ?? null, q))}
                  placeholder={draft.species ? `Search ${draft.species.label} strains…` : "Pick the species first"}
                  minChars={0}
                  disabled={directorLocked || !draft.species}
                  error={show("strain")}
                />
              </div>
              {/* Projects has no screen for strains; Odoo's form could add one. */}
              <button
                type="button"
                aria-label="Add a strain"
                title={draft.species ? `Add a ${draft.species.label} strain` : "Pick the species first"}
                onClick={() => setAddingStrain(true)}
                disabled={directorLocked || !draft.species}
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-input bg-background text-muted-foreground hover:text-foreground disabled:opacity-50"
              >
                <Plus className="h-4 w-4" />
              </button>
            </div>
          </Field>
          <Field label="Male count" required htmlFor="ao-male-count">
            <ErpInput
              id="ao-male-count"
              type="number"
              min="0"
              step="1"
              value={draft.maleCount}
              disabled={directorLocked}
              onChange={(e) => patch({ maleCount: e.target.value })}
            />
            {show("maleCount") && <p className="text-xs text-destructive">{errors.maleCount}</p>}
          </Field>
          <Field label="Male characteristics" htmlFor="ao-male-tags" help="Weight or age band, “JVC”… Press Enter after each.">
            <TagsInput id="ao-male-tags" value={draft.maleTags} onChange={(maleTags) => patch({ maleTags })} disabled={directorLocked} />
          </Field>
          <Field label="Female count" required htmlFor="ao-female-count">
            <ErpInput
              id="ao-female-count"
              type="number"
              min="0"
              step="1"
              value={draft.femaleCount}
              disabled={directorLocked}
              onChange={(e) => patch({ femaleCount: e.target.value })}
            />
            {show("femaleCount") && <p className="text-xs text-destructive">{errors.femaleCount}</p>}
          </Field>
          <Field label="Female characteristics" htmlFor="ao-female-tags" help="Press Enter after each.">
            <TagsInput id="ao-female-tags" value={draft.femaleTags} onChange={(femaleTags) => patch({ femaleTags })} disabled={directorLocked} />
          </Field>
        </FormSection>

        <FormSection heading="Dates" columns={3}>
          <Field label="Date needed" required htmlFor="ao-date-needed">
            <ErpInput
              id="ao-date-needed"
              type="date"
              min={todayIso()}
              value={draft.dateNeeded}
              disabled={directorLocked}
              onChange={(e) => patch({ dateNeeded: e.target.value })}
            />
            {show("dateNeeded") && <p className="text-xs text-destructive">{errors.dateNeeded}</p>}
          </Field>
          <Field label="Release date" htmlFor="ao-date-release">
            <ErpInput
              id="ao-date-release"
              type="date"
              value={draft.dateRelease}
              disabled={directorLocked}
              onChange={(e) => patch({ dateRelease: e.target.value })}
            />
          </Field>
          <Field label="Study start" htmlFor="ao-date-study-start">
            <ErpInput
              id="ao-date-study-start"
              type="date"
              value={draft.dateStudyStart}
              disabled={directorLocked}
              onChange={(e) => patch({ dateStudyStart: e.target.value })}
            />
          </Field>
        </FormSection>

        {!ordererEditable ? (
          <FormSection heading="Animal Orderer" columns={3}>
            <Field label="Request number">
              <ReadOnlyValue>{draft.requestNumber}</ReadOnlyValue>
            </Field>
            <Field label="Room">
              <ReadOnlyValue>{draft.room?.label}</ReadOnlyValue>
            </Field>
            <Field label="Scheduled arrival">
              <ReadOnlyValue>{draft.dateScheduledArrival ? formatDate(draft.dateScheduledArrival) : ""}</ReadOnlyValue>
            </Field>
          </FormSection>
        ) : (
          <FormSection heading="Animal Orderer" columns={3}>
            <Field label="Request number" htmlFor="ao-request-number">
              <ErpInput
                id="ao-request-number"
                value={draft.requestNumber}
                maxLength={64}
                onChange={(e) => patch({ requestNumber: e.target.value })}
              />
            </Field>
            <Field label="Room" htmlFor="ao-room">
              <LookupPicker
                inputId="ao-room"
                value={draft.room}
                onChange={(room) => patch({ room })}
                search={searchRooms}
                placeholder="Search Facility rooms…"
                minChars={0}
              />
            </Field>
            <Field label="Scheduled arrival" htmlFor="ao-scheduled-arrival">
              <ErpInput
                id="ao-scheduled-arrival"
                type="date"
                value={draft.dateScheduledArrival}
                onChange={(e) => patch({ dateScheduledArrival: e.target.value })}
              />
            </Field>
          </FormSection>
        )}
      </div>

      {draft.species && (
        <AddStrainModal
          open={addingStrain}
          species={draft.species}
          onClose={() => setAddingStrain(false)}
          onAdded={(strain) => {
            patch({ strain });
            setAddingStrain(false);
          }}
        />
      )}
    </form>
  );
}

/** Names a new strain of the picked species, saved to Projects' list. */
function AddStrainModal({
  open,
  species,
  onClose,
  onAdded,
}: {
  open: boolean;
  species: LookupOption;
  onClose: () => void;
  onAdded: (strain: LookupOption) => void;
}) {
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    if (!name.trim()) {
      setError("Name the strain.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const strain = await addStrain(species.id, name);
      setName("");
      onAdded({ id: strain.id, label: strain.label });
    } catch (err) {
      setError(messageFor(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open={open} onClose={onClose} title={`Add a ${species.label} strain`}>
      <div className="space-y-3">
        <Field
          label="Strain name"
          required
          htmlFor="ao-new-strain"
          help="Added to Projects' strain list, so every study and order can pick it."
        >
          <ErpInput
            id="ao-new-strain"
            value={name}
            maxLength={255}
            autoFocus
            onChange={(e) => {
              setName(e.target.value);
              setError(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void save();
              }
            }}
          />
        </Field>
        {error && <p className="text-xs text-destructive">{error}</p>}
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose} disabled={saving}>
            Cancel
          </GhostButton>
          <PrimaryButton onClick={() => void save()} disabled={saving}>
            {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
            Add strain
          </PrimaryButton>
        </div>
      </div>
    </Modal>
  );
}

/** Characteristics as tags: Enter or a comma adds one; earlier orders' tags
 *  are offered as the browser's own suggestions. */
function TagsInput({
  id,
  value,
  onChange,
  disabled,
}: {
  id: string;
  value: string[];
  onChange: (tags: string[]) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState("");
  const { data: suggestions = [] } = useQuery({
    queryKey: [...queryKeys.supplyOrdering.all(), "animal-orders", "characteristics"],
    queryFn: () => lookupCharacteristics(""),
    staleTime: 60_000,
  });

  function add(raw: string) {
    const tag = raw.replace(/\s+/g, " ").trim();
    setText("");
    if (!tag || value.some((t) => t.toLowerCase() === tag.toLowerCase())) return;
    onChange([...value, tag]);
  }

  return (
    <div className="flex min-h-9 flex-wrap items-center gap-1.5 rounded-md border border-input bg-background px-2 py-1.5">
      {value.map((tag) => (
        <span key={tag} className="flex items-center gap-1 rounded bg-muted px-1.5 py-0.5 text-xs">
          {tag}
          {!disabled && (
            <button
              type="button"
              aria-label={`Remove ${tag}`}
              onClick={() => onChange(value.filter((t) => t !== tag))}
              className="text-muted-foreground hover:text-foreground"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </span>
      ))}
      {!disabled && (
        <>
          <input
            id={id}
            list={`${id}-list`}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === ",") {
                e.preventDefault();
                add(text);
              } else if (e.key === "Backspace" && !text && value.length) {
                onChange(value.slice(0, -1));
              }
            }}
            onBlur={() => add(text)}
            placeholder={value.length ? "" : "Add a characteristic…"}
            className="min-w-[8rem] flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
          <datalist id={`${id}-list`}>
            {suggestions.map((s) => (
              <option key={s} value={s} />
            ))}
          </datalist>
        </>
      )}
    </div>
  );
}
