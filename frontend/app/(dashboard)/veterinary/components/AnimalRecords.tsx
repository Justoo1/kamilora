"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { fetchAnimalRecordTypes, fetchAnimalSummary, vetRecordApi } from "@/lib/veterinary";
import { PhysicalExamsTab } from "@/app/(dashboard)/tests/components/PhysicalExamsTab";
import { RecordsTab } from "@/app/(dashboard)/tests/components/RecordsTab";
import { offeredKinds } from "@/app/(dashboard)/tests/components/record-kinds";
import {
  RecordSourceProvider,
  type RecordSource,
} from "@/app/(dashboard)/tests/components/record-source";

/*
  An animal's health records, entered from Veterinary Care (user feedback,
  2026-11-18): the outcome of a care request is recorded where the request
  is, not retyped under a tab of the test system.

  The records are Test System Management's and so are the forms: the same
  tabs, pointed at this module's routes and gated by its rights
  (record-source.tsx). `path` is the name both APIs use for the kind.
*/

/** The record a care type usually ends in, so the case opens on it. */
const KIND_FOR_CARE_TYPE: Record<string, string> = {
  vaccination: "vaccinations",
  checkup: "physical-exams",
  dental: "dental-records",
  laboratory: "blood-work",
  surgery: "procedures",
};

export function recordPathForCareType(code: string | undefined): string | undefined {
  return code ? KIND_FOR_CARE_TYPE[code] : undefined;
}

export function AnimalRecords({
  animalId,
  caseId,
  initialPath,
}: {
  animalId: string;
  /** Records added here are linked to this case. */
  caseId?: string;
  /** The kind to open on, by its API name. */
  initialPath?: string;
}) {
  const qc = useQueryClient();
  // Without the types this deployment has switched off.
  const offered = useQuery({
    queryKey: queryKeys.veterinary.animals.recordTypes(animalId),
    queryFn: () => fetchAnimalRecordTypes(animalId),
    staleTime: 5 * 60_000,
  });
  const kinds = offeredKinds(offered.data);
  const [path, setPath] = useState(initialPath ?? kinds[0].path);
  const kind = kinds.find((k) => k.path === path) ?? kinds[0];
  const kindPath = kind.path;

  // No record may be dated before birth, and a cage movement starts where
  // the animal is housed.
  const animal = useQuery({
    queryKey: queryKeys.veterinary.animals.summary(animalId),
    queryFn: () => fetchAnimalSummary(animalId),
  });

  // Not memoised by hand: the React Compiler does it, and refuses a
  // dependency that is worked out from a query's answer.
  const source: RecordSource = {
      appId: "veterinary",
      // Bench work adds and corrects; deleting is the manager's, and
      // countersigning an exam a veterinarian's.
      actions: { create: "record", update: "record", delete: "delete", review: "treat" },
      api: vetRecordApi(kindPath, caseId),
      queryKey: queryKeys.veterinary.animals.records(animalId, kindPath),
      onChanged: () => {
        // A cage movement moves the animal; a case's timeline notes the record.
        qc.invalidateQueries({ queryKey: queryKeys.veterinary.animals.summary(animalId) });
        if (caseId) qc.invalidateQueries({ queryKey: ["chatter"] });
      },
  };

  return (
    <div>
      <div role="tablist" aria-label="Record types" className="mb-4 flex flex-wrap gap-1.5">
        {kinds.map((k) => (
          <button
            key={k.path}
            type="button"
            role="tab"
            aria-selected={k.path === kind.path}
            onClick={() => setPath(k.path)}
            className={cn(
              "rounded-full border px-3 py-1 text-xs font-medium",
              k.path === kind.path
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border text-muted-foreground hover:bg-muted/40",
            )}
          >
            {k.label}
          </button>
        ))}
      </div>

      <RecordSourceProvider value={source}>
        {kind.id === "physicals" ? (
          <PhysicalExamsTab
            key={`${animalId}-physicals`}
            testSystemId={animalId}
            birthDate={animal.data?.date_of_birth}
          />
        ) : (
          <RecordsTab
            key={`${animalId}-${kind.path}`}
            testSystemId={animalId}
            kind={kind.id}
            birthDate={animal.data?.date_of_birth}
            currentLocation={animal.data?.location ?? null}
          />
        )}
      </RecordSourceProvider>
    </div>
  );
}
