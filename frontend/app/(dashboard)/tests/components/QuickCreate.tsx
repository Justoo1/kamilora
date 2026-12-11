"use client";

import { useState } from "react";
import { createPortal } from "react-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import type { PermissionAction } from "@/lib/use-app-permissions";
import { ErrorState } from "./shared";

/**
 * A "+ New" button beside a picker that creates the thing being picked, right
 * here, and selects it.
 *
 * Odoo's `can_create="true"` on a many2one: typing a location that doesn't
 * exist offered to create it without leaving the animal. Without this, a
 * technician housing a new animal in a new cage had to go to Configuration →
 * Locations, add it, come back and start the form again.
 *
 * Only the name is asked for. Anything more belongs on the catalogue's own
 * screen, which is still there for the rest.
 */
export function QuickCreate({
  label,
  appId,
  action,
  create,
  invalidate,
  onCreated,
}: {
  /** What is being created — "location", "species". */
  label: string;
  /** The right that creating one needs, so the button is shown only to
   *  somebody who can press it. */
  appId: string;
  action: PermissionAction;
  create: (name: string) => Promise<{ id: string }>;
  /** Query keys to refetch so the picker lists the new row. */
  invalidate: readonly (readonly unknown[])[];
  onCreated: (id: string) => void;
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: () => create(name.trim()),
    onSuccess: async (created) => {
      await Promise.all(invalidate.map((key) => qc.invalidateQueries({ queryKey: [...key] })));
      onCreated(created.id);
      setOpen(false);
      setName("");
      setError(null);
    },
    onError: (e: unknown) =>
      setError(e instanceof Error ? e.message : `That ${label} could not be saved.`),
  });

  // The button sits inside the parent form, so the popup is portalled to the
  // body: a <form> inside a <form> is not HTML, and React flags it (it would
  // break hydration too). React still bubbles the submit through the portal
  // to the parent form's onSubmit, hence the stopPropagation below. Built only
  // once open, so there is no document on the server to portal into.
  const popup = open ? (
    <Modal open onClose={() => setOpen(false)} title={`New ${label}`}>
      {/* A form of its own, so Enter saves this and not the animal behind it. */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (name.trim()) save.mutate();
        }}
        className="flex flex-col gap-3"
      >
        {error ? <ErrorState message={error} /> : null}
        <label className="flex flex-col gap-1 text-sm">
          <span className="text-muted-foreground">Name</span>
          <input
            autoFocus
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="rounded-lg border border-border bg-background px-3 py-2"
          />
        </label>
        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-sm hover:bg-muted"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={save.isPending || !name.trim()}
            className="rounded-lg bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground disabled:opacity-50"
          >
            {save.isPending ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </Modal>
  ) : null;

  return (
    <PermissionGate appId={appId} action={action}>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={`New ${label}`}
        title={`New ${label}`}
        className="inline-flex size-9 shrink-0 items-center justify-center rounded-lg border border-border text-muted-foreground hover:bg-muted hover:text-foreground"
      >
        <Plus className="size-4" />
      </button>

      {popup ? createPortal(popup, document.body) : null}
    </PermissionGate>
  );
}
