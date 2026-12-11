"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ChevronDown, DoorOpen, FlaskConical, Loader2, X } from "lucide-react";

import {
  createDeviation,
  getCategories,
  getGlpSubsections,
  setDeviationResponsible,
  DEVIATION_FUNCTIONAL_AREA_LABELS,
  DEVIATION_DEPARTMENT_LABELS,
  DEVIATION_SEVERITY_LABELS,
  DEVIATION_RECORD_TYPE_LABELS,
  DEVIATION_CLASSIFICATION_LABELS,
  DEVIATION_SECONDARY_CLASSIFICATION_LABELS,
  type DeviationRecordType,
  type DeviationClassification,
  type DeviationSecondaryClassification,
  type DeviationFunctionalArea,
  type DeviationDepartment,
  type DeviationSeverity,
  DVT_MAX,
  DVT_TEXT_MAX,
} from "@/lib/deviation-tracker";
import { searchStudiesForReservation, getRooms, type StudyLookupItem, type RoomResponse } from "@/lib/facility";
import { listUserDirectory, type DirectoryUser } from "@/lib/user-directory";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { queryKeys } from "@/lib/query-keys";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { todayIsoInZone } from "@/lib/format";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import { cn } from "@/lib/utils";
import { isRichTextEmpty } from "@/lib/rich-text";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { PRODUCT_NAME } from "@/lib/product";

// ── helpers ────────────────────────────────────────────────────────────────

function Field({
  label,
  required,
  error,
  children,
}: {
  label: string;
  required?: boolean;
  error?: string;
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
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

// Study picker — same debounced-combobox shape as qadm's QadmStudyCombobox,
// pointed at Facility's own reservation study-lookup endpoint (already open,
// no new backend needed — see Sprint 7 handoff).
function DvtStudyCombobox({
  value,
  onChange,
}: {
  value: StudyLookupItem | null;
  onChange: (study: StudyLookupItem | null) => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<StudyLookupItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!open) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);
    if (!query.trim()) {
      setResults([]);
      return;
    }
    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      try {
        setResults(await searchStudiesForReservation(query.trim()));
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 300);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, open]);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  const showDropdown = open && (loading || results.length > 0 || query.trim().length > 0);

  return (
    <div ref={containerRef} className="relative">
      <div
        className="flex items-center h-9 rounded-lg border border-border bg-background px-3 gap-2 text-sm cursor-text"
        onClick={() => setOpen(true)}
      >
        {value ? (
          <>
            <span className="flex-1 truncate text-foreground">
              {value.study_number ?? value.title}
            </span>
            <button
              type="button"
              aria-label="Clear"
              title="Clear"
              onClick={(e) => {
                e.stopPropagation();
                onChange(null);
                setQuery("");
                setOpen(false);
              }}
              className="text-muted-foreground hover:text-foreground transition-colors"
            >
              <X className="size-3.5" />
            </button>
          </>
        ) : (
          <>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onFocus={() => setOpen(true)}
              placeholder="Search studies…"
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
            <ChevronDown className="size-3.5 text-muted-foreground shrink-0" />
          </>
        )}
      </div>
      {showDropdown && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">No studies found</div>
          ) : (
            <ul className="max-h-56 overflow-auto py-1">
              {results.map((s) => (
                <li
                  key={s.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onChange(s);
                    setQuery("");
                    setOpen(false);
                  }}
                  className="flex items-center gap-2 px-3 py-2 cursor-pointer text-sm hover:bg-accent/50"
                >
                  <FlaskConical className="size-3.5 text-muted-foreground shrink-0" />
                  <span className="truncate">{s.title}</span>
                  {s.study_number && (
                    <span className="ml-auto text-xs text-muted-foreground shrink-0">
                      {s.study_number}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

// Room picker — same shape, over Facility's own `getRooms({ q })`.
function DvtRoomCombobox({
  value,
  onChange,
}: {
  value: RoomResponse | null;
  onChange: (room: RoomResponse | null) => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<RoomResponse[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!open) return;
    if (debounceRef.current) clearTimeout(debounceRef.current);
    setLoading(true);
    debounceRef.current = setTimeout(async () => {
      try {
        setResults(await getRooms({ q: query.trim() || undefined }));
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 300);
    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, open]);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  const showDropdown = open && (loading || results.length > 0);

  return (
    <div ref={containerRef} className="relative">
      <div
        className="flex items-center h-9 rounded-lg border border-border bg-background px-3 gap-2 text-sm cursor-text"
        onClick={() => setOpen(true)}
      >
        {value ? (
          <>
            <span className="flex-1 truncate text-foreground">{value.name}</span>
            <button
              type="button"
              aria-label="Clear"
              title="Clear"
              onClick={(e) => {
                e.stopPropagation();
                onChange(null);
                setQuery("");
                setOpen(false);
              }}
              className="text-muted-foreground hover:text-foreground transition-colors"
            >
              <X className="size-3.5" />
            </button>
          </>
        ) : (
          <>
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onFocus={() => setOpen(true)}
              placeholder="Search rooms…"
              className="flex-1 bg-transparent outline-none placeholder:text-muted-foreground min-w-0"
            />
            <ChevronDown className="size-3.5 text-muted-foreground shrink-0" />
          </>
        )}
      </div>
      {showDropdown && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          {loading ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">No rooms found</div>
          ) : (
            <ul className="max-h-56 overflow-auto py-1">
              {results.map((r) => (
                <li
                  key={r.id}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    onChange(r);
                    setQuery("");
                    setOpen(false);
                  }}
                  className="flex items-center gap-2 px-3 py-2 cursor-pointer text-sm hover:bg-accent/50"
                >
                  <DoorOpen className="size-3.5 text-muted-foreground shrink-0" />
                  <span className="truncate">{r.name}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

// Multi-user picker — a checkbox list of chips, used for "Individuals
// Responsible" (a many-to-many, unlike the single-user `<select>` dropdowns
// used elsewhere in this module for owner_id/reported_by_id).
export function DvtUserMultiSelect({
  users,
  value,
  onChange,
}: {
  users: DirectoryUser[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function handle(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handle);
    return () => document.removeEventListener("mousedown", handle);
  }, []);

  const userName = (id: string) => {
    const u = users.find((u) => u.id === id);
    return u ? (u.full_name ?? u.email) : id;
  };

  function toggle(id: string) {
    onChange(value.includes(id) ? value.filter((v) => v !== id) : [...value, id]);
  }

  return (
    <div ref={containerRef} className="relative">
      <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-border bg-background px-2 py-1.5 min-h-9">
        {value.length === 0 && (
          <span className="px-1 text-sm text-muted-foreground">No one assigned</span>
        )}
        {value.map((id) => (
          <span
            key={id}
            className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-xs text-foreground"
          >
            {userName(id)}
            <button
              type="button"
              aria-label={`Remove ${userName(id)}`}
              title={`Remove ${userName(id)}`}
              onClick={() => toggle(id)}
              className="text-muted-foreground hover:text-foreground transition-colors"
            >
              <X className="size-3" />
            </button>
          </span>
        ))}
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className="ml-auto flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors shrink-0"
        >
          Add
          <ChevronDown className="size-3.5" />
        </button>
      </div>
      {open && (
        <div className="absolute z-50 mt-1 w-full rounded-md border border-border bg-popover shadow-md">
          <ul className="max-h-56 overflow-auto py-1">
            {users.map((u) => (
              <li key={u.id}>
                <label className="flex items-center gap-2 px-3 py-2 cursor-pointer text-sm hover:bg-accent/50">
                  <input
                    type="checkbox"
                    checked={value.includes(u.id)}
                    onChange={() => toggle(u.id)}
                    className="size-3.5 rounded border-input accent-primary"
                  />
                  <span className="truncate">{u.full_name ?? u.email}</span>
                </label>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

const INPUT =
  "rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9 focus:outline-none focus:ring-1 focus:ring-primary";

/** The SLA the server sets the due date from (services/deviations.py). */
const SLA_DAYS: Record<DeviationSeverity, number> = { critical: 1, major: 3, minor: 7, none: 14 };

function addDaysIso(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

const RECORD_TYPES = Object.entries(DEVIATION_RECORD_TYPE_LABELS) as [DeviationRecordType, string][];
const CLASSIFICATIONS = Object.entries(DEVIATION_CLASSIFICATION_LABELS) as [DeviationClassification, string][];
const SECONDARY_CLASSIFICATIONS = Object.entries(DEVIATION_SECONDARY_CLASSIFICATION_LABELS) as [
  DeviationSecondaryClassification,
  string,
][];
const FUNCTIONAL_AREAS = Object.entries(DEVIATION_FUNCTIONAL_AREA_LABELS) as [DeviationFunctionalArea, string][];
const DEPARTMENTS = Object.entries(DEVIATION_DEPARTMENT_LABELS) as [DeviationDepartment, string][];
const SEVERITIES = Object.entries(DEVIATION_SEVERITY_LABELS) as [DeviationSeverity, string][];

export function DeviationForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state: authState } = useAuth();
  const currentUserId = authState.status === "authenticated" ? authState.user.id : "";
  const { settings, formatDate } = useSettings();
  // "Today" in the company's time zone — the upper bound for both dates
  // (they record something that already happened, CB-02).
  const today = todayIsoInZone(settings.timezone);

  const { data: categories = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.categories.list(false),
    queryFn: () => getCategories(false),
    staleTime: 5 * 60 * 1000,
  });
  const { data: glpSubsections = [] } = useQuery({
    queryKey: queryKeys.deviationTracker.glpSubsections.list(false),
    queryFn: () => getGlpSubsections(false),
    staleTime: 5 * 60 * 1000,
  });
  const { data: users = [] } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listUserDirectory({ activeOnly: true }),
    staleTime: 5 * 60 * 1000,
  });

  const [recordType, setRecordType] = useState<DeviationRecordType>("deviation");
  const [description, setDescription] = useState("");
  const [classification, setClassification] = useState<DeviationClassification | "">("");
  const [study, setStudy] = useState<StudyLookupItem | null>(null);
  const [room, setRoom] = useState<RoomResponse | null>(null);
  const [secondaryClassification, setSecondaryClassification] = useState<
    DeviationSecondaryClassification | ""
  >("");
  const [sopNumber, setSopNumber] = useState("");
  const [sopSection, setSopSection] = useState("");
  const [sopSectionTitle, setSopSectionTitle] = useState("");
  const [protocolSection, setProtocolSection] = useState("");
  const [protocolSectionTitle, setProtocolSectionTitle] = useState("");
  const [methodNumber, setMethodNumber] = useState("");
  const [methodSection, setMethodSection] = useState("");
  const [methodSectionTitle, setMethodSectionTitle] = useState("");
  const [methodSequence, setMethodSequence] = useState("");
  const [externalStudyDirector, setExternalStudyDirector] = useState("");
  const [studyContributorId, setStudyContributorId] = useState("");
  const [glpSubsectionId, setGlpSubsectionId] = useState("");
  const [functionalArea, setFunctionalArea] = useState<DeviationFunctionalArea | "">("");
  const [departmentImpacted, setDepartmentImpacted] = useState<DeviationDepartment | "">("");
  const [categoryId, setCategoryId] = useState("");
  const [protocolDeviationNumber, setProtocolDeviationNumber] = useState("");
  const [facilityDeviationNumber, setFacilityDeviationNumber] = useState("");
  const [reportedById, setReportedById] = useState(currentUserId);
  // Legacy's Study Director (SD), Responsible Party and Assigned To. The SD
  // follows the chosen study, as legacy's did, and stays editable.
  const [studyDirectorId, setStudyDirectorId] = useState("");
  // A study not in Projects yet, by its number: linked once it is.
  const [pendingStudyNumber, setPendingStudyNumber] = useState("");
  const [responsiblePartyId, setResponsiblePartyId] = useState("");
  const [assignedToId, setAssignedToId] = useState(currentUserId);
  const [severity, setSeverity] = useState<DeviationSeverity>("none");
  const [dateOfOccurrence, setDateOfOccurrence] = useState("");
  const [dateInitiated, setDateInitiated] = useState(today);
  const [directive, setDirective] = useState("");
  const [impactNote, setImpactNote] = useState("");
  const [additionalInformation, setAdditionalInformation] = useState("");
  const [affectedAnimal, setAffectedAnimal] = useState("");
  const [studyDay, setStudyDay] = useState("");
  const [responsibleIds, setResponsibleIds] = useState<string[]>([]);
  const [notifyOnOverdue, setNotifyOnOverdue] = useState(true);
  const [notebookTab, setNotebookTab] = useState<"impact" | "additional">("impact");
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  /** Clear one field's error as the user edits it (CB-20). */
  const touch = (field: string) => setFieldErrors((prev) => clearField(prev, field));

  const userOptions = [
    { value: "", label: "Unassigned" },
    ...users.map((u) => ({ value: u.id, label: u.full_name ?? u.email })),
  ];

  function handleSecondaryChange(value: DeviationSecondaryClassification | "") {
    setSecondaryClassification(value);
    setSopNumber("");
    setSopSection("");
    setSopSectionTitle("");
    setProtocolSection("");
    setProtocolSectionTitle("");
    setMethodNumber("");
    setMethodSection("");
    setMethodSectionTitle("");
    setMethodSequence("");
    setExternalStudyDirector("");
    setStudyContributorId("");
    setGlpSubsectionId("");
    if (value === "method") {
      setStudyDay("");
      setStudyDirectorId("");
    } else if (secondaryClassification === "method") {
      setStudyDirectorId(study?.study_director_id ?? "");
    }
  }

  function handleStudyChange(value: StudyLookupItem | null) {
    setStudy(value);
    if (secondaryClassification !== "method") {
      setStudyDirectorId(value?.study_director_id ?? "");
    }
  }

  function handleClassificationChange(value: DeviationClassification | "") {
    setClassification(value);
    setStudy(null);
    setRoom(null);
    setStudyDirectorId("");
    setResponsiblePartyId("");
    setPendingStudyNumber("");
    if (value !== "study") setStudyDay("");
  }

  const showStudyDay = classification === "study" && secondaryClassification !== "method";
  // Legacy hid the SD on facility and method deviations (a method's may be
  // external: External Study Director).
  const showStudyDirector = classification === "study" && secondaryClassification !== "method";
  // Legacy showed the SOP fields on protocol deviations too.
  const carriesSop = secondaryClassification === "sop" || secondaryClassification === "protocol";

  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: () =>
      createDeviation({
        record_type: recordType,
        description,
        date_of_occurrence: dateOfOccurrence,
        study_id: classification === "study" ? (study?.id ?? null) : null,
        study_number:
          classification === "study" && !study ? pendingStudyNumber.trim() || null : null,
        room_id: classification === "facility" ? (room?.id ?? null) : null,
        reported_by_id: reportedById || null,
        study_director_id: showStudyDirector ? studyDirectorId || null : null,
        responsible_party_id: classification === "facility" ? responsiblePartyId || null : null,
        assigned_to_id: assignedToId || null,
        classification: classification || null,
        secondary_classification: secondaryClassification || null,
        sop_number: carriesSop ? sopNumber.trim() || null : null,
        sop_section: carriesSop ? sopSection.trim() || null : null,
        sop_section_title: carriesSop ? sopSectionTitle.trim() || null : null,
        protocol_section: secondaryClassification === "protocol" ? protocolSection.trim() || null : null,
        protocol_section_title:
          secondaryClassification === "protocol" ? protocolSectionTitle.trim() || null : null,
        method_number: secondaryClassification === "method" ? methodNumber.trim() || null : null,
        method_section: secondaryClassification === "method" ? methodSection.trim() || null : null,
        method_section_title:
          secondaryClassification === "method" ? methodSectionTitle.trim() || null : null,
        method_sequence: secondaryClassification === "method" ? methodSequence.trim() || null : null,
        external_study_director:
          secondaryClassification === "method" ? externalStudyDirector.trim() || null : null,
        study_contributor_id: secondaryClassification === "method" ? studyContributorId || null : null,
        glp_subsection_id: secondaryClassification === "glp" ? glpSubsectionId || null : null,
        functional_area: functionalArea || null,
        department_impacted: departmentImpacted || null,
        category_id: categoryId || null,
        protocol_deviation_number: protocolDeviationNumber.trim() || null,
        facility_deviation_number: facilityDeviationNumber.trim() || null,
        severity,
        date_initiated: dateInitiated || null,
        directive: directive.trim() || null,
        impact_note: impactNote.trim() || null,
        additional_information: additionalInformation.trim() || null,
        affected_animal: affectedAnimal.trim() || null,
        study_day: showStudyDay ? studyDay.trim() || null : null,
        notify_on_overdue: notifyOnOverdue,
      }),
    onError: (err) => {
      setFieldErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err));
    },
    onSuccess: async (created) => {
      setFieldErrors({});
      setFormError(null);
      toast("Saved");
      qc.invalidateQueries({ queryKey: queryKeys.deviationTracker.deviations.all() });
      if (responsibleIds.length > 0) {
        try {
          await setDeviationResponsible(created.id, responsibleIds);
        } catch {
          // Non-fatal — the deviation itself was created successfully; the
          // user can still set responsible individuals from the detail page.
        }
      }
      router.push(`/deviation_tracker/deviations/${created.id}`);
    },
  });

  const dirty = !!(
    !isRichTextEmpty(description) ||
    pendingStudyNumber.trim() ||
    dateOfOccurrence ||
    classification ||
    secondaryClassification ||
    functionalArea ||
    departmentImpacted ||
    categoryId ||
    protocolDeviationNumber.trim() ||
    facilityDeviationNumber.trim() ||
    directive.trim() ||
    impactNote.trim() ||
    additionalInformation.trim() ||
    affectedAnimal.trim() ||
    responsibleIds.length > 0 ||
    severity !== "none"
  );
  const { guard, dialog } = useUnsavedChanges(dirty && !saving);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Every problem at once, mirroring the server's own rules (CB-18,
    // DEV-BUG-04/10). ISO "YYYY-MM-DD" strings compare correctly as text.
    const errors: FieldErrors = {};
    if (isRichTextEmpty(description)) errors.description = "Description is required.";
    if (!dateOfOccurrence) errors.date_of_occurrence = "Date of Occurrence is required.";
    else if (dateOfOccurrence > today)
      errors.date_of_occurrence = "Date of Occurrence can't be in the future.";
    if (dateInitiated && dateInitiated > today)
      errors.date_initiated = "Date Initiated can't be in the future.";
    else if (dateOfOccurrence && dateInitiated && dateInitiated < dateOfOccurrence)
      errors.date_initiated = "Date Initiated must be on or after Date of Occurrence.";
    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) return;
    save();
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col h-full">
      <div className="flex items-center justify-between px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
        <div>
          <p className="text-[11px] text-muted-foreground">Deviation Tracker / New</p>
          <h1 className="text-base font-semibold text-foreground leading-tight">
            New Deviation / NCR
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => guard(() => router.back())}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={saving}
            className="flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
          >
            {saving && <Loader2 className="size-3.5 animate-spin" />}
            Save
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {formError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {formError}
          </div>
        )}

        {/* Laid out as legacy Odoo's form (deviation_tracker_views.xml): the
            record's identity and people on the left, its area and severity on
            the right; then the dates; then Deviation Details; then the
            Impact & Dates / Additional Information tabs. */}
        <SectionCard title="Deviation">
          <div className="py-4 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
            <div className="flex flex-col gap-4">
              <Field label="Record Type" required>
                <select
                  value={recordType}
                  onChange={(e) => setRecordType(e.target.value as DeviationRecordType)}
                  className={INPUT}
                >
                  {RECORD_TYPES.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label={`${PRODUCT_NAME} Deviation Number`}>
                <p className="h-9 flex items-center text-sm text-muted-foreground">Assigned when saved</p>
              </Field>
              <Field label="Classification">
                <select
                  value={classification}
                  onChange={(e) => handleClassificationChange(e.target.value as DeviationClassification | "")}
                  className={INPUT}
                >
                  <option value="">Unspecified</option>
                  {CLASSIFICATIONS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Secondary Classification">
                <select
                  value={secondaryClassification}
                  onChange={(e) =>
                    handleSecondaryChange(e.target.value as DeviationSecondaryClassification | "")
                  }
                  className={INPUT}
                >
                  <option value="">Unspecified</option>
                  {SECONDARY_CLASSIFICATIONS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              {classification === "study" && (
                <Field label="Study Number" error={fieldErrors.study_id ?? fieldErrors.study_number}>
                  <DvtStudyCombobox value={study} onChange={handleStudyChange} />
                  {!study && (
                    <div className="mt-1.5 flex flex-col gap-1">
                      <input
                        type="text"
                        value={pendingStudyNumber}
                        maxLength={DVT_MAX.study_number}
                        onChange={(e) => {
                          setPendingStudyNumber(e.target.value);
                          touch("study_number");
                        }}
                        placeholder="Not in Projects yet? Type its study number"
                        aria-label="Study number not in Projects yet"
                        className={cn(INPUT, "placeholder:text-muted-foreground")}
                      />
                      <p className="text-[11px] text-muted-foreground">
                        The deviation links to the study once Projects has it.
                      </p>
                    </div>
                  )}
                </Field>
              )}
              {classification !== "facility" && (
                <Field label="Study Deviation Number" error={fieldErrors.protocol_deviation_number}>
                  <input
                    type="text"
                    value={protocolDeviationNumber}
                    maxLength={DVT_MAX.protocol_deviation_number}
                    onChange={(e) => setProtocolDeviationNumber(e.target.value)}
                    className={INPUT}
                  />
                </Field>
              )}
              {classification === "facility" && (
                <Field label="Facility Deviation Number" error={fieldErrors.facility_deviation_number}>
                  <input
                    type="text"
                    value={facilityDeviationNumber}
                    maxLength={DVT_MAX.facility_deviation_number}
                    onChange={(e) => setFacilityDeviationNumber(e.target.value)}
                    className={INPUT}
                  />
                </Field>
              )}
              {classification === "facility" && (
                <Field label="Room">
                  <DvtRoomCombobox value={room} onChange={setRoom} />
                </Field>
              )}
              {showStudyDay && (
                <Field label="Study Day(s)" error={fieldErrors.study_day}>
                  <input
                    type="text"
                    value={studyDay}
                    maxLength={DVT_MAX.study_day}
                    onChange={(e) => setStudyDay(e.target.value)}
                    className={INPUT}
                  />
                </Field>
              )}
              {classification === "facility" && (
                <Field label="Responsible Party" error={fieldErrors.responsible_party_id}>
                  <SearchableSelect
                    value={responsiblePartyId}
                    onChange={(v) => {
                      setResponsiblePartyId(v);
                      touch("responsible_party_id");
                    }}
                    options={userOptions}
                    placeholder="Unassigned"
                  />
                </Field>
              )}
              {classification === "study" && (
                <Field label="Sponsor">
                  <p
                    className="h-9 flex items-center text-sm text-foreground truncate"
                    title={study?.sponsor_name ?? undefined}
                  >
                    {study?.sponsor_name ?? "—"}
                  </p>
                </Field>
              )}
              {showStudyDirector && (
                <Field label="Study Director (SD)" error={fieldErrors.study_director_id}>
                  <SearchableSelect
                    value={studyDirectorId}
                    onChange={(v) => {
                      setStudyDirectorId(v);
                      touch("study_director_id");
                    }}
                    options={userOptions}
                    placeholder="The study's Study Director"
                  />
                </Field>
              )}
              {secondaryClassification === "method" && (
                <Field label="External Study Director" error={fieldErrors.external_study_director}>
                  <input
                    type="text"
                    value={externalStudyDirector}
                    maxLength={DVT_MAX.external_study_director}
                    onChange={(e) => setExternalStudyDirector(e.target.value)}
                    placeholder="Name of an individual with no system account"
                    className={cn(INPUT, "placeholder:text-muted-foreground")}
                  />
                </Field>
              )}
              {secondaryClassification === "method" && (
                <Field label="Study Contributor (CS/PI)" error={fieldErrors.study_contributor_id}>
                  <SearchableSelect
                    value={studyContributorId}
                    onChange={setStudyContributorId}
                    options={userOptions}
                    placeholder="Unassigned"
                  />
                </Field>
              )}
              <Field label="Author" error={fieldErrors.reported_by_id}>
                <SearchableSelect
                  value={reportedById}
                  onChange={(v) => {
                    setReportedById(v);
                    touch("reported_by_id");
                  }}
                  options={userOptions}
                  placeholder="Unassigned"
                />
              </Field>
              <Field label="Individual(s) Responsible for Deviation">
                <DvtUserMultiSelect users={users} value={responsibleIds} onChange={setResponsibleIds} />
              </Field>
              <Field label="Assigned To" error={fieldErrors.assigned_to_id}>
                <SearchableSelect
                  value={assignedToId}
                  onChange={(v) => {
                    setAssignedToId(v);
                    touch("assigned_to_id");
                  }}
                  options={userOptions}
                  placeholder="Unassigned"
                />
              </Field>
            </div>

            <div className="flex flex-col gap-4">
              <Field label="Functional Area" error={fieldErrors.functional_area}>
                <select
                  value={functionalArea}
                  onChange={(e) => setFunctionalArea(e.target.value as DeviationFunctionalArea | "")}
                  className={INPUT}
                >
                  <option value="">Unspecified</option>
                  {FUNCTIONAL_AREAS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Department Impacted" error={fieldErrors.department_impacted}>
                <select
                  value={departmentImpacted}
                  onChange={(e) => setDepartmentImpacted(e.target.value as DeviationDepartment | "")}
                  className={INPUT}
                >
                  <option value="">Unspecified</option>
                  {DEPARTMENTS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Category" error={fieldErrors.category_id}>
                <SearchableSelect
                  value={categoryId}
                  onChange={(v) => {
                    setCategoryId(v);
                    touch("category_id");
                  }}
                  options={[
                    { value: "", label: "—" },
                    ...categories.map((c) => ({ value: c.id, label: c.name })),
                  ]}
                  placeholder="Unspecified"
                />
              </Field>
              <Field label="Severity" error={fieldErrors.severity}>
                <select
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as DeviationSeverity)}
                  className={INPUT}
                >
                  {SEVERITIES.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
          </div>
        </SectionCard>

        <SectionCard title="Dates">
          <div className="py-4 grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
            <div className="flex flex-col gap-4">
              <Field label="Date of Occurrence" required error={fieldErrors.date_of_occurrence}>
                <input
                  type="date"
                  value={dateOfOccurrence}
                  max={dateInitiated && dateInitiated < today ? dateInitiated : today}
                  onChange={(e) => {
                    setDateOfOccurrence(e.target.value);
                    touch("date_of_occurrence");
                    touch("date_initiated");
                  }}
                  className={INPUT}
                />
              </Field>
              <Field label="Date Initiated" error={fieldErrors.date_initiated}>
                <input
                  type="date"
                  value={dateInitiated}
                  min={dateOfOccurrence || undefined}
                  max={today}
                  onChange={(e) => {
                    setDateInitiated(e.target.value);
                    touch("date_initiated");
                  }}
                  className={INPUT}
                />
              </Field>
              <Field label="Due Date">
                <p className="h-9 flex items-center text-sm text-foreground" title="Set from the severity when saved">
                  {formatDate(addDaysIso(today, SLA_DAYS[severity]))}
                </p>
              </Field>
            </div>
            <div className="flex flex-col gap-4">
              <Field label="Notify on Overdue">
                <label className="h-9 flex items-center gap-2 text-sm text-foreground">
                  <input
                    type="checkbox"
                    checked={notifyOnOverdue}
                    onChange={(e) => setNotifyOnOverdue(e.target.checked)}
                    className="size-3.5 rounded border-input accent-primary"
                  />
                  {notifyOnOverdue ? "Enabled" : "Disabled"}
                </label>
              </Field>
            </div>
          </div>
        </SectionCard>

        <SectionCard title="Deviation Details">
          <div className="py-4 flex flex-col gap-4">
            {(secondaryClassification === "glp" ||
              secondaryClassification === "sop" ||
              secondaryClassification === "protocol" ||
              secondaryClassification === "method") && (
              <div className="flex flex-col gap-4 md:w-1/2 md:pr-4">
                {secondaryClassification === "glp" && (
                  <Field label="GLP Subsection" error={fieldErrors.glp_subsection_id}>
                    <SearchableSelect
                      value={glpSubsectionId}
                      onChange={setGlpSubsectionId}
                      options={[
                        { value: "", label: "—" },
                        ...glpSubsections.map((g) => ({ value: g.id, label: `${g.code} ${g.name}` })),
                      ]}
                      placeholder="Unspecified"
                    />
                  </Field>
                )}
                {(secondaryClassification === "sop" || secondaryClassification === "protocol") && (
                  <>
                    <Field label="SOP Number" error={fieldErrors.sop_number}>
                      <input
                        type="text"
                        value={sopNumber}
                        maxLength={DVT_MAX.sop_number}
                        onChange={(e) => setSopNumber(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                    <Field label="SOP Section Number" error={fieldErrors.sop_section}>
                      <input
                        type="text"
                        value={sopSection}
                        maxLength={DVT_MAX.sop_section}
                        onChange={(e) => setSopSection(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                    <Field label="SOP Section Title" error={fieldErrors.sop_section_title}>
                      <input
                        type="text"
                        value={sopSectionTitle}
                        maxLength={DVT_MAX.sop_section_title}
                        onChange={(e) => setSopSectionTitle(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                  </>
                )}
                {secondaryClassification === "method" && (
                  <>
                    <Field label="Method Number" error={fieldErrors.method_number}>
                      <input
                        type="text"
                        value={methodNumber}
                        maxLength={DVT_MAX.method_number}
                        onChange={(e) => setMethodNumber(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                    <Field label="Method Section Number" error={fieldErrors.method_section}>
                      <input
                        type="text"
                        value={methodSection}
                        maxLength={DVT_MAX.method_section}
                        onChange={(e) => setMethodSection(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                    <Field label="Method Section Title" error={fieldErrors.method_section_title}>
                      <input
                        type="text"
                        value={methodSectionTitle}
                        maxLength={DVT_MAX.method_section_title}
                        onChange={(e) => setMethodSectionTitle(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                    <Field label="Sequence" error={fieldErrors.method_sequence}>
                      <input
                        type="text"
                        value={methodSequence}
                        maxLength={DVT_MAX.method_sequence}
                        onChange={(e) => setMethodSequence(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                  </>
                )}
                {secondaryClassification === "protocol" && (
                  <>
                    <Field label="Protocol Section Number" error={fieldErrors.protocol_section}>
                      <input
                        type="text"
                        value={protocolSection}
                        maxLength={DVT_MAX.protocol_section}
                        onChange={(e) => setProtocolSection(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                    <Field label="Protocol Section Title" error={fieldErrors.protocol_section_title}>
                      <input
                        type="text"
                        value={protocolSectionTitle}
                        maxLength={DVT_MAX.protocol_section_title}
                        onChange={(e) => setProtocolSectionTitle(e.target.value)}
                        className={INPUT}
                      />
                    </Field>
                  </>
                )}
              </div>
            )}

            <Field label="Directive Deviated From" error={fieldErrors.directive}>
              <RichTextEditor value={directive} onChange={setDirective} />
            </Field>
            <Field label="Description of Deviation Event" required error={fieldErrors.description}>
              <RichTextEditor
                value={description}
                onChange={(v) => {
                  setDescription(v);
                  touch("description");
                }}
              />
            </Field>
            <Field label="Affected Sample(s)/Affected Animal(s)" error={fieldErrors.affected_animal}>
              <input
                type="text"
                value={affectedAnimal}
                maxLength={DVT_MAX.affected_animal}
                onChange={(e) => {
                  setAffectedAnimal(e.target.value);
                  touch("affected_animal");
                }}
                className={INPUT}
              />
            </Field>
          </div>
        </SectionCard>

        <div className="rounded-xl border border-border bg-card">
          <div role="tablist" className="flex gap-1 px-3 pt-2 border-b border-border bg-muted/20 rounded-t-xl">
            {(
              [
                ["impact", "Impact & Dates"],
                ["additional", "Additional Information"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={notebookTab === key}
                onClick={() => setNotebookTab(key)}
                className={cn(
                  "px-3 py-2 text-xs font-medium border-b-2 -mb-px transition-colors",
                  notebookTab === key
                    ? "border-primary text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="px-4 py-4">
            {notebookTab === "impact" ? (
              <Field label="Impact Assessment" error={fieldErrors.impact_note}>
                <RichTextEditor value={impactNote} onChange={setImpactNote} />
              </Field>
            ) : (
              <Field label="Additional Information" error={fieldErrors.additional_information}>
                <textarea
                  value={additionalInformation}
                  maxLength={DVT_TEXT_MAX}
                  onChange={(e) => setAdditionalInformation(e.target.value)}
                  rows={5}
                  placeholder="Enter any additional information about this deviation…"
                  className={cn(INPUT, "h-auto w-full placeholder:text-muted-foreground")}
                />
              </Field>
            )}
          </div>
        </div>
      </div>
      {dialog}
    </form>
  );
}
