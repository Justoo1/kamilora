"use client";

/**
 * A chemical's full record.
 *
 * Follows the Projects detail page pattern, not Substance Tracker's own:
 * there is no Edit-mode toggle — every field is always editable, `draftFrom`
 * seeds local state keyed by `version`, and the header's Save/Discard pair is
 * simply disabled until something actually changed. Substance Tracker's
 * detail page locks fields behind an Edit button instead; this one does not,
 * per this module's own spec.
 */

import { use, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Archive, ArchiveRestore, Loader2, Printer, X } from "lucide-react";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SafetyFieldsSection } from "@/components/chem-inventory/SafetyFieldsSection";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import {
  SAFETY_FIELDS,
  archiveChemical,
  fetchChemical,
  fetchChemicalLabelsBlob,
  unarchiveChemical,
  updateChemical,
  type SafetyField,
} from "@/lib/chem-inventory";
import { DetailsStoragePanel, changedKeys, draftFrom, type Draft } from "./DetailsStoragePanel";

function messageFor(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error) return err.message;
  return "Something went wrong. Please try again.";
}

const BOOLEAN_KEYS = new Set<keyof Draft>(["is_exclude_from_mss", ...SAFETY_FIELDS]);
const ARRAY_KEYS = new Set<keyof Draft>(["storage_option_ids"]);

function ChemicalDetailContent({ id }: { id: string }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);

  const { data: chemical, isLoading } = useQuery({
    queryKey: queryKeys.chemInventory.chemicals.detail(id),
    queryFn: () => fetchChemical(id),
  });

  // Seed the draft from the chemical, and re-seed whenever the server hands
  // back a newer version (after a save) — adjusted during render, the same
  // pattern the Projects detail page uses, so a save never paints one
  // frame of the old values before correcting itself.
  const [seeded, setSeeded] = useState<{ version: number; draft: Draft } | null>(null);
  if (chemical && seeded?.version !== chemical.version) {
    setSeeded({ version: chemical.version, draft: draftFrom(chemical) });
  }
  const draft = seeded?.draft ?? null;
  const setDraft = (update: (current: Draft) => Draft) =>
    setSeeded((current) => (current ? { ...current, draft: update(current.draft) } : current));

  const changed = chemical && draft ? changedKeys(chemical, draft) : [];
  const isDirty = changed.length > 0;
  const hasStorageOption = draft ? draft.storage_option_ids.length > 0 : true;

  function invalidate() {
    queryClient.invalidateQueries({ queryKey: queryKeys.chemInventory.chemicals.all() });
  }

  const save = useMutation({
    mutationFn: () => {
      if (!chemical || !draft) throw new Error("Nothing to save");
      const payload: Record<string, unknown> = {};
      for (const key of changed) {
        if (BOOLEAN_KEYS.has(key)) {
          payload[key] = draft[key];
        } else if (ARRAY_KEYS.has(key)) {
          payload[key] = draft.storage_option_ids;
        } else if (key === "barcode_print_size") {
          payload[key] = Number(draft.barcode_print_size) || 100;
        } else {
          payload[key] = draft[key] || null;
        }
      }
      return updateChemical(id, {
        ...payload,
        // Sent so a concurrent edit is a 409 rather than a silent overwrite.
        expected_version: chemical.version,
      });
    },
    onSuccess: (updated) => {
      setError(null);
      queryClient.setQueryData(queryKeys.chemInventory.chemicals.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  const archiveToggle = useMutation({
    mutationFn: () => (chemical?.active ? archiveChemical(id) : unarchiveChemical(id)),
    onSuccess: (updated) => {
      setError(null);
      queryClient.setQueryData(queryKeys.chemInventory.chemicals.detail(id), updated);
      invalidate();
    },
    onError: (err) => setError(messageFor(err)),
  });

  async function printLabel() {
    setError(null);
    const win = window.open("", "_blank");
    try {
      setPrinting(true);
      const blob = await fetchChemicalLabelsBlob([id]);
      const url = URL.createObjectURL(blob);
      if (win) win.location.href = url;
      else window.open(url, "_blank");
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (err) {
      win?.close();
      setError(messageFor(err));
    } finally {
      setPrinting(false);
    }
  }

  function toggleSafety(field: SafetyField, checked: boolean) {
    setDraft((current) => ({ ...current, [field]: checked }));
  }

  if (isLoading || !chemical || !draft) {
    return <div className="p-6 text-sm text-muted-foreground">Loading chemical…</div>;
  }

  return (
    <div className="flex flex-col h-full overflow-auto">
      <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-card/50 shrink-0 gap-2 flex-wrap">
        <div className="flex items-center gap-2 text-sm min-w-0">
          <Link
            href="/chem-inventory/chemicals"
            className="text-muted-foreground hover:text-primary"
          >
            Chemicals
          </Link>
          <span className="text-muted-foreground">/</span>
          <span className="font-mono font-semibold text-primary truncate">
            {chemical.chemical_number}
          </span>
          {!chemical.active && (
            <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">
              Archived
            </span>
          )}
          {isDirty && (
            <span className="text-xs text-amber-600 dark:text-amber-400">
              · unsaved changes
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <Button
            size="sm"
            className="h-7 px-3 text-xs"
            disabled={!isDirty || !hasStorageOption || save.isPending}
            onClick={() => save.mutate()}
          >
            {save.isPending ? "Saving…" : "Save"}
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 px-3 text-xs"
            disabled={!isDirty || save.isPending}
            onClick={() => setSeeded({ version: chemical.version, draft: draftFrom(chemical) })}
          >
            Discard
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="h-7 gap-1.5"
            disabled={printing}
            onClick={printLabel}
          >
            {printing ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Printer className="h-3.5 w-3.5" />
            )}
            Print label
          </Button>
          <PermissionGate appId="chem_inventory" action="update">
            <Button
              size="sm"
              variant="outline"
              className="h-7 gap-1.5"
              disabled={archiveToggle.isPending}
              onClick={() => archiveToggle.mutate()}
            >
              {chemical.active ? (
                <Archive className="h-3.5 w-3.5" />
              ) : (
                <ArchiveRestore className="h-3.5 w-3.5" />
              )}
              {chemical.active ? "Archive" : "Reactivate"}
            </Button>
          </PermissionGate>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2 mx-4 mt-3 rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
          <span className="flex-1">{error}</span>
          <button onClick={() => setError(null)} aria-label="Dismiss">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <div className="p-6 space-y-8">
        <section>
          <h2 className="text-sm font-semibold text-foreground mb-1">{chemical.name}</h2>
          <div className="border-b border-border mb-4" />
        </section>

        <DetailsStoragePanel chemical={chemical} draft={draft} setDraft={setDraft} />

        <SafetyFieldsSection values={draft} onChange={toggleSafety} />

        <section>
          <h2 className="text-sm font-semibold text-foreground mb-1">Audit trail</h2>
          <div className="border-b border-border mb-4" />
          <Chatter resModel="chem_chemical" resId={id} />
        </section>
      </div>
    </div>
  );
}

export default function ChemicalDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  return (
    <PermissionGate appId="chem_inventory" action="read" fallback={<AccessDenied />}>
      <ChemicalDetailContent id={id} />
    </PermissionGate>
  );
}
