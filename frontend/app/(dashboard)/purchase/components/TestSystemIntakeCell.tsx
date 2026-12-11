"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Rabbit } from "lucide-react";

import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createFromPurchaseLine,
  getIntakePreview,
} from "@/lib/test-management";

/**
 * Odoo's "Add to test system" button, on the purchase order line.
 *
 * Renders nothing at all unless the line is for a product flagged as a test
 * system — a button on a box of pipette tips is a question nobody in it can
 * answer. Once it IS such a line, something always shows: either the button or
 * the reason it cannot run, because a line that silently offers nothing sends
 * somebody hunting through the product record to find out why.
 *
 * Gated on `test_management:intake`. A Purchase user holding every purchase
 * verb does not get to mint colony records, so somebody without it sees
 * nothing here rather than a button that 403s.
 */
export function TestSystemIntakeCell({ lineId }: { lineId: string }) {
  const perms = useAppPermissions("test_management");
  const router = useRouter();
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);

  const canIntake = perms.has("intake");

  const preview = useQuery({
    queryKey: ["test-management", "intake", lineId],
    queryFn: () => getIntakePreview(lineId),
    enabled: canIntake,
    // A line that is not a test system is the common case and never changes
    // on this screen; don't re-ask on every focus.
    staleTime: 60_000,
    retry: false,
  });

  const create = useMutation({
    mutationFn: () => createFromPurchaseLine(lineId),
    onSuccess: (created) => {
      setError(null);
      qc.invalidateQueries({ queryKey: ["test-management"] });
      // Straight to the colony, filtered to what was just created — the next
      // thing anyone does is chip and weigh them.
      if (created.length === 1) {
        router.push(`/tests/test-systems/${created[0].id}`);
      } else {
        router.push("/tests/test-systems");
      }
    },
    onError: (e: unknown) =>
      setError(
        e instanceof Error ? e.message : "Those test systems could not be created.",
      ),
  });

  if (!canIntake || !preview.data?.is_test_system) return null;

  const { can_create, blocked_reason, quantity } = preview.data;

  if (!can_create) {
    return (
      <span
        className="text-xs text-muted-foreground"
        title={blocked_reason ?? undefined}
      >
        {blocked_reason}
      </span>
    );
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <button
        type="button"
        onClick={() => create.mutate()}
        disabled={create.isPending}
        className={cn(
          "inline-flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1",
          "text-xs font-medium hover:bg-muted disabled:opacity-50",
        )}
      >
        <Rabbit className="size-3.5" />
        {/* The button names its consequence and carries the figure. "Add to
            test system" does not say how many it is about to create. */}
        {create.isPending
          ? "Creating…"
          : `Create ${quantity} test system${quantity === 1 ? "" : "s"}`}
      </button>
      {error ? <span className="text-xs text-destructive">{error}</span> : null}
    </div>
  );
}
