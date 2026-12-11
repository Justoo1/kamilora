"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";

import { Modal } from "@/components/shared/Modal";
import type { RecurrenceUpdateMode } from "@/lib/calendar";
import { cn } from "@/lib/utils";

const OPTIONS: { value: RecurrenceUpdateMode; label: string; description: string }[] = [
  {
    value: "this_event",
    label: "This event",
    description: "Only this occurrence is affected.",
  },
  {
    value: "this_and_following",
    label: "This and following events",
    description: "This and every later occurrence in the series.",
  },
  {
    value: "all_events",
    label: "All events",
    description: "Every occurrence in the series, including past ones.",
  },
];

/** The classic recurring-event edit dialog: this / this-and-following / all —
 * shown whenever the user edits, drags, resizes, or deletes a recurring
 * occurrence. */
export function RecurrenceEditDialog({
  open,
  action,
  onClose,
  onConfirm,
  submitting,
}: {
  open: boolean;
  action: "save" | "delete";
  onClose: () => void;
  onConfirm: (mode: RecurrenceUpdateMode) => void;
  submitting?: boolean;
}) {
  const [mode, setMode] = useState<RecurrenceUpdateMode>("this_event");

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={action === "delete" ? "Delete Recurring Event" : "Edit Recurring Event"}
    >
      <div className="flex flex-col gap-4">
        <p className="text-sm text-muted-foreground">
          This is a recurring event. Which occurrences do you want to{" "}
          {action === "delete" ? "delete" : "update"}?
        </p>

        <div className="flex flex-col gap-2">
          {OPTIONS.map((opt) => (
            <label
              key={opt.value}
              className={cn(
                "flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2.5 transition-colors",
                mode === opt.value
                  ? "border-primary bg-primary/5"
                  : "border-border hover:bg-muted/30",
              )}
            >
              <input
                type="radio"
                name="recurrence-update-mode"
                className="mt-0.5 accent-primary"
                checked={mode === opt.value}
                onChange={() => setMode(opt.value)}
              />
              <span>
                <span className="block text-sm font-medium text-foreground">
                  {opt.label}
                </span>
                <span className="block text-xs text-muted-foreground">
                  {opt.description}
                </span>
              </span>
            </label>
          ))}
        </div>

        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => onConfirm(mode)}
            disabled={submitting}
            className={cn(
              "flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-60",
              action === "delete"
                ? "bg-destructive text-destructive-foreground hover:bg-destructive/90"
                : "bg-primary text-primary-foreground hover:bg-primary/90",
            )}
          >
            {submitting && <Loader2 className="size-3.5 animate-spin" />}
            {action === "delete" ? "Delete" : "Save"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
