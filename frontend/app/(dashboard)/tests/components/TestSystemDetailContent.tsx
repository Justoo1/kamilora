"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArchiveRestore, ArrowLeft, Loader2, Pencil, Stethoscope } from "lucide-react";

import { cn } from "@/lib/utils";
import { queryKeys } from "@/lib/query-keys";
import {
  ageLabel,
  getTestSystem,
  PAIN_CATEGORY_LABELS,
  formatWeight,
  updateTestSystem,
} from "@/lib/test-management";
import { Attachments } from "@/components/shared/Attachments/Attachments";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { AvailabilityBadge, Blank, DateText, ErrorState, TableSkeleton } from "./shared";
import { RecordsTab } from "./RecordsTab";
import { AnimalHeaderForm } from "./AnimalHeaderForm";
import { VeterinaryCareTab } from "./VeterinaryCareTab";
import { AnimalTabStrip, type AnimalTabId } from "./animal-tabs";

export function TestSystemDetailContent({ id }: { id: string }) {
  const [tab, setTab] = useState<AnimalTabId>("studies");
  const [editing, setEditing] = useState(false);
  // Save changes and Cancel render here, top right, as Create does on the
  // create page (Nii, 2026-10-09).
  const [actionsSlot, setActionsSlot] = useState<HTMLDivElement | null>(null);
  const perms = useAppPermissions("test_management");
  const canAmendIdentity = perms.has("amend_identity");
  // Archive and Unarchive sit beside Edit, not in the Edit form, where
  // they were hard to find (Nii, 2026-10-12). They save through the same
  // PATCH, so they need `update` too: the Archivist goes with User.
  const canArchive = perms.has("archive") && perms.has("update");
  const [confirmingArchive, setConfirmingArchive] = useState(false);
  const qc = useQueryClient();

  const { data, isLoading, isError } = useQuery({
    queryKey: queryKeys.testManagement.detail(id),
    queryFn: () => getTestSystem(id),
  });

  const setArchived = useMutation({
    mutationFn: (archived: boolean) => updateTestSystem(id, { is_active: !archived }),
    onSuccess: () => {
      setConfirmingArchive(false);
      qc.invalidateQueries({ queryKey: queryKeys.testManagement.all() });
    },
  });

  if (isLoading) {
    return (
      <div className="p-6">
        <TableSkeleton rows={8} />
      </div>
    );
  }
  if (isError || !data) {
    return (
      <div className="p-6">
        <ErrorState message="That test system could not be loaded." />
      </div>
    );
  }

  const age = ageLabel(data);
  const currentWeight = formatWeight(data.current_weight_grams, data.weight_unit);

  // Figures Odoo showed on a tab rather than in the header, kept where the
  // staff look for them.
  const summaries: Partial<Record<AnimalTabId, React.ReactNode>> = {
    studies: data.highest_pain_category
      ? `Highest pain category: ${PAIN_CATEGORY_LABELS[data.highest_pain_category]}`
      : null,
    weights: currentWeight ? `Current weight: ${currentWeight}` : null,
  };
  const physicalSummary =
    data.last_physical_on || data.physical_due_on ? (
      <>
        Last physical: <DateText value={data.last_physical_on} /> · Next due:{" "}
        <DateText value={data.physical_due_on} />
      </>
    ) : null;

  return (
    <div className="p-6">
      <Link
        href="/tests/test-systems"
        className="mb-4 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" />
        Test Systems
      </Link>

      {/* The create page's header: sticky at the top of the scrolling page,
          with the page's buttons at the right. Editing puts Save changes and
          Cancel where Create and Cancel are when creating, so the form runs
          straight into the tabs as it does there. */}
      <div className="sticky top-0 z-10 -mx-6 mb-4 border-b border-border bg-background px-6 pt-2">
        <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-xl font-semibold text-foreground">{data.name}</h1>
              {/* An archived animal's availability reads "Archived" already;
                  the pill below says it once (QA, 2026-10-12: two tags). */}
              {data.is_active || data.unavailable_reason !== "Archived" ? (
                <AvailabilityBadge
                  isAvailable={data.is_available}
                  reason={data.unavailable_reason}
                />
              ) : null}
              {!data.is_active ? (
                <span className="inline-flex items-center rounded-full bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  Archived
                </span>
              ) : null}
            </div>
            {editing && !canAmendIdentity ? (
              <p className="mt-0.5 text-sm text-muted-foreground">
                Fields with a lock (ID number, species, strain, sex, date of birth, date of
                arrival, supplier) need the
                &quot;amend identity&quot; right to change.
              </p>
            ) : null}
          </div>

          {/* The "update animal information" button the users say went missing
              from Odoo. Date of death is never locked behind it. */}
          {editing ? (
            <div ref={setActionsSlot} className="flex items-center gap-2" />
          ) : (
            <div className="flex flex-col items-end gap-1">
              <div className="flex items-center gap-2">
                {/* Veterinary Care's view of the same animal: cases, exams,
                    treatments, reports and endpoint scores on one timeline. */}
                <PermissionGate appId="veterinary" action="read">
                  <Link
                    href={`/veterinary/animals/${data.id}`}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm font-medium hover:bg-muted"
                  >
                    <Stethoscope className="size-4" />
                    Veterinary Care
                  </Link>
                </PermissionGate>
                <PermissionGate appId="test_management" action="update">
                  <button
                    type="button"
                    onClick={() => setEditing(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm font-medium hover:bg-muted"
                  >
                    <Pencil className="size-4" />
                    Edit
                  </button>
                </PermissionGate>
                {/* Archiving asks first, since the animal leaves the lists;
                    bringing it back is one press. */}
                {canArchive ? (
                  <button
                    type="button"
                    onClick={() =>
                      data.is_active ? setConfirmingArchive(true) : setArchived.mutate(false)
                    }
                    disabled={setArchived.isPending}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-sm font-medium hover:bg-muted disabled:opacity-60"
                  >
                    {setArchived.isPending && !confirmingArchive ? (
                      <Loader2 className="size-4 animate-spin" />
                    ) : data.is_active ? (
                      <Archive className="size-4" />
                    ) : (
                      <ArchiveRestore className="size-4" />
                    )}
                    {data.is_active ? "Archive" : "Unarchive"}
                  </button>
                ) : null}
              </div>
              {setArchived.isError && !confirmingArchive ? (
                <p role="alert" className="text-sm text-destructive">
                  {setArchived.error instanceof Error
                    ? setArchived.error.message
                    : "That could not be saved."}
                </p>
              ) : null}
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmingArchive}
        title={`Archive ${data.name}?`}
        message={
          <>
            It leaves the Overview and every tab of the list but Archived and All. Its
            records are kept, and Unarchive brings it back.
          </>
        }
        confirmLabel="Archive"
        destructive={false}
        pending={setArchived.isPending}
        error={setArchived.error}
        onConfirm={() => setArchived.mutate(true)}
        onCancel={() => {
          setConfirmingArchive(false);
          setArchived.reset();
        }}
      />

      {editing ? (
        <AnimalHeaderForm
          animal={data}
          onSaved={() => setEditing(false)}
          onCancel={() => setEditing(false)}
          actionsIn={actionsSlot}
        />
      ) : (
        /*
          The Odoo form's layout, field for field, so the page reads the way the
          staff are used to (evidence/live-screenshots/02): two columns, then
          notes, location and temperament across the full width.

          Not shown, at the users' request: protein dosed and surgery
          attempted, and the body weight % change that sat under the chip ID.
          Date of arrival, supplier and PO number are shown again (user
          feedback, 2026-11-18).
        */
        <dl
          aria-label="Animal details"
          className="mb-6 grid gap-x-10 gap-y-2 rounded-xl border border-border bg-card p-4 text-sm sm:grid-cols-2"
        >
          <div className="space-y-2" data-testid="header-left">
            <Field label="Species" value={data.species?.name} />
            <Field label="Strain" value={data.strain?.name} />
            <Field label="Current Status" value={data.status?.name} />
            <Field label="ID Number" value={data.name} />
            <Field
              label="Sex"
              value={data.sex ? <span className="capitalize">{data.sex}</span> : null}
            />
            <Field
              label="Date of Birth"
              value={
                data.date_of_birth ? (
                  <>
                    <DateText value={data.date_of_birth} />
                    {age ? <span className="text-muted-foreground"> · {age}</span> : null}
                  </>
                ) : null
              }
            />
            <Field
              label="Date of Death"
              value={data.date_of_death ? <DateText value={data.date_of_death} /> : null}
            />
            <Field label="Chip ID" value={data.chip_id} />
          </div>

          <div className="space-y-2" data-testid="header-right">
            <Field
              label="Born In House"
              // Blank means nobody recorded it, which is not "no".
              value={
                data.born_in_house === null ? null : data.born_in_house ? "Yes" : "No"
              }
            />
            <Field label="Maternal Chip ID" value={data.maternal_chip_id} />
            <Field label="Paternal Chip ID" value={data.paternal_chip_id} />
            <Field
              label="Date of Arrival"
              value={data.date_of_arrival ? <DateText value={data.date_of_arrival} /> : null}
            />
            <Field label="Supplier" value={data.vendor?.name} />
            <Field label="PO Number" value={data.po_number} />
            <Field label="Number of Times Dosed" value={String(data.times_dosed)} />
            <Field label="Number of Times Bled" value={String(data.times_bled)} />
          </div>

          <div
            className="space-y-2 border-t border-border pt-3 sm:col-span-2"
            data-testid="header-full"
          >
            <Field label="Additional Notes" value={data.additional_notes} multiline />
            <Field label="Location" value={data.location?.name} />
            <Field label="Temperament" value={data.temperament} multiline />
          </div>
        </dl>
      )}

      <AnimalTabStrip active={tab} onSelect={setTab} />

      {tab === "vetCare" ? (
        <VeterinaryCareTab
          testSystemId={id}
          birthDate={data.date_of_birth}
          currentLocation={data.location?.name ?? null}
          physicalSummary={physicalSummary}
        />
      ) : tab === "comments" ? (
        /*
          The addon's Comments tab, with a chatter thread behind it.

          `test.comment` was dated free text with no author. The thread carries
          who wrote it, gives the animal followers, and logs changes to the
          tracked fields — death date, species, strain, status, location,
          archived — automatically, which a list of notes could not do.
        */
        <Chatter resModel="tms.test_system" resId={id} />
      ) : tab === "attachments" ? (
        <Attachments resModel="tms.test_system" resId={id} startFolded={false} />
      ) : (
        <RecordsTab
          testSystemId={id}
          kind={tab}
          weightUnit={data.weight_unit}
          summary={summaries[tab]}
          birthDate={data.date_of_birth}
          currentLocation={data.location?.name ?? null}
        />
      )}
    </div>
  );
}

function Field({
  label,
  value,
  multiline,
}: {
  label: string;
  value: React.ReactNode;
  multiline?: boolean;
}) {
  const empty = value === null || value === undefined || value === "";
  return (
    <div className="grid grid-cols-[11rem_1fr] gap-3">
      <dt className="font-medium text-foreground">{label}</dt>
      <dd className={cn("text-foreground", multiline && "whitespace-pre-line")}>
        {empty ? <Blank /> : value}
      </dd>
    </div>
  );
}
