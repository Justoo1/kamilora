"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { ChevronRight, Loader2 } from "lucide-react";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/context/auth-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  createDocument,
  getDocumentTypes,
} from "@/lib/sop-tracker";

export default function NewSopPage() {
  return (
    <PermissionGate appId="sop_tracker" action="create" fallback={<AccessDenied />}>
      <NewSopForm />
    </PermissionGate>
  );
}

function NewSopForm() {
  const router = useRouter();
  const qc = useQueryClient();
  const { state: auth } = useAuth();
  // Display order is the SOP administrator's (Document Admin tier, `delete`
  // verb; platform admins hold every verb) — the server checks the same.
  const isSopAdmin = useAppPermissions("sop_tracker").has("delete");
  const ownerLabel =
    auth.status === "authenticated"
      ? auth.user.full_name || auth.user.email
      : "You";

  const [name, setName] = useState("");
  const [typeId, setTypeId] = useState("");
  const [sequence, setSequence] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const { data: typesData, error: typesError } = useQuery({
    queryKey: queryKeys.sopTracker.documentTypes(),
    queryFn: () => getDocumentTypes(),
    staleTime: 5 * 60 * 1000,
  });
  const types = typesData?.items ?? [];

  const { mutate: create, isPending: submitting, error: saveError } = useMutation({
    mutationFn: () =>
      createDocument({
        name: name.trim(),
        type_id: typeId,
        ...(isSopAdmin && sequence.trim() ? { sequence: Number(sequence) } : {}),
      }),
    onSuccess: (doc) => {
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documents.all() });
      router.push(`/sop-tracker/documents/${doc.id}`);
    },
  });

  function handleCreate() {
    if (!name.trim()) {
      setFormError("Document name is required.");
      return;
    }
    if (!typeId) {
      setFormError("Select a document type.");
      return;
    }
    setFormError(null);
    create();
  }

  const displayError = formError ?? saveError?.message ?? null;

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Link href="/sop-tracker/documents" className="hover:text-foreground">
            Documents
          </Link>
          <ChevronRight className="size-3" />
          <span className="text-foreground font-medium">New SOP</span>
        </div>
      </div>

      <div className="flex-1 overflow-auto px-4 py-6 sm:px-6">
        <div className="max-w-xl">
          <h1 className="text-xl font-bold text-foreground">New SOP</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Create the document, then author its first version from the document page.
          </p>

          <div className="mt-6 space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Document name <span className="text-destructive">*</span>
              </label>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Vermin Control"
                disabled={submitting}
                autoFocus
              />
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Type <span className="text-destructive">*</span>
              </label>
              <select
                value={typeId}
                onChange={(e) => setTypeId(e.target.value)}
                disabled={submitting || types.length === 0}
                className="w-full h-9 rounded-md border border-input bg-background px-3 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50"
              >
                <option value="">— Select type —</option>
                {types.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name} ({t.code_prefix})
                  </option>
                ))}
              </select>
              {typesError && (
                <p className="text-xs text-destructive">
                  Could not load document types. You may need configuration access to create an SOP.
                </p>
              )}
            </div>

            <div className="space-y-1.5">
              <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Document owner
              </label>
              <div className="flex h-9 items-center rounded-md border border-input bg-muted/40 px-3 text-sm text-muted-foreground">
                {ownerLabel}
              </div>
              <p className="text-[11px] text-muted-foreground">
                Automatically set to you; can be reassigned later.
              </p>
            </div>

            {isSopAdmin && (
              <div className="space-y-1.5">
                <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Display order
                </label>
                <Input
                  type="number"
                  value={sequence}
                  onChange={(e) => setSequence(e.target.value)}
                  placeholder="0"
                  disabled={submitting}
                />
                <p className="text-[11px] text-muted-foreground">
                  SOP administrators only. Lower numbers show first within this document&apos;s type column.
                </p>
              </div>
            )}

            {displayError && <p className="text-sm text-destructive">{displayError}</p>}

            <div className="flex justify-end gap-2 pt-1">
              <Button
                variant="outline"
                size="sm"
                onClick={() => router.push("/sop-tracker/documents")}
                disabled={submitting}
              >
                Cancel
              </Button>
              <Button size="sm" onClick={handleCreate} disabled={submitting}>
                {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
                Create document
              </Button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
