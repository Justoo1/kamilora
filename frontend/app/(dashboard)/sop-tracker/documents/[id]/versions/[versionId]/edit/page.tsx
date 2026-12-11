"use client";

import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import {
  AlertCircle,
  ChevronRight,
  FilePen,
  ListTree,
  Loader2,
  Save,
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";

import { PermissionGate } from "@/components/shared/PermissionGate";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { useAuth } from "@/context/auth-context";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { RichTextEditor } from "@/components/shared/RichTextEditor";
import { ProcedureManager } from "@/components/sop-tracker/ProcedureManager";
import { VersionAttachments } from "@/components/sop-tracker/VersionAttachments";
import { VersionStepIndicator } from "@/components/sop-tracker/VersionStepIndicator";
import { isRichTextEmpty, richTextToPlain } from "@/lib/rich-text";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import {
  enterEditMode,
  exitEditMode,
  getDocument,
  getVersion,
  updateVersionContent,
  type VersionUpdateInput,
} from "@/lib/sop-tracker";

// ── Section config ────────────────────────────────────────────────────────────

type SectionKey = keyof Omit<VersionUpdateInput, "reason_for_change">;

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

function coerce(html: string): string {
  return isRichTextEmpty(html) ? "<p>N/A</p>" : html;
}

// ── Page wrapper ──────────────────────────────────────────────────────────────

export default function EditVersionPage() {
  return (
    <PermissionGate appId="sop_tracker" action="submit" fallback={<AccessDenied />}>
      <EditVersionForm />
    </PermissionGate>
  );
}

// ── Edit form ────────────────────────────────────────────────────────────────

function EditVersionForm() {
  const { id: docId, versionId } = useParams<{ id: string; versionId: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const { state: auth } = useAuth();
  const me = auth.status === "authenticated" ? auth.user.id : null;
  // Same rule as the document page: services/versions.py writes are scoped to
  // the version's OWNER or a SOP administrator (`delete`, which
  // useAppPermissions also reports for a platform admin). `submit` gets you to
  // this page; it is not what lets you save.
  const isSopAdmin = useAppPermissions("sop_tracker").has("delete");

  type SectionState = Record<SectionKey, string>;
  const [sections, setSections] = useState<SectionState>({
    content: "",
    definitions: "",
    safety: "",
    equipment_and_materials: "",
    references: "",
    attachments_appendices: "",
  });
  const [reason, setReason] = useState("");

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [saved, setSaved] = useState(false);
  const [enteringEdit, setEnteringEdit] = useState(false);

  const sectionsInitialized = useRef(false);
  const autoEnteredRef = useRef(false);

  const { data: doc, isLoading: docLoading, error: docError } = useQuery({
    queryKey: queryKeys.sopTracker.documents.detail(docId),
    queryFn: () => getDocument(docId),
    staleTime: 0,
  });

  const { data: version, isLoading: versionLoading, error: versionError } = useQuery({
    queryKey: queryKeys.sopTracker.versions.detail(versionId),
    queryFn: () => getVersion(versionId),
    staleTime: 0,
    refetchOnWindowFocus: false,
  });

  const loading = docLoading || versionLoading;
  const loadError = docError?.message ?? versionError?.message ?? null;

  // Whether this caller may write to THIS revision (see isSopAdmin above).
  const mayWrite = !!version && !!me && (version.owner_id === me || isSopAdmin);

  useEffect(() => {
    if (!version || sectionsInitialized.current) return;
    sectionsInitialized.current = true;
    setSections({
      content: version.content ?? "",
      definitions: version.definitions ?? "",
      safety: version.safety ?? "",
      equipment_and_materials: version.equipment_and_materials ?? "",
      references: version.references ?? "",
      attachments_appendices: version.attachments_appendices ?? "",
    });
    setReason(richTextToPlain(version.reason_for_change));
  }, [version]);

  useEffect(() => {
    if (!version || enteringEdit || autoEnteredRef.current) return;
    if (!mayWrite) return; // a 403 we would only swallow
    if (version.can_edit) return;
    // Mirrors _EDIT_ENTERABLE_STATES on the backend. Approved is deliberately
    // absent: the signed record is not reopened, a new revision replaces it.
    const enterable = ["draft", "rejected"].includes(version.state);
    if (!enterable) return;
    autoEnteredRef.current = true;
    setEnteringEdit(true);
    enterEditMode(versionId)
      .then((updated) => qc.setQueryData(queryKeys.sopTracker.versions.detail(versionId), updated))
      .catch(() => {/* non-fatal */})
      .finally(() => setEnteringEdit(false));
  }, [version, versionId, enteringEdit, mayWrite, qc]);

  // ── helpers ───────────────────────────────────────────────────────────────

  function buildPayload(): VersionUpdateInput {
    return {
      content: coerce(sections.content),
      definitions: coerce(sections.definitions),
      safety: coerce(sections.safety),
      equipment_and_materials: coerce(sections.equipment_and_materials),
      references: coerce(sections.references),
      attachments_appendices: coerce(sections.attachments_appendices),
      reason_for_change: reason.trim() || undefined,
    };
  }

  async function saveContent(): Promise<boolean> {
    if (!version?.can_edit) return true;
    if (isRichTextEmpty(sections.content)) {
      setSaveError("Purpose & Scope is required.");
      return false;
    }
    // A revision (anything after the first version) must say why it exists;
    // the server refuses to clear it too.
    if (version.rev_number > 0 && !reason.trim()) {
      setFieldErrors({ reason_for_change: "Reason for Change is required." });
      return false;
    }
    setSaving(true);
    setSaveError(null);
    setFieldErrors({});
    setSaved(false);
    try {
      const updated = await updateVersionContent(versionId, buildPayload());
      qc.setQueryData(queryKeys.sopTracker.versions.detail(versionId), updated);
      setSaved(true);
      return true;
    } catch (err) {
      setFieldErrors(fieldErrorsFrom(err));
      setSaveError(formErrorFrom(err, "Save failed"));
      return false;
    } finally {
      setSaving(false);
    }
  }

  // ── step navigation ───────────────────────────────────────────────────────

  function handleStep1Next() {
    if (isRichTextEmpty(sections.content)) {
      setSaveError("Purpose & Scope is required.");
      return;
    }
    setSaveError(null);
    setStep(2);
  }

  async function handleStep2Next() {
    const ok = await saveContent();
    if (ok) setStep(3);
  }

  async function handleDone() {
    // Only meaningful (and only accepted by the backend) when the version is
    // actually in "edit" state, i.e. enterEditMode ran earlier in this session.
    // A plain draft has can_edit=true too but was never put into edit mode, so
    // exitEditMode would always 409 for it.
    if (version?.state === "edit") {
      try { await exitEditMode(versionId); } catch { /* non-fatal */ }
    }
    router.push(`/sop-tracker/documents/${docId}`);
  }

  // ── loading / error states ────────────────────────────────────────────────

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (loadError || !doc || !version) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">{loadError ?? "Version not found"}</p>
        <Button variant="outline" onClick={() => router.push(`/sop-tracker/documents/${docId}`)}>
          Back to document
        </Button>
      </div>
    );
  }

  // `can_edit` is a column on the row — it says the revision is unfrozen, not
  // that THIS caller may write to it. Without mayWrite the form renders fully
  // editable for a non-owner, who types out a whole revision and is refused at
  // Save with "Only the version owner or an admin may edit it".
  const isEditable = version.can_edit && mayWrite && !enteringEdit;

  // ── render ────────────────────────────────────────────────────────────────

  return (
    <div className="flex flex-col h-full">
      {/* Breadcrumb */}
      <div className="flex items-center px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
          <Link href="/sop-tracker/documents" className="hover:text-foreground shrink-0">
            Documents
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <Link href={`/sop-tracker/documents/${docId}`} className="hover:text-foreground truncate">
            {doc.name}
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <span className="text-foreground font-medium shrink-0">Edit revision</span>
        </div>
      </div>

      {/* Scrollable content */}
      <div className="flex-1 overflow-auto px-4 py-5 sm:px-6">
        <div className="max-w-4xl space-y-6">

          {/* Page header */}
          <div className="flex items-start justify-between gap-4">
            <div>
              <div className="flex items-center gap-2 mb-0.5">
                <h1 className="text-xl font-bold text-foreground">Edit revision</h1>
                {enteringEdit && (
                  <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Loader2 className="size-3.5 animate-spin" />
                    Entering edit mode…
                  </span>
                )}
                {isEditable && (
                  <span className="inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-400 border border-sky-500/20">
                    <FilePen className="size-2.5" />
                    Editing
                  </span>
                )}
              </div>
              <p className="text-xs text-muted-foreground">
                <span className="font-mono">{version.code}</span> · {doc.name}
                {!isEditable && !enteringEdit && (
                  <span className="ml-2 text-amber-600 dark:text-amber-400">
                    {/* State first: on a frozen revision nobody may edit,
                        the author included, so say that rather than blaming
                        ownership. */}
                    {!version.can_edit
                      ? "— content sections are read-only in this state"
                      : "— read-only: only this revision's author may edit it. Ask them, or an SOP administrator, to hand it over."}
                  </span>
                )}
              </p>
            </div>
            <VersionStepIndicator step={step} />
          </div>

          {/* ── Step 1: Purpose & Scope, Definitions, Safety ─────────────── */}
          {step === 1 && (
            <>
              {STEP1_SECTIONS.map((s) => (
                <div key={s.key} className="space-y-1.5">
                  <label className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    {s.label}
                    {s.required && <span className="text-destructive"> *</span>}
                  </label>
                  <RichTextEditor
                    value={sections[s.key]}
                    onChange={(html) => setSections((prev) => ({ ...prev, [s.key]: html }))}
                    disabled={!isEditable || saving}
                    minHeightClass="min-h-[6rem]"
                    placeholder={s.required ? "Describe the purpose and scope…" : "Optional"}
                  />
                </div>
              ))}

              {saveError && <p className="text-sm text-destructive">{saveError}</p>}

              <div className="h-2" />
            </>
          )}

          {/* ── Step 2: Equipment, References, Attachments, Reason ───────── */}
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
                    disabled={!isEditable || saving}
                    minHeightClass="min-h-[6rem]"
                    placeholder="Optional"
                  />
                </div>
              ))}

              <div className="space-y-1.5">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Attached files
                </p>
                <VersionAttachments
                  versionId={versionId}
                  documentId={docId}
                  editable={isEditable}
                  readOnlyNote={
                    !version.can_edit
                      ? "Files are read-only in this state."
                      : "Only this revision's author or an SOP administrator can change its files."
                  }
                />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="reason-for-change"
                  className="text-xs font-semibold uppercase tracking-wide text-muted-foreground"
                >
                  Reason for change
                  {version.rev_number > 0 && <span className="text-destructive"> *</span>}
                </label>
                <textarea
                  id="reason-for-change"
                  value={reason}
                  onChange={(e) => {
                    setReason(e.target.value);
                    setFieldErrors((prev) => clearField(prev, "reason_for_change"));
                  }}
                  disabled={!isEditable || saving}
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

              {saveError && <p className="text-sm text-destructive">{saveError}</p>}
              {saved && !saveError && (
                <p className="text-sm text-emerald-600 dark:text-emerald-400">Changes saved.</p>
              )}

              <div className="h-2" />
            </>
          )}

          {/* ── Step 3: Procedures ───────────────────────────────────────── */}
          {step === 3 && (
            <div className="rounded-xl border border-border bg-card">
              <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30 flex items-center justify-between">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
                  <ListTree className="size-3.5" />
                  Procedures
                </h3>
                {isEditable && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-400">
                    Editable
                  </span>
                )}
              </div>
              <div className="px-4 py-3">
                <ProcedureManager key={versionId} versionId={versionId} editable={isEditable} />
              </div>
            </div>
          )}

          <div className="h-4" />
        </div>
      </div>

      {/* Sticky action bar */}
      <div className="shrink-0 flex items-center justify-between gap-2 px-4 py-3 sm:px-6 border-t border-border bg-background/80 backdrop-blur">
        {/* left */}
        <div>
          {step === 1 && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => router.push(`/sop-tracker/documents/${docId}`)}
              disabled={saving}
            >
              Cancel
            </Button>
          )}
          {(step === 2 || step === 3) && (
            <Button variant="outline" size="sm" onClick={() => setStep((step - 1) as 1 | 2)} disabled={saving}>
              ← Back
            </Button>
          )}
        </div>

        {/* right */}
        <div className="flex items-center gap-2">
          {step === 1 && isEditable && (
            <Button variant="outline" size="sm" onClick={() => saveContent()} disabled={saving}>
              {saving ? <Loader2 className="size-3.5 mr-1.5 animate-spin" /> : <Save className="size-3.5 mr-1.5" />}
              Save
            </Button>
          )}
          {step === 1 && (
            <Button size="sm" onClick={handleStep1Next} disabled={saving}>
              Next
              <ChevronRight className="size-3.5 ml-1" />
            </Button>
          )}
          {step === 2 && isEditable && (
            <Button variant="outline" size="sm" onClick={() => saveContent()} disabled={saving}>
              {saving ? <Loader2 className="size-3.5 mr-1.5 animate-spin" /> : <Save className="size-3.5 mr-1.5" />}
              Save
            </Button>
          )}
          {step === 2 && (
            <Button size="sm" onClick={handleStep2Next} disabled={saving}>
              {saving && <Loader2 className="size-3.5 mr-1.5 animate-spin" />}
              {isEditable ? "Save & continue" : "Next"}
              <ChevronRight className="size-3.5 ml-1" />
            </Button>
          )}
          {step === 3 && (
            <Button size="sm" onClick={handleDone} disabled={saving}>
              Done editing
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
