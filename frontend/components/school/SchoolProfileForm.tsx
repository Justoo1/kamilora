"use client";

/**
 * The school's own details beside the company record: type, code, motto,
 * region, district, founding year, and the days it teaches (the columns of
 * every timetable). The name, address and logo are the company's and are
 * edited in Settings. Saved as a full replace (PUT).
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import {
  CheckField,
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import {
  clearField,
  fieldErrorsFrom,
  formErrorFrom,
  type FieldErrors,
} from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import {
  MAX_LEN,
  WEEKDAY_LABELS,
  fetchSchoolProfile,
  saveSchoolProfile,
  type SchoolProfile,
} from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

const MIN_YEAR = 1000;
const MAX_YEAR = 2999;

type TextKey = "school_type" | "school_code" | "motto" | "region" | "district";

interface Draft {
  school_type: string;
  school_code: string;
  motto: string;
  region: string;
  district: string;
  established_year: string;
  /** Sorted weekday numbers, 0 = Monday. */
  school_days: number[];
}

type StringKey = Exclude<keyof Draft, "school_days">;

const draftFrom = (p: SchoolProfile): Draft => ({
  school_type: p.school_type ?? "",
  school_code: p.school_code ?? "",
  motto: p.motto ?? "",
  region: p.region ?? "",
  district: p.district ?? "",
  established_year: p.established_year == null ? "" : String(p.established_year),
  school_days: [...(p.school_days ?? [0, 1, 2, 3, 4])].sort((x, y) => x - y),
});

const STRING_KEYS: StringKey[] = [
  "school_type",
  "school_code",
  "motto",
  "region",
  "district",
  "established_year",
];

const sameDraft = (a: Draft, b: Draft) =>
  STRING_KEYS.every((k) => a[k].trim() === b[k].trim()) &&
  a.school_days.join(",") === b.school_days.join(",");

function FieldError({ message }: { message?: string }) {
  return message ? <p className="mt-1 text-xs text-destructive">{message}</p> : null;
}

function ProfileLoader() {
  const { data, error } = useQuery({
    queryKey: queryKeys.school.profile(),
    queryFn: fetchSchoolProfile,
    staleTime: 0,
  });
  if (error && !data) {
    return (
      <div className="p-6 text-sm text-destructive">
        {formErrorFrom(error, "Couldn't load the school profile.")}
      </div>
    );
  }
  if (!data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <ProfileFields initial={data} />;
}

function ProfileFields({ initial }: { initial: SchoolProfile }) {
  const queryClient = useQueryClient();
  const readOnly = !useAppPermissions("school").has("configure");

  const [saved, setSaved] = useState<Draft>(() => draftFrom(initial));
  const [draft, setDraft] = useState<Draft>(() => draftFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const dirty = !sameDraft(draft, saved);

  const mutation = useMutation({
    mutationFn: () => {
      const text = (k: TextKey) => draft[k].trim() || null;
      return saveSchoolProfile({
        school_type: text("school_type"),
        school_code: text("school_code"),
        motto: text("motto"),
        region: text("region"),
        district: text("district"),
        established_year: draft.established_year.trim() ? Number(draft.established_year) : null,
        school_days: draft.school_days,
      });
    },
    onSuccess: (profile) => {
      setErrors({});
      setFormError(null);
      queryClient.setQueryData(queryKeys.school.profile(), profile);
      const next = draftFrom(profile);
      setSaved(next);
      setDraft(next);
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the school profile."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const set = (key: StringKey, value: string) => {
    setDraft((d) => ({ ...d, [key]: value }));
    setErrors((prev) => clearField(prev, key));
  };

  const toggleDay = (day: number, on: boolean) => {
    setDraft((d) => ({
      ...d,
      school_days: on
        ? [...new Set([...d.school_days, day])].sort((x, y) => x - y)
        : d.school_days.filter((x) => x !== day),
    }));
    setErrors((prev) => clearField(prev, "school_days"));
  };

  const validate = (): boolean => {
    const next: FieldErrors = {};
    if (draft.school_days.length === 0) next.school_days = "Pick at least one school day.";
    const y = draft.established_year.trim();
    if (y) {
      const n = Number(y);
      if (!Number.isInteger(n)) next.established_year = "Year established must be a whole number.";
      else if (n < MIN_YEAR || n > MAX_YEAR) {
        next.established_year = `Year established must be between ${MIN_YEAR} and ${MAX_YEAR}.`;
      }
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly || !validate()) return;
    mutation.mutate();
  };

  const discard = () =>
    guard(() => {
      setDraft(saved);
      setErrors({});
      setFormError(null);
    });

  const text = (key: TextKey, label: string, max: number, help?: string, placeholder?: string) => (
    <Field label={label} help={help}>
      <ErpInput
        value={draft[key]}
        maxLength={max}
        disabled={readOnly}
        placeholder={placeholder}
        onChange={(e) => set(key, e.target.value)}
      />
      <FieldError message={errors[key]} />
    </Field>
  );

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[{ label: "School", href: "/school" }]}
        title="School Profile"
        actions={
          readOnly ? undefined : (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton
                onClick={discard}
                disabled={!dirty}
                title={!dirty ? "Nothing to discard" : undefined}
              >
                Discard
              </GhostButton>
              <PrimaryButton
                type="submit"
                disabled={mutation.isPending || !dirty}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
                {mutation.isPending ? "Saving…" : "Save"}
              </PrimaryButton>
            </div>
          )
        }
      />

      <div className="flex-1 overflow-y-auto">
        {formError && (
          <div className="mx-6 mt-6 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            {formError}
          </div>
        )}
        <p className="mx-6 mt-6 rounded-lg border border-border bg-muted/30 px-4 py-3 text-[13px] text-muted-foreground lg:ml-[12%] xl:ml-[16%]">
          The school&apos;s name, address and logo are the company&apos;s, set in{" "}
          <Link href="/settings/company" className="text-primary hover:underline">
            Settings
          </Link>
          . They print on report cards and invoices.
        </p>

        <FormSection heading="School" columns={2}>
          {text("school_type", "School type", MAX_LEN.schoolType, undefined, "Primary and JHS")}
          {text("school_code", "School code", MAX_LEN.schoolCode, "The code an education authority gave the school.")}
          {text("motto", "Motto", MAX_LEN.motto)}
          <Field label="Year established">
            <ErpInput
              type="number"
              min={MIN_YEAR}
              max={MAX_YEAR}
              step={1}
              value={draft.established_year}
              disabled={readOnly}
              onChange={(e) => set("established_year", e.target.value)}
            />
            <FieldError message={errors.established_year} />
          </Field>
        </FormSection>

        <FormSection heading="Location" columns={2}>
          {text("region", "Region", MAX_LEN.region)}
          {text("district", "District", MAX_LEN.region)}
        </FormSection>

        <FormSection heading="School days" columns={1}>
          <div role="group" aria-label="School days" className="flex flex-col gap-2">
            <p className="text-[13px] text-muted-foreground">
              The days the school teaches. They are the columns of every timetable; at least one
              is needed.
            </p>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              {WEEKDAY_LABELS.map((label, day) => (
                <CheckField
                  key={label}
                  label={label}
                  checked={draft.school_days.includes(day)}
                  disabled={readOnly}
                  onChange={(on) => toggleDay(day, on)}
                />
              ))}
            </div>
            <FieldError message={errors.school_days} />
          </div>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function SchoolProfileForm() {
  return (
    <PermissionGate appId="school" action="read" fallback={<AccessDenied />}>
      <ProfileLoader />
    </PermissionGate>
  );
}
