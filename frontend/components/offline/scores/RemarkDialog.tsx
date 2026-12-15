"use client";

/** The remark of one score cell, edited in a small dialog (the grid has no room). */

import { useState } from "react";

import { GhostButton, PrimaryButton } from "@/components/erp";
import { Modal } from "@/components/shared/Modal";
import { EXM_LIMITS } from "@/lib/exams";

export function RemarkDialog({
  label,
  remark,
  onDone,
  onClose,
}: {
  /** "Class test 1 for Ama Owusu". */
  label: string;
  remark: string;
  onDone: (remark: string) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState(remark);
  const [error, setError] = useState<string | null>(null);

  const done = () => {
    const value = text.trim();
    if (value.length > EXM_LIMITS.remark) {
      setError(`Remark must be ${EXM_LIMITS.remark} characters or fewer.`);
      return;
    }
    onDone(value);
  };

  return (
    <Modal open onClose={onClose} title="Remark">
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          done();
        }}
      >
        <p className="truncate text-sm text-muted-foreground" title={label}>
          {label}
        </p>
        <div>
          <label htmlFor="offline-remark" className="block text-[13px] text-foreground">
            Remark
          </label>
          <textarea
            id="offline-remark"
            autoFocus
            rows={3}
            maxLength={EXM_LIMITS.remark}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setError(null);
            }}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? "offline-remark-error" : "offline-remark-count"}
            className="mt-1 w-full rounded-md border border-border bg-muted/70 px-2 py-1.5 text-sm focus:border-ring focus:outline-none"
          />
          <div className="flex justify-between gap-2 text-[11px]">
            {error ? (
              <p id="offline-remark-error" role="alert" className="text-destructive">
                {error}
              </p>
            ) : (
              <span className="text-muted-foreground">Leave blank for no remark.</span>
            )}
            <span id="offline-remark-count" className="tabular-nums text-muted-foreground">
              {text.length}/{EXM_LIMITS.remark}
            </span>
          </div>
        </div>
        <div className="flex justify-end gap-2">
          <GhostButton onClick={onClose}>Cancel</GhostButton>
          <PrimaryButton type="submit">Done</PrimaryButton>
        </div>
      </form>
    </Modal>
  );
}
