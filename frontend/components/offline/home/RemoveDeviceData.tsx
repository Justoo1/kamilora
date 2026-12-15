"use client";

import { useState } from "react";
import { Trash2 } from "lucide-react";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { Button } from "@/components/ui/button";
import { wipeDevice } from "@/lib/offline/device";
import { plural } from "./format";

/**
 * "Remove this device's data": everything the device keeps for offline use,
 * the unsent changes included, after a confirmation that counts them.
 */
export function RemoveDeviceData({
  unsent,
  owner,
  mine,
  onRemoved,
}: {
  /** Changes on the device not sent yet. */
  unsent: number;
  /** Whose data it is. */
  owner: string;
  /** The data is the signed-in person's own. */
  mine: boolean;
  onRemoved?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const lost = unsent
    ? mine
      ? ` ${plural(unsent, "change you haven't sent yet is", "changes you haven't sent yet are")} deleted with it and will be lost.`
      : ` ${plural(unsent, `change ${owner} hasn't sent yet is`, `changes ${owner} hasn't sent yet are`)} deleted with it and will be lost.`
    : " Nothing is waiting to be sent, so no change is lost.";

  async function remove() {
    setPending(true);
    setError(null);
    try {
      await wipeDevice();
      setOpen(false);
      onRemoved?.();
    } catch (err) {
      setError(err instanceof Error ? err : new Error("Couldn't remove this device's data. Please try again."));
    } finally {
      setPending(false);
    }
  }

  return (
    <>
      <Button
        variant="destructive"
        size="sm"
        onClick={() => {
          setError(null);
          setOpen(true);
        }}
      >
        <Trash2 className="size-3.5" aria-hidden="true" />
        Remove this device&apos;s data
      </Button>
      <ConfirmDialog
        open={open}
        title="Remove this device's data?"
        message={
          <>
            Everything this device keeps for offline use for {mine ? "you" : owner} is deleted: the downloads,
            the sync log and the PIN.{lost}
          </>
        }
        confirmLabel="Remove data"
        destructive
        pending={pending}
        error={error}
        onConfirm={() => void remove()}
        onCancel={() => setOpen(false)}
      />
    </>
  );
}
