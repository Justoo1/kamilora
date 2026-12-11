"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import { getRecordTypes } from "@/lib/test-management";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { PhysicalExamsTab } from "./PhysicalExamsTab";
import { RecordsTab } from "./RecordsTab";
import { offeredKinds } from "./record-kinds";
import { READ_ONLY_HERE, RecordSourceProvider } from "./record-source";

/**
 * The animal's veterinary record, read-only (user feedback, 2026-11-18).
 *
 * Body temperature, blood collection, worming, vaccinations, TB testing,
 * faecal results, procedures, supplementation, veterinary treatment, notable
 * events, birth records, cage movements, physical exams and dental records
 * were fourteen tabs here, each with its own Add New Line. Staff filed a
 * care request in Veterinary Care and then came back to retype its outcome
 * under one of them. They are entered there now, and read here: the same
 * tables, with nothing to add, edit or delete, and a button through to the
 * animal in Veterinary Care for the full record and for adding a line.
 *
 * Read through this module's own routes, so somebody who reads the colony
 * and holds nothing in Veterinary Care still sees all of it.
 */
export function VeterinaryCareTab({
  testSystemId,
  birthDate,
  currentLocation,
  physicalSummary,
}: {
  testSystemId: string;
  birthDate?: string | null;
  currentLocation?: string | null;
  /** The last-physical and next-due line, shown with Physical. */
  physicalSummary?: React.ReactNode;
}) {
  // Without the types this deployment has switched off (record_types.py).
  const offered = useQuery({
    queryKey: queryKeys.testManagement.recordTypes(testSystemId),
    queryFn: () => getRecordTypes(testSystemId),
    staleTime: 5 * 60_000,
  });
  const kinds = offeredKinds(offered.data);
  const [path, setPath] = useState(kinds[0].path);
  const kind = kinds.find((k) => k.path === path) ?? kinds[0];

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div role="tablist" aria-label="Record types" className="flex flex-1 flex-wrap gap-1.5">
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
        {/* Where a line is added, and where the full record is. */}
        <PermissionGate appId="veterinary" action="read">
          <Link
            href={`/veterinary/animals/${testSystemId}?records=${kind.path}`}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm font-medium hover:bg-muted"
          >
            <ExternalLink className="size-4" />
            View details
          </Link>
        </PermissionGate>
      </div>

      <RecordSourceProvider value={READ_ONLY_HERE}>
        {kind.id === "physicals" ? (
          <PhysicalExamsTab
            key="physicals"
            testSystemId={testSystemId}
            summary={physicalSummary}
            birthDate={birthDate}
          />
        ) : (
          <RecordsTab
            key={kind.path}
            testSystemId={testSystemId}
            kind={kind.id}
            birthDate={birthDate}
            currentLocation={currentLocation}
          />
        )}
      </RecordSourceProvider>
    </div>
  );
}
