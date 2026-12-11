"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Loader2, Plus, Trash2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  createColorScheme,
  deleteColorScheme,
  type ColorSchemeResponse,
  type ReservationResponse,
} from "@/lib/facility";

import { ColorSwatch, DEFAULT_STUDY_COLOR } from "./ColorSchemeEditor";

const inputClass =
  "rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary";

/** Saved colour schemes for one reservation, with add and delete.
 *
 * Both mutations return the whole reservation, so the detail page's cached
 * record is replaced in place rather than invalidated and re-fetched. */
export function ColorSchemeCard({ reservation }: { reservation: ReservationResponse }) {
  const qc = useQueryClient();
  const [adding, setAdding] = useState(false);
  const [studyNumber, setStudyNumber] = useState(reservation.study_number ?? "");
  const [color, setColor] = useState(DEFAULT_STUDY_COLOR);
  const [deleteTarget, setDeleteTarget] = useState<ColorSchemeResponse | null>(null);
  const [formError, setFormError] = useState<string | null>(null);

  function onSaved(updated: ReservationResponse) {
    qc.setQueryData(queryKeys.facility.reservations.detail(reservation.id), updated);
  }

  const { mutate: add, isPending: saving, error: addError } = useMutation({
    mutationFn: () =>
      createColorScheme(reservation.id, {
        study_number: studyNumber.trim() || null,
        color,
      }),
    onSuccess: (updated) => {
      onSaved(updated);
      setAdding(false);
      setColor(DEFAULT_STUDY_COLOR);
      setStudyNumber(reservation.study_number ?? "");
    },
  });

  const { mutate: remove, isPending: deleting, error: deleteError } = useMutation({
    mutationFn: (schemeId: string) => deleteColorScheme(reservation.id, schemeId),
    onSuccess: (updated) => {
      onSaved(updated);
      setDeleteTarget(null);
    },
  });

  function handleAdd() {
    // The reservation may carry no study number of its own, in which case the
    // backend has nothing to default to and would 422.
    if (!studyNumber.trim() && !reservation.study_number) {
      setFormError("Enter the study number this colour applies to.");
      return;
    }
    setFormError(null);
    add();
  }

  const errorMessage =
    formError ??
    (addError instanceof ApiError
      ? addError.message
      : addError
        ? "Failed to save the colour."
        : null);

  return (
    <>
      <div className="flex flex-col gap-3">
        {errorMessage && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            {errorMessage}
          </div>
        )}

        {reservation.color_schemes.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No study colours yet — blocks for this study show the Scheduled view&apos;s
            default styling.
          </p>
        ) : (
          <div className="flex flex-col gap-1.5">
            {reservation.color_schemes.map((scheme) => (
              <div
                key={scheme.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-border px-3 py-1.5"
              >
                <ColorSwatch color={scheme.color} label={scheme.study_number} />
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs uppercase text-muted-foreground">
                    {scheme.color}
                  </span>
                  <PermissionGate appId="facility" action="update">
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(scheme)}
                      className="flex items-center justify-center size-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/5 transition-colors"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </PermissionGate>
                </div>
              </div>
            ))}
          </div>
        )}

        <PermissionGate appId="facility" action="update">
          {adding ? (
            <div className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                value={studyNumber}
                onChange={(e) => setStudyNumber(e.target.value)}
                placeholder="Study number"
                className={`${inputClass} flex-1 min-w-[120px]`}
              />
              <input
                type="color"
                value={color}
                onChange={(e) => setColor(e.target.value)}
                aria-label="Study colour"
                className="size-8 shrink-0 cursor-pointer rounded-lg border border-border bg-background p-0.5"
              />
              <button
                type="button"
                onClick={handleAdd}
                disabled={saving}
                className="flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-60 transition-colors"
              >
                {saving && <Loader2 className="size-3.5 animate-spin" />}
                Save
              </button>
              <button
                type="button"
                onClick={() => {
                  setAdding(false);
                  setFormError(null);
                }}
                className="rounded-lg border border-border px-2.5 py-1 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setAdding(true)}
              className="flex items-center gap-1.5 self-start rounded-lg border border-dashed border-border px-3 py-1.5 text-xs font-medium text-muted-foreground hover:text-foreground hover:border-foreground/30 transition-colors"
            >
              <Plus className="size-3.5" />
              Add Colour
            </button>
          )}
        </PermissionGate>
      </div>

      <Modal
        open={!!deleteTarget}
        onClose={() => setDeleteTarget(null)}
        title="Remove Study Colour"
      >
        <p className="text-sm text-muted-foreground">
          Remove the colour for <strong>{deleteTarget?.study_number}</strong>? Its
          Blocks on the Scheduled board fall back to the default styling.
        </p>
        {deleteError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {deleteError instanceof ApiError
              ? deleteError.message
              : "Failed to remove the colour."}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setDeleteTarget(null)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => deleteTarget && remove(deleteTarget.id)}
            disabled={deleting}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {deleting && <Loader2 className="size-3.5 animate-spin" />}
            Remove
          </button>
        </div>
      </Modal>
    </>
  );
}
