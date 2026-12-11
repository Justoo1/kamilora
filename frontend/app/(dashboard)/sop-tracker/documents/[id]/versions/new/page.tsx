"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { AlertCircle, ChevronRight, Loader2 } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { ProcedureManager } from "@/components/sop-tracker/ProcedureManager";
import { VersionAttachments } from "@/components/sop-tracker/VersionAttachments";
import { VersionStepIndicator } from "@/components/sop-tracker/VersionStepIndicator";
import { isRichTextEmpty } from "@/lib/rich-text";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  createVersion,
  getDocument,
  getDocumentVersions,
  getVersion,
  type VersionCreateInput,
} from "@/lib/sop-tracker";

// ── Section config ────────────────────────────────────────────────────────────

type SectionKey = keyof Omit<VersionCreateInput, "reason_for_change">;

// Step 1: Scope & Safety
const STEP1_SECTIONS: { key: SectionKey; label: string; required?: boolean }[] = [
  { key: "content", label: "Purpose & Scope", required: true },
  { key: "definitions", label: "Definitions" },
  { key: "safety", label: "Safety" },
];

// Step 2: Materials & Refs
const STEP2_SECTIONS: { key: SectionKey; label: string }[] = [
  { key: "equipment_and_materials", label: "Equipment & Materials" },
  { key: "references", label: "References" },
  { key: "attachments_appendices", label: "Attachments & Appendices" },
];

type SectionState = Record<SectionKey, string>;

const EMPTY_SECTIONS: SectionState = {
  content: "",
  definitions: "<p>N/A</p>",
  safety: "<p>N/A</p>",
  equipment_and_materials: "<p>N/A</p>",
  references: "<p>N/A</p>",
  attachments_appendices: "<p>N/A</p>",
};

function coerce(html: string): string {
  return isRichTextEmpty(html) ? "<p>N/A</p>" : html;
}

// ── Page wrapper ──────────────────────────────────────────────────────────────

export default function NewRevisionPage() {
  return (
    <PermissionGate appId="sop_tracker" action="submit" fallback={<AccessDenied />}>
      <NewRevisionWizard />
    </PermissionGate>
  );
}

// ── Wizard ────────────────────────────────────────────────────────────────────

function NewRevisionWizard() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [draftId, setDraftId] = useState<string | null>(null);

  // All content state lives here so navigation between steps never loses data.
  const [sections, setSections] = useState<SectionState>(EMPTY_SECTIONS);
  const [reason, setReason] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  // ── data loading ────────────────────────────────────────────────────────────

  const { data: doc, isLoading: docLoading, error: docError } = useQuery({
    queryKey: queryKeys.sopTracker.documents.detail(id),
    queryFn: () => getDocument(id),
    staleTime: 0,
  });

  const { data: versionPage, isLoading: versionsLoading } = useQuery({
    queryKey: queryKeys.sopTracker.documents.versions(id),
    queryFn: () => getDocumentVersions(id),
    staleTime: 0,
  });

  const latestVersionId = useMemo(() => {
    const items = versionPage?.items ?? [];
    if (items.length === 0) return null;
    return [...items].sort(
      (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    )[0].id;
  }, [versionPage]);

  // "Reason for change" only makes sense when revising something that already
  // exists — the document's very first version has nothing to explain a change
  // from.
  const isRevision = !!latestVersionId;

  const { data: previous } = useQuery({
    queryKey: queryKeys.sopTracker.versions.detail(latestVersionId ?? ""),
    queryFn: () => getVersion(latestVersionId!),
    enabled: !!latestVersionId,
    staleTime: 0,
  });

  // Pre-fill from previous version once, keyed on the version ID (a stable
  // primitive) rather than the object reference which can change on re-renders.
  const prefilledRef = useRef(false);
  useEffect(() => {
    if (!previous || prefilledRef.current) return;
    prefilledRef.current = true;
    setSections({
      content: previous.content ?? "",
      definitions: previous.definitions ?? "",
      safety: previous.safety ?? "",
      equipment_and_materials: previous.equipment_and_materials ?? "",
      references: previous.references ?? "",
      attachments_appendices: previous.attachments_appendices ?? "",
    });
    // The reason is NOT carried over: it explains this revision, and the
    // previous one's ("Original" for Rev 1) would satisfy the required check
    // without the author saying anything about this change.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previous?.id]);

  // ── step navigation ─────────────────────────────────────────────────────────

  function handleStep1Next() {
    const errors: FieldErrors = {};
    if (isRevision && !reason.trim()) errors.reason_for_change = "Reason for Change is required.";
    if (isRichTextEmpty(sections.content)) errors.content = "Purpose & Scope is required.";
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;
    setFormError(null);
    setStep(2);
  }

  async function handleStep2Next() {
    // Create the draft now — step 3 (ProcedureManager) needs a version ID.
    setFormError(null);
    setFieldErrors({});
    setSubmitting(true);
    const payload: VersionCreateInput = {
      content: coerce(sections.content),
      definitions: coerce(sections.definitions),
      safety: coerce(sections.safety),
      equipment_and_materials: coerce(sections.equipment_and_materials),
      references: coerce(sections.references),
      attachments_appendices: coerce(sections.attachments_appendices),
      reason_for_change: reason.trim() || undefined,
    };
    try {
      const newVersion = await createVersion(id, payload);
      setDraftId(newVersion.id);
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documents.detail(id) });
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documents.versions(id) });
      setStep(3);
    } catch (err) {
      const fields = fieldErrorsFrom(err);
      setFieldErrors(fields);
      // Both step-1 fields: send the author back to where the message shows.
      if (fields.reason_for_change || fields.content) setStep(1);
      setFormError(formErrorFrom(err, "Failed to create draft."));
    } finally {
      setSubmitting(false);
    }
  }

  function handleFinish() {
    router.push(`/sop-tracker/documents/${id}`);
  }

  // ── loading / error guards ──────────────────────────────────────────────────

  const loading = docLoading || versionsLoading;
  const loadError = docError?.message ?? null;

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (loadError || !doc) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">{loadError ?? "Document not found"}</p>
        <Button variant="outline" onClick={() => router.push("/sop-tracker/documents")}>
          Back to Documents
        </Button>
      </div>
    );
  }

  if (!doc.can_modify && !draftId) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3 px-6 text-center">
        <AlertCircle className="size-8 text-amber-500/70" />
        <p className="text-sm font-medium text-foreground">A version is already in progress</p>
        <p className="text-xs text-muted-foreground max-w-sm">
          This SOP has a draft or in-queue version. It must be approved or rejected before a
          new revision can be started.
        </p>
        <Button variant="outline" onClick={() => router.push(`/sop-tracker/documents/${id}`)}>
          Back to document
        </Button>
      </div>
    );
  }

  // ── render ──────────────────────────────────────────────────────────────────

  return (
    <div className="flex flex-col h-full">
      {/* Breadcrumb */}
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
          <Link href="/sop-tracker/documents" className="hover:text-foreground shrink-0">
            Documents
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <Link href={`/sop-tracker/documents/${id}`} className="hover:text-foreground truncate">
            {doc.name}
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <span className="text-foreground font-medium shrink-0">New revision</span>
        </div>
      </div>

      {/* Scrollable body */}
      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        <div className="max-w-4xl space-y-5">

          {/* Header row */}
          <div className="flex items-start justify-between gap-4">
            <div>
              <h1 className="text-xl font-bold text-foreground mb-0.5">New revision</h1>
              <p className="text-xs text-muted-foreground">
                <span className="font-mono">{doc.code}</span> · {doc.name}
                {previous && step === 1 ? " — prefilled from the current version" : ""}
              </p>
            </div>
            <VersionStepIndicator step={step} />
          </div>

          {/* ── Step 1: Reason for change (revisions only), Purpose & Scope, Definitions, Safety ─── */}
          {step === 1 && (
            <>
              {isRevision && (
                <div className="space-y-1.5">
                  <label
                    htmlFor="reason-for-change"
                    className="text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                  >
                    Reason for change<span className="text-destructive"> *</span>
                  </label>
                  <textarea
                    id="reason-for-change"
                    value={reason}
                    onChange={(e) => {
                      setReason(e.target.value);
                      setFieldErrors((prev) => clearField(prev, "reason_for_change"));
                    }}
                    disabled={submitting}
                    rows={2}
                    placeholder="e.g. Biennial review, no changes"
                    aria-invalid={!!fieldErrors.reason_for_change}
                    className={cn(
                      "w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring disabled:opacity-50 resize-none",
                      fieldErrors.reason_for_change ? "border-destructive" : "border-input",
                    )}
                  />
                  {fieldErrors.reason_for_change && (
                    <p className="text-xs text-destructive">{fieldErrors.reason_for_change}</p>
                  )}
                </div>
              )}

              {STEP1_SECTIONS.map((s) => (
                <div key={s.key} className="space-y-1.5">
                  <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    {s.label}
                    {s.required && <span className="text-destructive"> *</span>}
                  </label>
                  <RichTextEditor
                    value={sections[s.key]}
                    onChange={(html) => {
                      setSections((prev) => ({ ...prev, [s.key]: html }));
                      setFieldErrors((prev) => clearField(prev, s.key));
                    }}
                    disabled={submitting}
                    minHeightClass="min-h-[6rem]"
                    placeholder={s.required ? "Describe the purpose and scope…" : "Optional"}
                  />
                  {fieldErrors[s.key] && (
                    <p className="text-xs text-destructive">{fieldErrors[s.key]}</p>
                  )}
                </div>
              ))}

              {formError && <p className="text-sm text-destructive">{formError}</p>}

              <div className="flex justify-end gap-2 sticky bottom-0 bg-background/80 backdrop-blur py-3 -mx-4 px-4 sm:-mx-6 sm:px-6 border-t border-border">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => router.push(`/sop-tracker/documents/${id}`)}
                >
                  Cancel
                </Button>
                <Button size="sm" onClick={handleStep1Next}>
                  Next
                  <ChevronRight className="size-3.5 ml-1" />
                </Button>
              </div>
            </>
          )}

          {/* ── Step 2: Equipment, References, Attachments ────────────────── */}
          {step === 2 && (
            <>
              {STEP2_SECTIONS.map((s) => (
                <div key={s.key} className="space-y-1.5">
                  <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    {s.label}
                  </label>
                  <RichTextEditor
                    value={sections[s.key]}
                    onChange={(html) => setSections((prev) => ({ ...prev, [s.key]: html }))}
                    disabled={submitting}
                    minHeightClass="min-h-[6rem]"
                    placeholder="Optional"
                  />
                </div>
              ))}

              <p className="text-xs text-muted-foreground">
                You can attach the files themselves in the next step.
              </p>

              {formError && <p className="text-sm text-destructive">{formError}</p>}

              <div className="flex justify-between gap-2 sticky bottom-0 bg-background/80 backdrop-blur py-3 -mx-4 px-4 sm:-mx-6 sm:px-6 border-t border-border">
                <Button variant="outline" size="sm" onClick={() => setStep(1)} disabled={submitting}>
                  ← Back
                </Button>
                <Button size="sm" onClick={handleStep2Next} disabled={submitting}>
                  {submitting && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
                  Next
                  <ChevronRight className="size-3.5 ml-1" />
                </Button>
              </div>
            </>
          )}

          {/* ── Step 3: Attached files + Procedures ───────────────────────── */}
          {/* Files need the draft to exist, which step 2 just created. */}
          {step === 3 && draftId && (
            <>
              <div className="rounded-xl border border-border bg-card">
                <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Attached files
                  </h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    {isRevision
                      ? "The previous revision's files are already here. Remove any that no longer apply and attach new ones."
                      : "The forms, checklists or templates listed under Attachments & Appendices."}
                  </p>
                </div>
                <div className="px-4 py-3">
                  <VersionAttachments key={draftId} versionId={draftId} documentId={id} editable />
                </div>
              </div>

              <div className="rounded-xl border border-border bg-card">
                <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Procedures
                  </h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Add numbered steps and sub-steps for this SOP. You can also edit these later.
                  </p>
                </div>
                <div className="px-4 py-3">
                  <ProcedureManager key={draftId} versionId={draftId} editable />
                </div>
              </div>

              <div className="flex justify-between gap-2 sticky bottom-0 bg-background/80 backdrop-blur py-3 -mx-4 px-4 sm:-mx-6 sm:px-6 border-t border-border">
                <div />
                <Button size="sm" onClick={handleFinish}>
                  Finish
                </Button>
              </div>
            </>
          )}

        </div>
      </div>
    </div>
  );
}
