"use client";

import { createContext, useContext } from "react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import type { PermissionAction } from "@/lib/use-app-permissions";

/*
  Where a record tab reads and writes, and whose rights decide its buttons.

  The record tabs were written for the animal's page here, against this
  module's own routes and rights. Veterinary Care shows the same tabs for the
  same records (user feedback, 2026-11-18: enter them where the care request
  is), through its own routes and under its own rights. Rather than a second
  copy of every form, a tab asks this context where it is. Outside a provider
  it is on the animal's page, and nothing changes.
*/

type Actions = "create" | "update" | "delete" | "review";

export type RecordApi = {
  list: (animalId: string) => Promise<unknown>;
  create: (animalId: string, body: unknown) => Promise<unknown>;
  update: (animalId: string, rowId: string, body: unknown) => Promise<unknown>;
  remove: (animalId: string, rowId: string) => Promise<void>;
  /** Countersign: physical exams only. */
  review?: (animalId: string, rowId: string) => Promise<unknown>;
};

export type RecordSource = {
  /** The app whose rights gate the buttons, and the verb for each. */
  appId: string;
  actions: Record<Actions, PermissionAction>;
  /** The calls for the one kind this tab shows. Left out, the tab uses this
   *  module's own. */
  api?: RecordApi;
  /** The list's cache key. Left out, this module's own. */
  queryKey?: readonly unknown[];
  /** After a save or a delete, beside the tab's own refresh. */
  onChanged?: () => void;
  /** Nothing is added, changed or deleted here, whatever rights the reader
   *  holds: the animal's page shows what Veterinary Care recorded. */
  readOnly?: boolean;
};

const HERE: RecordSource = {
  appId: "test_management",
  actions: { create: "create", update: "update", delete: "delete", review: "review_exam" },
};

/** The animal's page, for the records that are entered in Veterinary Care. */
export const READ_ONLY_HERE: RecordSource = { ...HERE, readOnly: true };

const RecordSourceContext = createContext<RecordSource>(HERE);

export const RecordSourceProvider = RecordSourceContext.Provider;

export function useRecordSource(): RecordSource {
  return useContext(RecordSourceContext);
}

/** A button only somebody with the right for it sees. */
export function RecordGate({
  action,
  children,
}: {
  action: Actions;
  children: React.ReactNode;
}) {
  const source = useRecordSource();
  if (source.readOnly) return null;
  return (
    <PermissionGate appId={source.appId} action={source.actions[action]}>
      {children}
    </PermissionGate>
  );
}
