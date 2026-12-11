"use client";

import { useEffect, useState } from "react";
import { Loader2, Plus, Save, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { ApiError } from "@/lib/api-client";
import { SignOffPanel } from "@/components/hr/document-signoff";
import { ArchivedNotice } from "@/components/hr/TrainingTab";
import { fieldErrorsFrom, formErrorFrom } from "@/lib/api-errors";
import { toast } from "@/lib/toast";
import {
  type CvDocument,
  type CvEducation,
  type CvExperience,
  type CvNamedEntry,
  getEmployeeCv,
  saveEmployeeCv,
} from "@/lib/hr";

const inputClass =
  "h-9 w-full rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring";

export function CvTab({
  employeeId,
  isOwnRecord = false,
  archived = false,
}: {
  employeeId: string;
  isOwnRecord?: boolean;
  /** Inactive employee: read-only (the API refuses the save). */
  archived?: boolean;
}) {
  const perms = useAppPermissions("hr_training");
  // Everyone keeps their own CV up to date; a colleague's needs the training right.
  const canEdit = (perms.canUpdate || isOwnRecord) && !archived;

  const [cv, setCv] = useState<CvDocument | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  // Bumped after a save so the sign-off panel re-checks its dirty state.
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await getEmployeeCv(employeeId);
        if (!cancelled) {
          setCv(data);
          setError(null);
        }
      } catch (e) {
        if (!cancelled) {
          setError(e instanceof ApiError ? e.message : "Failed to load CV");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [employeeId]);

  // Apply an immutable mutation to the in-memory CV and flag it dirty.
  function mutate(fn: (draft: CvDocument) => CvDocument) {
    setCv((prev) => (prev ? fn(prev) : prev));
    setDirty(true);
  }

  async function save() {
    if (!cv) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await saveEmployeeCv(employeeId, cv);
      setCv(saved);
      setDirty(false);
      setReloadKey((k) => k + 1);
      toast("Saved");
    } catch (e) {
      // Row-level messages ("Row 2: Company name must be 255 characters or
      // fewer.") come back per field; list them all (QA CB-18).
      const fields = Object.values(fieldErrorsFrom(e));
      setError(fields.length > 0 ? fields.join(" ") : formErrorFrom(e, "Couldn't save the CV."));
    } finally {
      setSaving(false);
    }
  }

  if (error && cv === null) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-5 text-sm text-destructive">
        {error}
      </div>
    );
  }

  if (cv === null) {
    return (
      <div className="flex items-center justify-center py-12">
        <Loader2 className="size-5 animate-spin text-muted-foreground" />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {archived && <ArchivedNotice />}
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-sm font-semibold text-foreground">Curriculum Vitae</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Experience, education and credentials with sign-off.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {canEdit && (
            <Button size="sm" onClick={save} disabled={saving || !dirty}>
              {saving ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Save className="size-3.5" />
              )}
              Save CV
            </Button>
          )}
        </div>
      </div>

      {error && <p className="text-xs text-destructive">{error}</p>}

      {/* Professional Experience */}
      <CvSection
        title="Professional Experience"
        canEdit={canEdit}
        onAdd={() =>
          mutate((d) => ({
            ...d,
            experience: [
              ...d.experience,
              {
                company_name: "",
                location: "",
                job_position: "",
                date_from: "",
                date_to: "",
                roles: [],
              },
            ],
          }))
        }
        empty={cv.experience.length === 0}
      >
        {cv.experience.map((exp, i) => (
          <ExperienceCard
            key={i}
            exp={exp}
            canEdit={canEdit}
            onChange={(next) =>
              mutate((d) => ({
                ...d,
                experience: d.experience.map((e, idx) => (idx === i ? next : e)),
              }))
            }
            onRemove={() =>
              mutate((d) => ({
                ...d,
                experience: d.experience.filter((_, idx) => idx !== i),
              }))
            }
          />
        ))}
      </CvSection>

      {/* Education */}
      <CvSection
        title="Education"
        canEdit={canEdit}
        onAdd={() =>
          mutate((d) => ({
            ...d,
            education: [
              ...d.education,
              { certificate: "", institution: "", year: "" },
            ],
          }))
        }
        empty={cv.education.length === 0}
      >
        {cv.education.map((ed, i) => (
          <EducationRow
            key={i}
            ed={ed}
            canEdit={canEdit}
            onChange={(next) =>
              mutate((d) => ({
                ...d,
                education: d.education.map((e, idx) => (idx === i ? next : e)),
              }))
            }
            onRemove={() =>
              mutate((d) => ({
                ...d,
                education: d.education.filter((_, idx) => idx !== i),
              }))
            }
          />
        ))}
      </CvSection>

      {/* Professional Organisations */}
      <NamedEntrySection
        title="Professional Organisations"
        maxLength={255}
        placeholder="Organisation name"
        canEdit={canEdit}
        entries={cv.professional_orgs}
        onChange={(entries) => mutate((d) => ({ ...d, professional_orgs: entries }))}
      />

      {/* Publications / Presentations */}
      <NamedEntrySection
        title="Publications / Presentations"
        placeholder="Publication or presentation"
        canEdit={canEdit}
        entries={cv.publications}
        onChange={(entries) => mutate((d) => ({ ...d, publications: entries }))}
      />

      {/* External Courses / Meetings */}
      <NamedEntrySection
        title="External Courses / Meetings Attended"
        placeholder="Course or meeting"
        canEdit={canEdit}
        entries={cv.courses}
        onChange={(entries) => mutate((d) => ({ ...d, courses: entries }))}
      />

      <SignOffPanel
        documentType="cv"
        employeeId={employeeId}
        perms={perms}
        reloadKey={reloadKey}
        isOwnRecord={isOwnRecord}
      />
    </div>
  );
}

function CvSection({
  title,
  canEdit,
  onAdd,
  empty,
  children,
}: {
  title: string;
  canEdit: boolean;
  onAdd: () => void;
  empty: boolean;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-sm font-medium text-foreground">{title}</p>
        {canEdit && (
          <Button size="xs" variant="ghost" onClick={onAdd}>
            <Plus className="size-3" />
            Add
          </Button>
        )}
      </div>
      {empty ? (
        <p className="text-xs text-muted-foreground">No entries.</p>
      ) : (
        <div className="space-y-3">
          {children}
          {canEdit && (
            <Button
              size="xs"
              variant="ghost"
              onClick={onAdd}
              className="w-full justify-center border border-dashed border-border"
            >
              <Plus className="size-3" />
              Add
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function ExperienceCard({
  exp,
  canEdit,
  onChange,
  onRemove,
}: {
  exp: CvExperience;
  canEdit: boolean;
  onChange: (next: CvExperience) => void;
  onRemove: () => void;
}) {
  if (!canEdit) {
    const span = [exp.date_from, exp.date_to].filter(Boolean).join(" – ");
    const sub = [exp.location, span].filter(Boolean).join(" · ");
    return (
      <div className="rounded-lg border border-border p-3">
        <p className="text-sm font-medium text-foreground">
          {[exp.job_position, exp.company_name].filter(Boolean).join(", ") || "—"}
        </p>
        {sub && <p className="text-xs text-muted-foreground">{sub}</p>}
        <ul className="mt-1 space-y-0.5">
          {exp.roles
            .filter((r) => r.name)
            .map((r, i) => (
              <li key={i} className="text-xs text-muted-foreground">
                • {r.name}
              </li>
            ))}
        </ul>
      </div>
    );
  }

  return (
    <div className="space-y-2 rounded-lg border border-border p-3">
      <div className="grid gap-2 sm:grid-cols-2">
        <input
          className={inputClass}
          placeholder="Company"
          maxLength={255}
          value={exp.company_name ?? ""}
          onChange={(e) => onChange({ ...exp, company_name: e.target.value })}
        />
        <input
          className={inputClass}
          placeholder="Position"
          maxLength={255}
          value={exp.job_position ?? ""}
          onChange={(e) => onChange({ ...exp, job_position: e.target.value })}
        />
        <input
          className={inputClass}
          placeholder="Location"
          maxLength={255}
          value={exp.location ?? ""}
          onChange={(e) => onChange({ ...exp, location: e.target.value })}
        />
        <div className="flex gap-2">
          <input
            className={inputClass}
            placeholder="From"
          maxLength={64}
            value={exp.date_from ?? ""}
            onChange={(e) => onChange({ ...exp, date_from: e.target.value })}
          />
          <input
            className={inputClass}
            placeholder="To"
          maxLength={64}
            value={exp.date_to ?? ""}
            onChange={(e) => onChange({ ...exp, date_to: e.target.value })}
          />
        </div>
      </div>

      {/* Roles */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <p className="text-[10px] uppercase text-muted-foreground">Roles</p>
          <Button
            size="xs"
            variant="ghost"
            onClick={() => onChange({ ...exp, roles: [...exp.roles, { name: "" }] })}
          >
            <Plus className="size-3" />
            Add role
          </Button>
        </div>
        {exp.roles.map((role, ri) => (
          <div key={ri} className="flex items-center gap-2">
            <input
              className={inputClass}
              placeholder="Role / responsibility"
              value={role.name ?? ""}
              onChange={(e) =>
                onChange({
                  ...exp,
                  roles: exp.roles.map((r, idx) =>
                    idx === ri ? { name: e.target.value } : r,
                  ),
                })
              }
            />
            <button
              onClick={() =>
                onChange({
                  ...exp,
                  roles: exp.roles.filter((_, idx) => idx !== ri),
                })
              }
              className="text-muted-foreground hover:text-destructive"
            >
              <Trash2 className="size-3.5" />
            </button>
          </div>
        ))}
        {exp.roles.length > 0 && (
          <Button
            size="xs"
            variant="ghost"
            onClick={() => onChange({ ...exp, roles: [...exp.roles, { name: "" }] })}
            className="w-full justify-center border border-dashed border-border"
          >
            <Plus className="size-3" />
            Add role
          </Button>
        )}
      </div>

      <div className="flex justify-end">
        <Button size="xs" variant="destructive" onClick={onRemove}>
          <Trash2 className="size-3" />
          Remove
        </Button>
      </div>
    </div>
  );
}

function EducationRow({
  ed,
  canEdit,
  onChange,
  onRemove,
}: {
  ed: CvEducation;
  canEdit: boolean;
  onChange: (next: CvEducation) => void;
  onRemove: () => void;
}) {
  if (!canEdit) {
    return (
      <div className="rounded-lg border border-border p-3 text-sm text-foreground">
        {[ed.certificate, ed.institution, ed.year].filter(Boolean).join(", ") || "—"}
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2">
      <input
        className={inputClass}
        placeholder="Degree / Certificate"
          maxLength={255}
        value={ed.certificate ?? ""}
        onChange={(e) => onChange({ ...ed, certificate: e.target.value })}
      />
      <input
        className={inputClass}
        placeholder="Institution"
          maxLength={255}
        value={ed.institution ?? ""}
        onChange={(e) => onChange({ ...ed, institution: e.target.value })}
      />
      <input
        className="h-9 w-28 shrink-0 rounded-md border border-input bg-background px-3 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
        placeholder="Year"
          maxLength={64}
        value={ed.year ?? ""}
        onChange={(e) => onChange({ ...ed, year: e.target.value })}
      />
      <button
        onClick={onRemove}
        className="shrink-0 text-muted-foreground hover:text-destructive"
      >
        <Trash2 className="size-3.5" />
      </button>
    </div>
  );
}

function NamedEntrySection({
  title,
  placeholder,
  canEdit,
  entries,
  onChange,
  maxLength,
}: {
  title: string;
  placeholder: string;
  maxLength?: number;
  canEdit: boolean;
  entries: CvNamedEntry[];
  onChange: (entries: CvNamedEntry[]) => void;
}) {
  return (
    <CvSection
      title={title}
      canEdit={canEdit}
      onAdd={() => onChange([...entries, { name: "" }])}
      empty={entries.length === 0}
    >
      {entries.map((entry, i) =>
        canEdit ? (
          <div key={i} className="flex items-center gap-2">
            <Input
              placeholder={placeholder}
              maxLength={maxLength}
              value={entry.name ?? ""}
              onChange={(e) =>
                onChange(
                  entries.map((x, idx) =>
                    idx === i ? { name: e.target.value } : x,
                  ),
                )
              }
            />
            <button
              onClick={() => onChange(entries.filter((_, idx) => idx !== i))}
              className="shrink-0 text-muted-foreground hover:text-destructive"
            >
              <Trash2 className="size-3.5" />
            </button>
          </div>
        ) : (
          <div
            key={i}
            className="rounded-lg border border-border p-3 text-sm text-foreground"
          >
            {entry.name || "—"}
          </div>
        ),
      )}
    </CvSection>
  );
}
