"use client";

/**
 * A student's guardians: who they are, how they are related, which one is
 * primary and who to call in an emergency. Each change saves at once; the
 * server answers with the whole list, which replaces the cached record's.
 *
 * A guardian is a Contacts record linked to the student. Removing one unlinks
 * it here and leaves the contact itself alone.
 */

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ListTable, PrimaryButton, StatusPill, Td, Th, Tr } from "@/components/erp";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  RELATIONSHIP_LABELS,
  STUDENT_RES_MODEL,
  addGuardian,
  refreshChatter,
  removeGuardian,
  updateGuardian,
  type GuardianLinkInput,
  type GuardianRelationship,
  type GuardianSummary,
  type Student,
} from "@/lib/school";

import { AddGuardianDialog } from "./AddGuardianDialog";

const RELATIONSHIP_OPTIONS = (
  Object.keys(RELATIONSHIP_LABELS) as GuardianRelationship[]
).map((r) => ({ value: r, label: RELATIONSHIP_LABELS[r] }));

type LinkChange = Partial<
  Pick<GuardianLinkInput, "relationship_type" | "is_primary" | "is_emergency_contact">
>;

export function StudentGuardiansPanel({ student }: { student: Student }) {
  const queryClient = useQueryClient();
  const { canUpdate } = useAppPermissions("school");
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<GuardianSummary | null>(null);
  const [panelError, setPanelError] = useState<string | null>(null);

  /** The server's new list goes straight into the cached record, then
   *  everything that shows guardians reloads. */
  const applied = (guardians: GuardianSummary[]) => {
    queryClient.setQueryData<Student>(queryKeys.school.students.detail(student.id), (prev) =>
      prev
        ? {
            ...prev,
            guardians,
            primary_guardian: guardians.find((g) => g.is_primary)?.name ?? null,
          }
        : prev,
    );
    queryClient.invalidateQueries({ queryKey: queryKeys.school.students.all() });
    queryClient.invalidateQueries({ queryKey: queryKeys.school.guardians.all() });
    refreshChatter(STUDENT_RES_MODEL, student.id);
  };

  const add = useMutation({
    mutationFn: (body: GuardianLinkInput) => addGuardian(student.id, body),
    onSuccess: (guardians) => {
      applied(guardians);
      setAdding(false);
      setPanelError(null);
      toast("Guardian added");
    },
  });

  const change = useMutation({
    mutationFn: ({ linkId, body }: { linkId: string; body: LinkChange }) =>
      updateGuardian(student.id, linkId, body),
    onSuccess: (guardians) => {
      applied(guardians);
      setPanelError(null);
      toast("Saved");
    },
    onError: (err) => setPanelError(formErrorFrom(err, "Could not save the guardian.") ?? null),
  });

  const remove = useMutation({
    mutationFn: (linkId: string) => removeGuardian(student.id, linkId),
    onSuccess: (guardians) => {
      applied(guardians);
      setRemoving(null);
      setPanelError(null);
      toast("Guardian removed");
    },
  });

  const busy = change.isPending;
  const guardians = student.guardians;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          {guardians.length === 0
            ? "No guardian yet. Add the parent or guardian the school should contact."
            : "Guardians are Contacts records; open one to edit their details."}
        </p>
        {canUpdate && (
          <PrimaryButton
            onClick={() => {
              add.reset();
              setAdding(true);
            }}
          >
            Add guardian
          </PrimaryButton>
        )}
      </div>

      {panelError && (
        <div className="flex items-start justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
          <span>{panelError}</span>
          <button
            type="button"
            onClick={() => setPanelError(null)}
            className="shrink-0 text-xs underline-offset-2 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {guardians.length > 0 && (
        <ListTable
          head={
            <>
              <Th>Name</Th>
              <Th>Relationship</Th>
              <Th>Phone</Th>
              <Th>Email</Th>
              <Th>Primary</Th>
              <Th>Emergency contact</Th>
              {canUpdate && <Th align="right">{""}</Th>}
            </>
          }
        >
          {guardians.map((g) => (
              <Tr key={g.link_id}>
                <Td>
                  <Link
                    href={`/partners/${g.partner_id}`}
                    className="font-medium text-foreground underline-offset-2 hover:underline"
                  >
                    {g.name}
                  </Link>
                </Td>
                <Td>
                  {canUpdate ? (
                    <SearchableSelect
                      floating
                      className="w-40"
                      value={g.relationship_type}
                      disabled={busy}
                      onChange={(v) =>
                        change.mutate({
                          linkId: g.link_id,
                          body: { relationship_type: v as GuardianRelationship },
                        })
                      }
                      options={RELATIONSHIP_OPTIONS}
                    />
                  ) : (
                    RELATIONSHIP_LABELS[g.relationship_type]
                  )}
                </Td>
                <Td>{[g.mobile, g.phone].filter(Boolean).join(" · ") || "—"}</Td>
                <Td>
                  {g.email ? (
                    <a href={`mailto:${g.email}`} className="underline-offset-2 hover:underline">
                      {g.email}
                    </a>
                  ) : (
                    "—"
                  )}
                </Td>
                <Td>
                  {g.is_primary ? (
                    <StatusPill tone="good">Primary</StatusPill>
                  ) : canUpdate ? (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        change.mutate({ linkId: g.link_id, body: { is_primary: true } })
                      }
                      className="text-xs text-primary underline-offset-2 hover:underline disabled:opacity-50"
                    >
                      Make primary
                    </button>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </Td>
                <Td>
                  <input
                    type="checkbox"
                    aria-label={`${g.name} is an emergency contact`}
                    checked={g.is_emergency_contact}
                    disabled={!canUpdate || busy}
                    title={canUpdate ? undefined : "You need edit access to change this"}
                    onChange={(e) =>
                      change.mutate({
                        linkId: g.link_id,
                        body: { is_emergency_contact: e.target.checked },
                      })
                    }
                    className="size-4 rounded-[3px] accent-[hsl(var(--foreground))]"
                  />
                </Td>
                {canUpdate && (
                  <Td align="right">
                    <button
                      type="button"
                      onClick={() => {
                        remove.reset();
                        setRemoving(g);
                      }}
                      className="text-xs text-destructive underline-offset-2 hover:underline"
                    >
                      Remove
                    </button>
                  </Td>
                )}
              </Tr>
          ))}
        </ListTable>
      )}

      <AddGuardianDialog
        open={adding}
        onClose={() => setAdding(false)}
        linkedPartnerIds={guardians.map((g) => g.partner_id)}
        firstGuardian={guardians.length === 0}
        pending={add.isPending}
        error={add.error}
        onSubmit={(body) => add.mutate(body)}
      />

      <ConfirmDialog
        open={removing !== null}
        title="Remove guardian"
        message={
          removing ? (
            <>
              Remove <strong>{removing.name}</strong> as a guardian of {student.full_name}? The
              contact stays in Contacts.
              {removing.is_primary && guardians.length > 1 && (
                <> Another guardian becomes primary.</>
              )}
            </>
          ) : (
            ""
          )
        }
        confirmLabel="Remove"
        destructive
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => removing && remove.mutate(removing.link_id)}
        onCancel={() => setRemoving(null)}
      />
    </div>
  );
}
