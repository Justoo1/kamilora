"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import {
  AlertCircle,
  Archive,
  ArchiveRestore,
  Calendar,
  Check,
  ChevronRight,
  ChevronDown,
  ExternalLink,
  FilePen,
  FilePlus2,
  FileText,
  GitCompare,
  ListTree,
  Paperclip,
  Loader2,
  Pencil,
  Printer,
  RotateCcw,
  Send,
  ShieldCheck,
  User as UserIcon,
  UserCog,
  Users,
  X,
} from "lucide-react";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { queryKeys } from "@/lib/query-keys";

import { cn } from "@/lib/utils";
import { ApiError } from "@/lib/api-client";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/shared/Modal";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { RecordPager } from "@/components/shared/RecordPager";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { DiffView } from "@/components/sop-tracker/DiffView";
import { RichTextView } from "@/components/shared/RichTextView";
import { isRichTextEmpty, richTextToPlain } from "@/lib/rich-text";
import { SignAndPinModal } from "@/components/sop-tracker/SignAndPinModal";
import { RejectModal } from "@/components/sop-tracker/RejectModal";
import { ArchiveHistoryTab } from "@/components/sop-tracker/ArchiveHistoryTab";
import { ProcedureManager } from "@/components/sop-tracker/ProcedureManager";
import { VersionAttachments } from "@/components/sop-tracker/VersionAttachments";
import { ExternalReadersSection } from "@/components/sop-tracker/ExternalReadersSection";
import { SopPrintView } from "@/components/sop-tracker/SopPrintView";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { dateIsoInZone } from "@/lib/format";
import { useAppPermissions } from "@/lib/use-app-permissions";
import {
  approveUnarchiveDocument,
  approveVersion,
  ownerSignVersion,
  archiveDocument,
  enterEditMode,
  exitEditMode,
  fetchSopVersionPdf,
  getDocument,
  getDocumentReadStatus,
  getDocumentVersions,
  getUser,
  getVersion,
  getVersionProcedures,
  listAllUsers,
  markReadingViewed,
  readStatusLabel,
  rejectUnarchiveDocument,
  rejectVersion,
  requestUnarchiveDocument,
  resetDocumentRevisionCount,
  resubmitVersion,
  reviewVersion,
  SOP_DOCUMENT_PAGER_SCOPE,
  submitVersion,
  updateDocument,
  updateVersionEffectiveDate,
  updateVersionDocumentOwner,
  updateVersionOwner,
  userListErrorMessage,
  versionStateLabel,
  type DocumentReadStatusItem,
  type DocumentResponse,
  type ReadStatus,
  type VersionListItem,
  type VersionResponse,
  type VersionState,
} from "@/lib/sop-tracker";

// ── Page ──────────────────────────────────────────────────────────────────────

export default function SopDocumentDetailPage() {
  return (
    <PermissionGate appId="sop_tracker" action={["read", "read_external", "read_internal_only"]} fallback={<AccessDenied />}>
      <SopDocumentDetail />
    </PermissionGate>
  );
}

type Tab = "details" | "history" | "archive_history" | "readers" | "external";

const STATE_PILL: Record<VersionState, string> = {
  approved: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  awaiting_owner: "bg-sky-500/10 text-sky-700 dark:text-sky-400",
  in_review: "bg-violet-500/10 text-violet-700 dark:text-violet-400",
  inqueue: "bg-amber-500/10 text-amber-700 dark:text-amber-400",
  draft: "bg-muted text-muted-foreground",
  rejected: "bg-destructive/10 text-destructive",
  edit: "bg-sky-500/10 text-sky-700 dark:text-sky-400",
};

function StatePill({ state }: { state: VersionState }) {
  return (
    <span
      className={cn(
        "inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full",
        STATE_PILL[state] ?? "bg-muted text-muted-foreground",
      )}
    >
      {versionStateLabel(state)}
    </span>
  );
}

function latestByCreated(versions: VersionListItem[]): VersionListItem | null {
  if (versions.length === 0) return null;
  return [...versions].sort(
    (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
  )[0];
}

function pickDisplayVersion(versions: VersionListItem[]): VersionListItem | null {
  const now = Date.now();
  const effective = versions
    .filter(
      (v) => v.state === "approved" && !!v.date_effective && new Date(v.date_effective).getTime() <= now,
    )
    .sort((a, b) => b.rev_number - a.rev_number);
  if (effective.length > 0) return effective[0];
  // No version has taken effect yet (e.g. a brand-new document's first
  // approval, still in its own grace period) — nothing earlier to fall back
  // to, so surface the pending one.
  const approved = versions
    .filter((v) => v.state === "approved")
    .sort((a, b) => b.rev_number - a.rev_number);
  if (approved.length > 0) return approved[0];
  return latestByCreated(versions);
}

type ActionModal = "submit" | "owner-sign" | "review" | "approve" | "reject" | null;

function SopDocumentDetail() {
  const { formatDate } = useSettings();
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const readingId = searchParams.get("readingId");
  const qc = useQueryClient();
  const { state: auth } = useAuth();

  // Arriving here via a reading's "View Document" action records that the
  // reader actually opened the document — this is what unlocks Mark read & Sign
  // back on the My Readings list.
  const viewedReadingRef = useRef<string | null>(null);
  useEffect(() => {
    if (!readingId || viewedReadingRef.current === readingId) return;
    viewedReadingRef.current = readingId;
    markReadingViewed(readingId)
      .then(() => qc.invalidateQueries({ queryKey: queryKeys.sopTracker.readings.all() }))
      .catch(() => {});
  }, [readingId, qc]);
  const me = auth.status === "authenticated" ? auth.user.id : null;
  // One app now — `versionPerms` and `documentPerms` are the same permission
  // set, kept as two names so the call sites still read as what they gate.
  const versionPerms = useAppPermissions("sop_tracker");
  const documentPerms = versionPerms;

  const [tab, setTab] = useState<Tab>("details");
  const [actionModal, setActionModal] = useState<ActionModal>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [resubmitting, setResubmitting] = useState(false);
  const [transitioning, setTransitioning] = useState(false);
  const [isArchiving, setIsArchiving] = useState(false);
  const [docActionModal, setDocActionModal] = useState<
    "archive" | "request_unarchive" | "reject_unarchive" | null
  >(null);
  const [showResetRevisionModal, setShowResetRevisionModal] = useState(false);
  const [resettingRevision, setResettingRevision] = useState(false);
  const [resetRevisionError, setResetRevisionError] = useState<string | null>(null);

  const docPrintRef = useRef<HTMLDivElement>(null);
  const [docPdfLoading, setDocPdfLoading] = useState(false);
  // `displayVersionId` is declared further down this component — fine, since
  // this is only invoked later from a button click, by which point it's populated.
  const handleDocPrint = async () => {
    if (!displayVersionId || docPdfLoading) return;
    setDocPdfLoading(true);
    try {
      const blob = await fetchSopVersionPdf(displayVersionId);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setDocPdfLoading(false);
    }
  };

  const isAdmin = auth.status === "authenticated" && auth.user.is_admin;
  const canResetRevisionCount = isAdmin || documentPerms.canDelete;

  const [isEditingName, setIsEditingName] = useState(false);
  const [nameInput, setNameInput] = useState("");
  const [isSavingName, setIsSavingName] = useState(false);

  const [isEditingOwner, setIsEditingOwner] = useState(false);
  const [isSavingOwner, setIsSavingOwner] = useState(false);

  const [isEditingSequence, setIsEditingSequence] = useState(false);
  const [sequenceInput, setSequenceInput] = useState("");
  const [isSavingSequence, setIsSavingSequence] = useState(false);

  // Owner name resolution (best-effort, local cache)
  const [ownerNames, setOwnerNames] = useState<Record<string, string>>({});
  const resolveOwner = useCallback((userId: string | null | undefined) => {
    if (!userId) return;
    setOwnerNames((prev) => {
      if (prev[userId]) return prev;
      getUser(userId)
        .then((u) => setOwnerNames((p) => ({ ...p, [userId]: u.full_name || u.email })))
        .catch(() => {/* best effort */});
      return prev;
    });
  }, []);

  // ── Queries ───────────────────────────────────────────────────────────────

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

  const versions = versionPage?.items ?? [];
  const displayVersionItem = pickDisplayVersion(versions);
  const latestVersionItem = latestByCreated(versions);
  const displayVersionId = displayVersionItem?.id ?? null;
  const latestVersionId = latestVersionItem?.id ?? null;

  const { data: displayVersion = null } = useQuery({
    queryKey: queryKeys.sopTracker.versions.detail(displayVersionId ?? ""),
    queryFn: () => getVersion(displayVersionId!),
    enabled: !!displayVersionId,
    staleTime: 0,
  });

  const { data: latestVersionQueryData = null } = useQuery({
    queryKey: queryKeys.sopTracker.versions.detail(latestVersionId ?? ""),
    queryFn: () => getVersion(latestVersionId!),
    enabled: !!latestVersionId && latestVersionId !== displayVersionId,
    staleTime: 0,
  });

  const latestVersion: VersionResponse | null =
    latestVersionId === displayVersionId ? displayVersion : latestVersionQueryData;

  // Procedures for the print view — fetched once displayVersion is known
  const { data: printProcedures = [] } = useQuery({
    queryKey: queryKeys.sopTracker.versions.procedures(displayVersionId ?? ""),
    queryFn: () => getVersionProcedures(displayVersionId!),
    enabled: !!displayVersionId,
    staleTime: 0,
  });

  // Lazy readers — enabled when the tab is opened
  const { data: readersPage, isLoading: readersLoading, error: readersRawError } = useQuery({
    queryKey: queryKeys.sopTracker.documents.readers(id),
    queryFn: () => getDocumentReadStatus(id),
    enabled: tab === "readers",
    staleTime: 0,
    retry: (failureCount, error) => {
      if (error instanceof ApiError && error.status === 403) return false;
      return failureCount < 2;
    },
  });
  const readers = readersPage?.items ?? null;
  const readersError = readersRawError
    ? (readersRawError instanceof ApiError && readersRawError.status === 403
      ? "You don't have access to this document's reader list. Ask an administrator for SOP reading-management access."
      : readersRawError.message)
    : null;

  // Owner user list — enabled only while the owner picker is open
  const { data: ownerUsersPage, error: ownerUsersError } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listAllUsers(),
    enabled: isEditingOwner,
    staleTime: 5 * 60 * 1000,
  });
  const ownerUsers = isEditingOwner
    ? (ownerUsersPage?.filter((u) => u.active) ?? null)
    : null;
  // Without this the picker sits on a spinner forever waiting for a call that
  // already failed — it treated "no data yet" and "request failed" alike.
  const ownerUsersMessage = !isEditingOwner
    ? null
    : (userListErrorMessage(ownerUsersError) ??
      (ownerUsers !== null && ownerUsers.length === 0
        ? "No users available."
        : null));

  // Resolve document owner name whenever doc loads
  useEffect(() => {
    if (doc?.owner_id) resolveOwner(doc.owner_id);
  }, [doc?.owner_id, resolveOwner]);

  const loading = docLoading || versionsLoading;
  const error = docError?.message ?? null;

  // ── Helpers ───────────────────────────────────────────────────────────────

  function invalidateDoc() {
    qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documents.detail(id) });
    qc.invalidateQueries({ queryKey: queryKeys.sopTracker.documents.versions(id) });
    if (displayVersionId) {
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.versions.detail(displayVersionId) });
    }
    if (latestVersionId && latestVersionId !== displayVersionId) {
      qc.invalidateQueries({ queryKey: queryKeys.sopTracker.versions.detail(latestVersionId) });
    }
  }

  const isDocOwner = !!doc && doc.owner_id === me;

  const tabs = useMemo(
    () =>
      [
        { id: "details" as const, label: "Details", icon: FileText, show: true },
        {
          // /documents/{id}/read-status is owner-or-manage_readings, so a
          // scoped reader was being shown a tab that could only ever 403.
          id: "readers" as const,
          label: "Readers",
          icon: Users,
          show: isDocOwner || isAdmin || documentPerms.has("manage_readings"),
        },
        {
          id: "external" as const,
          label: "External readers",
          icon: UserIcon,
          show: documentPerms.canUpdate && !doc?.type?.is_internal,
        },
        { id: "history" as const, label: "History", icon: Calendar, show: true },
        {
          // /documents/{id}/archive-history needs broad `read`; the scoped
          // readers hold read_external / read_internal_only instead.
          id: "archive_history" as const,
          label: "Archive History",
          icon: Archive,
          show: documentPerms.canRead,
        },
      ].filter((t) => t.show),
    [documentPerms, doc?.type?.is_internal, isDocOwner, isAdmin],
  );

  // ── Workflow action availability ────────────────────────────────────────────
  // Approval is owner-based: the DOCUMENT owner (or a platform admin) approves/
  // rejects, and may approve a version they authored themselves. Authoring and
  // editing share the `submit` capability (a Version User can author + edit
  // their own drafts).
  const latestState = latestVersion?.state;
  const isMineLatest = !!latestVersion && latestVersion.owner_id === me;
  const canSubmit = latestState === "draft" && isMineLatest && versionPerms.has("submit");
  // Who may WRITE to a version, mirroring services/versions.py
  // `_is_admin_in_sop_tracker` -> rights.is_sop_administrator: the version's own
  // owner, or a SOP administrator. `delete` is the verb only the admin tier
  // holds, and useAppPermissions answers true to every verb for a platform
  // admin, so this one check covers both halves of the backend rule.
  //
  // `submit` is NOT this rule and `update` is not either: every Document User
  // holds both, and gating an edit affordance on them offers the edit form for
  // somebody else's draft — the caller fills the whole revision in and only
  // finds out at Save. Neither is the DOCUMENT owner this rule: owning the
  // document governs approval, not authorship (handing authorship over is what
  // "Update Owner" is for).
  const isSopAdmin = versionPerms.has("delete");
  const canEditVersion = (v: { owner_id: string } | null | undefined) =>
    !!v && !!me && (v.owner_id === me || isSopAdmin);
  // The document's owner signs as author: at submit when the version is
  // their own, otherwise in the step after someone else submits it
  // (owner_sign_version on the backend admits nobody else, not even an admin).
  const isVersionDocOwner =
    !!latestVersion &&
    !!me &&
    (latestVersion.document_owner_id ?? doc?.owner_id) === me;
  const canOwnerSign = latestState === "awaiting_owner" && isVersionDocOwner;
  // Approval belongs to the approve right (SOP Approver; useAppPermissions
  // answers true for a platform admin). Owning the document is not enough,
  // mirroring approve_version on the backend.
  const canApprove = latestState === "inqueue" && versionPerms.has("approve");
  // Rejecting is a decision too, so it takes the same approve right, at any
  // stage after submit; owning the document is not enough (validation TS2-5).
  // The one exception is the person asked to sign as document owner, who may
  // send the version back instead of signing it. Mirrors reject_version.
  const canReject =
    ((latestState === "inqueue" ||
      latestState === "in_review" ||
      latestState === "awaiting_owner") &&
      versionPerms.has("approve")) ||
    canOwnerSign;
  // Reviewer sign-off: pool-based like approve, but NOT owner-gated — any
  // holder of `review` may sign off any version awaiting review, mirroring
  // review_version() on the backend.
  const canReview = latestState === "in_review" && versionPerms.has("review");
  const canResubmit =
    latestState === "rejected" && isMineLatest && versionPerms.has("submit");
  const canNewRevision = !!doc?.can_modify && versionPerms.has("submit");
  // No "Edit" affordance for an approved version: that would mutate a formally
  // approved, signed record in place. "New revision" (above) is the only path
  // to change an approved SOP's content — it creates a fresh SopVersion instead.
  // Exiting edit mode is owner-or-admin, same rule as procedures below.
  const canExitEdit =
    latestState === "edit" &&
    versionPerms.has("submit") &&
    canEditVersion(latestVersion);

  // Unarchiving is a request, not an instant flip: the document owner, an
  // admin, or a SOP Approver decides it — unconditionally, even if they are
  // also the one who filed the request.
  const canDecideUnarchive = isDocOwner || isAdmin || versionPerms.has("approve");
  const canApproveUnarchive = !!doc?.pending_unarchive && canDecideUnarchive;
  const canRejectUnarchive = !!doc?.pending_unarchive && canDecideUnarchive;

  // Procedures editing mirrors the backend's owner-or-admin rule
  // (_require_version_owner_or_admin) — permission alone isn't enough, e.g. a
  // Version User must not see an editable Procedures panel for a draft owned
  // by someone else.
  const proceduresEditable =
    (latestVersion?.state === "draft" || latestVersion?.state === "edit") &&
    versionPerms.has("submit") &&
    canEditVersion(latestVersion);
  const proceduresVersionId = proceduresEditable
    ? latestVersion?.id ?? null
    : displayVersion?.id ?? null;

  // ── Action handlers ────────────────────────────────────────────────────────

  async function handleArchive(reason: string) {
    await archiveDocument(id, reason);
    invalidateDoc();
  }

  async function handleRequestUnarchive(reason: string) {
    await requestUnarchiveDocument(id, reason);
    invalidateDoc();
  }

  async function handleRejectUnarchive(reason: string) {
    await rejectUnarchiveDocument(id, reason);
    invalidateDoc();
  }

  async function handleApproveUnarchive() {
    setIsArchiving(true);
    setActionError(null);
    try {
      await approveUnarchiveDocument(id);
      invalidateDoc();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to approve unarchive.");
    } finally {
      setIsArchiving(false);
    }
  }

  async function handleResetRevisionCount() {
    setResettingRevision(true);
    setResetRevisionError(null);
    try {
      await resetDocumentRevisionCount(id);
      invalidateDoc();
      setShowResetRevisionModal(false);
    } catch (err) {
      setResetRevisionError(
        err instanceof Error ? err.message : "Failed to reset revision count.",
      );
    } finally {
      setResettingRevision(false);
    }
  }

  function startEditingName() {
    setNameInput(doc?.name ?? "");
    setIsEditingName(true);
  }

  async function saveName() {
    const trimmed = nameInput.trim();
    if (!trimmed || trimmed === doc?.name) {
      setIsEditingName(false);
      return;
    }
    setIsSavingName(true);
    try {
      await updateDocument(id, { name: trimmed });
      invalidateDoc();
      setIsEditingName(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to rename document.");
    } finally {
      setIsSavingName(false);
    }
  }

  function startEditingOwner() {
    setIsEditingOwner(true);
  }

  async function saveOwner(newOwnerId: string) {
    if (newOwnerId === doc?.owner_id) {
      setIsEditingOwner(false);
      return;
    }
    setIsSavingOwner(true);
    try {
      await updateDocument(id, { owner_id: newOwnerId });
      invalidateDoc();
      setIsEditingOwner(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to reassign owner.");
    } finally {
      setIsSavingOwner(false);
    }
  }

  function startEditingSequence() {
    setSequenceInput(String(doc?.sequence ?? 0));
    setIsEditingSequence(true);
  }

  async function saveSequence() {
    const trimmed = sequenceInput.trim();
    const parsed = Number(trimmed);
    if (trimmed === "" || Number.isNaN(parsed) || parsed === doc?.sequence) {
      setIsEditingSequence(false);
      return;
    }
    setIsSavingSequence(true);
    try {
      await updateDocument(id, { sequence: parsed });
      invalidateDoc();
      setIsEditingSequence(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to update display order.");
    } finally {
      setIsSavingSequence(false);
    }
  }

  async function runAction(fn: () => Promise<unknown>) {
    setActionError(null);
    try {
      await fn();
      setActionModal(null);
      invalidateDoc();
    } catch (err) {
      // SignAndPinModal handles its own errors; re-throw so it can.
      throw err;
    }
  }

  async function handleResubmit() {
    if (!latestVersion) return;
    setResubmitting(true);
    setActionError(null);
    try {
      await resubmitVersion(latestVersion.id);
      invalidateDoc();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to resubmit.");
    } finally {
      setResubmitting(false);
    }
  }

  async function handleEditToggle(enter: boolean) {
    if (!latestVersion) return;
    setTransitioning(true);
    setActionError(null);
    try {
      await (enter ? enterEditMode : exitEditMode)(latestVersion.id);
      invalidateDoc();
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to change edit mode.",
      );
    } finally {
      setTransitioning(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-full">
        <Loader2 className="size-6 text-muted-foreground animate-spin" />
      </div>
    );
  }

  if (error || !doc) {
    return (
      <div className="flex flex-col items-center justify-center h-full gap-3">
        <AlertCircle className="size-8 text-destructive/60" />
        <p className="text-sm text-muted-foreground">{error ?? "Document not found"}</p>
        <Button variant="outline" onClick={() => router.push("/sop-tracker/documents")}>
          Back to Documents
        </Button>
      </div>
    );
  }

  const showRejectBanner =
    latestState === "rejected" && latestVersion?.reason_for_reject;

  return (
    <div className="flex flex-col h-full overflow-hidden">
      {/* Breadcrumb */}
      <div className="flex items-center justify-between gap-3 px-4 py-2.5 border-b border-border bg-card/50 shrink-0 sm:px-6">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground min-w-0">
          <Link href="/sop-tracker/documents" className="hover:text-foreground shrink-0">
            Documents
          </Link>
          <ChevronRight className="size-3 shrink-0" />
          <span className="text-foreground font-medium truncate" title={doc.name}>{doc.name}</span>
        </div>
        <RecordPager
          scope={SOP_DOCUMENT_PAGER_SCOPE}
          id={id}
          hrefFor={(docId) => `/sop-tracker/documents/${docId}`}
        />
      </div>

      <div className="flex-1 overflow-auto">
        {/* Header */}
        <div className="bg-card border-b border-border px-4 py-5 sm:px-6">
          <div className="flex items-start justify-between gap-4 flex-wrap">
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="font-mono text-xs font-semibold text-primary">{doc.code}</span>
                <span className="text-xs text-muted-foreground">{doc.type?.name}</span>
                <span className="text-xs text-muted-foreground/60">
                  #{String(doc.type_count).padStart(3, "0")}
                </span>
                {latestVersion && <StatePill state={latestVersion.state} />}
                {!doc.active && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-muted text-muted-foreground">
                    Archived
                  </span>
                )}
                {doc.pending_unarchive && (
                  <span
                    className={cn(
                      "text-[10px] font-semibold px-2 py-0.5 rounded-full",
                      STATE_PILL.inqueue,
                    )}
                  >
                    Pending Approval
                  </span>
                )}
              </div>
              {isEditingName ? (
                <div className="mt-2 flex items-center gap-2">
                  <input
                    autoFocus
                    value={nameInput}
                    onChange={(e) => setNameInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") saveName();
                      if (e.key === "Escape") setIsEditingName(false);
                    }}
                    onBlur={saveName}
                    disabled={isSavingName}
                    className="text-xl sm:text-2xl font-bold bg-muted/40 border border-primary/40 rounded px-2 py-0.5 outline-none focus:ring-2 focus:ring-primary/30 w-full max-w-lg"
                  />
                  {isSavingName && <Loader2 className="size-4 animate-spin text-muted-foreground shrink-0" />}
                </div>
              ) : (
                <div className="mt-2 flex items-center gap-2 group/name">
                  <h1 className="text-xl sm:text-2xl font-bold text-foreground leading-tight">
                    {doc.name}
                  </h1>
                  {documentPerms.canUpdate && (
                    <button
                      onClick={startEditingName}
                      className="opacity-0 group-hover/name:opacity-100 transition-opacity text-muted-foreground hover:text-foreground"
                      title="Rename document"
                    >
                      <Pencil className="size-3.5" />
                    </button>
                  )}
                </div>
              )}
              <div className="mt-3 flex items-center gap-4 flex-wrap text-xs text-muted-foreground">
                {isEditingOwner ? (
                  <div className="flex items-center gap-1.5">
                    <UserIcon className="size-3.5 shrink-0" />
                    {ownerUsersMessage ? (
                      <span className="text-xs text-destructive">
                        {ownerUsersMessage}
                        <button
                          onClick={() => setIsEditingOwner(false)}
                          className="ml-2 underline hover:text-foreground"
                        >
                          Dismiss
                        </button>
                      </span>
                    ) : ownerUsers === null ? (
                      <Loader2 className="size-3 animate-spin" />
                    ) : (
                      <select
                        autoFocus
                        defaultValue={doc.owner_id}
                        onChange={(e) => saveOwner(e.target.value)}
                        onBlur={() => setIsEditingOwner(false)}
                        disabled={isSavingOwner}
                        className="h-6 rounded border border-input bg-background px-1.5 text-xs text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
                      >
                        {ownerUsers.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.full_name || u.email}
                          </option>
                        ))}
                      </select>
                    )}
                    {isSavingOwner && <Loader2 className="size-3 animate-spin" />}
                  </div>
                ) : (
                  <span className="inline-flex items-center gap-1.5 group/owner">
                    <UserIcon className="size-3.5" />
                    {ownerNames[doc.owner_id] ?? "—"}
                    {/* Reassigning the owner is the SOP administrator's call,
                        mirroring update_document (validation TS3-14). */}
                    {isSopAdmin && (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <button
                            onClick={startEditingOwner}
                            aria-label="Change document owner"
                            className="text-muted-foreground hover:text-foreground transition-colors"
                          >
                            <Pencil className="size-3" />
                          </button>
                        </TooltipTrigger>
                        <TooltipContent>Document Owner</TooltipContent>
                      </Tooltip>
                    )}
                  </span>
                )}
                {isSopAdmin && (
                  isEditingSequence ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-primary/40 bg-primary/5 px-2 py-0.5">
                      <span className="text-[10px] font-semibold uppercase tracking-wide text-primary">Sequence</span>
                      <input
                        autoFocus
                        type="number"
                        value={sequenceInput}
                        onChange={(e) => setSequenceInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") saveSequence();
                          if (e.key === "Escape") setIsEditingSequence(false);
                        }}
                        onBlur={saveSequence}
                        disabled={isSavingSequence}
                        className="h-5 w-14 rounded border border-primary/40 bg-background px-1.5 text-xs text-foreground outline-none focus:ring-2 focus:ring-primary/30"
                      />
                      {isSavingSequence && <Loader2 className="size-3 animate-spin" />}
                    </span>
                  ) : (
                    <button
                      onClick={startEditingSequence}
                      title="Change the display order (the lower the sequence number, the higher the document shows in the column or the category)"
                      className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[10px] font-semibold text-muted-foreground hover:border-primary/40 hover:text-primary transition-colors"
                    >
                      <span className="uppercase tracking-wide">Sequence: {doc.sequence}</span>
                      <Pencil className="size-2.5" />
                    </button>
                  )
                )}
                {latestVersion && <span>Rev {latestVersion.rev_number}</span>}
                {isSopAdmin && displayVersion?.date_effective && (
                  <span className="inline-flex items-center gap-1.5">
                    <Calendar className="size-3.5" />
                    Effective {formatDate(displayVersion.date_effective)}
                  </span>
                )}
                {latestVersion?.submitter_signature_id && (
                  <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                    <ShieldCheck className="size-3.5" />
                    Submitter signed
                  </span>
                )}
                {latestVersion?.reviewer_signature_id && (
                  <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                    <ShieldCheck className="size-3.5" />
                    Reviewer signed
                  </span>
                )}
                {latestVersion?.approver_signature_id && (
                  <span className="inline-flex items-center gap-1 text-emerald-600 dark:text-emerald-400">
                    <ShieldCheck className="size-3.5" />
                    Approver signed
                  </span>
                )}
              </div>
            </div>

            {/* Workflow actions */}
            <div className="flex items-center gap-2 shrink-0 flex-wrap justify-end">
              {displayVersion && (
                <button
                  onClick={() => handleDocPrint()}
                  disabled={docPdfLoading}
                  className="flex items-center gap-1.5 h-8 px-3 rounded-md border border-border bg-card text-xs font-medium text-foreground hover:bg-muted disabled:opacity-60 transition-colors"
                  title="Open the latest approved version as a PDF"
                >
                  {docPdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <Printer className="size-3.5" />}
                  {docPdfLoading ? "Generating…" : "View Document"}
                </button>
              )}
              {versionPerms.canRead && versions.length > 1 && (
                <Link
                  href={`/sop-tracker/reports/compare-versions?document_id=${doc.id}`}
                  className="flex items-center gap-1.5 h-8 px-3 rounded-md border border-border bg-card text-xs font-medium text-foreground hover:bg-muted transition-colors"
                  title="Compare two versions of this document"
                >
                  <GitCompare className="size-3.5" />
                  Compare versions
                </Link>
              )}
              {canResetRevisionCount && (
                <button
                  onClick={() => {
                    setResetRevisionError(null);
                    setShowResetRevisionModal(true);
                  }}
                  title="Reset this document's revision count back to zero"
                  className="flex items-center gap-1.5 h-8 px-3 rounded-md border border-border bg-card text-xs font-medium text-foreground hover:bg-muted transition-colors"
                >
                  <RotateCcw className="size-3.5" />
                  Reset Revision Count
                </button>
              )}
              {(displayVersion || canResetRevisionCount) && (
                <div className="w-px h-6 bg-border" />
              )}
              {documentPerms.has("archive") && doc.active && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => { setActionError(null); setDocActionModal("archive"); }}
                  className="cursor-pointer"
                >
                  <Archive className="size-3.5 mr-1.5" />
                  Archive
                </Button>
              )}
              {documentPerms.has("archive") && !doc.active && !doc.pending_unarchive && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => { setActionError(null); setDocActionModal("request_unarchive"); }}
                >
                  <ArchiveRestore className="size-3.5 mr-1.5" />
                  Request unarchive
                </Button>
              )}
              {canRejectUnarchive && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => { setActionError(null); setDocActionModal("reject_unarchive"); }}
                >
                  <X className="size-3.5 mr-1.5" />
                  Reject unarchive
                </Button>
              )}
              {canApproveUnarchive && (
                <Button
                  size="sm"
                  onClick={handleApproveUnarchive}
                  disabled={isArchiving}
                >
                  {isArchiving ? (
                    <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                  ) : (
                    <Check className="size-3.5 mr-1.5" />
                  )}
                  Approve unarchive
                </Button>
              )}
              {canNewRevision && (
                <Button
                  variant={versions.length === 0 ? "default" : "outline"}
                  className="cursor-pointer"
                  size="sm"
                  onClick={() => router.push(`/sop-tracker/documents/${id}/versions/new`)}
                >
                  <FilePlus2 className="size-3.5 mr-1.5" />
                  {versions.length === 0 ? "Author first version" : "New revision"}
                </Button>
              )}
              {canExitEdit && (
                <Button
                  size="sm"
                  className="cursor-pointer"
                  onClick={() => handleEditToggle(false)}
                  disabled={transitioning}
                >
                  {transitioning ? (
                    <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                  ) : (
                    <Check className="size-3.5 mr-1.5" />
                  )}
                  Done editing
                </Button>
              )}
              {canResubmit && (
                <Button size="sm" onClick={handleResubmit} disabled={resubmitting} className="cursor-pointer" >
                  {resubmitting ? (
                    <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                  ) : (
                    <Send className="size-3.5 mr-1.5" />
                  )}
                  Resubmit
                </Button>
              )}
              {canSubmit && (
                <Button size="sm" onClick={() => setActionModal("submit")} className="cursor-pointer" >
                  <Send className="size-3.5 mr-1.5" />
                  Submit for approval
                </Button>
              )}
              {canOwnerSign && (
                <Button size="sm" onClick={() => setActionModal("owner-sign")} className="cursor-pointer" >
                  <Check className="size-3.5 mr-1.5" />
                  Sign as document owner
                </Button>
              )}
              {canReview && (
                <Button size="sm" onClick={() => setActionModal("review")} className="cursor-pointer" >
                  <Check className="size-3.5 mr-1.5" />
                  Review & sign
                </Button>
              )}
              {canReject && (
                <Button variant="outline" size="sm" onClick={() => setActionModal("reject")} className="cursor-pointer" >
                  <X className="size-3.5 mr-1.5" />
                  Reject
                </Button>
              )}
              {canApprove && (
                <Button size="sm" onClick={() => setActionModal("approve")} className="cursor-pointer" >
                  <Check className="size-3.5 mr-1.5" />
                  Approve
                </Button>
              )}
            </div>
          </div>

          {actionError && <p className="mt-3 text-xs text-destructive">{actionError}</p>}
          {showRejectBanner && (
            <div className="mt-3 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <AlertCircle className="size-3.5 shrink-0 mt-px" />
              <span>
                <span className="font-semibold">Latest revision rejected:</span>{" "}
                {richTextToPlain(latestVersion?.reason_for_reject)}
              </span>
            </div>
          )}
          {doc.pending_unarchive && doc.pending_unarchive_reason && (
            <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 text-xs text-amber-700 dark:text-amber-400">
              <AlertCircle className="size-3.5 shrink-0 mt-px" />
              <span>
                <span className="font-semibold">Unarchive requested:</span>{" "}
                {doc.pending_unarchive_reason}
              </span>
            </div>
          )}
          {!doc.pending_unarchive && !doc.active && doc.last_unarchive_rejection_reason && (
            <div className="mt-3 flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-xs text-destructive">
              <AlertCircle className="size-3.5 shrink-0 mt-px" />
              <span>
                <span className="font-semibold">Unarchive request rejected:</span>{" "}
                {doc.last_unarchive_rejection_reason}
              </span>
            </div>
          )}
        </div>

        {/* Tabs */}
        <div className="border-b border-border bg-card sticky top-0 z-10">
          <div className="px-4 sm:px-6 flex items-center overflow-x-auto">
            {tabs.map((t) => (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={cn(
                  "flex items-center gap-1.5 px-4 py-3 text-sm font-medium border-b-2 whitespace-nowrap transition-colors",
                  tab === t.id
                    ? "border-primary text-primary"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )}
              >
                <t.icon className="size-3.5" />
                {t.label}
              </button>
            ))}
          </div>
        </div>

        {/* Tab content */}
        <div className="px-4 py-5 sm:px-6">
          {tab === "details" && (
            <DetailsTab
              doc={doc}
              version={displayVersion}
              proceduresVersionId={proceduresVersionId}
              proceduresEditable={proceduresEditable}
            />
          )}
          {tab === "readers" && (
            <ReadersTab loading={readersLoading} error={readersError} readers={readers} />
          )}
          {tab === "external" && (
            <ExternalReadersSection
              documentId={id}
              users={doc.external_users}
              canEdit={documentPerms.canUpdate}
              onChanged={() => invalidateDoc()}
            />
          )}
          {tab === "history" && (
            <HistoryTab
              doc={doc}
              versions={versions}
              ownerNames={ownerNames}
              resolveOwner={resolveOwner}
              displayVersionId={displayVersion?.id ?? null}
              me={me}
              canEditVersion={canEditVersion}
              isSopAdmin={isSopAdmin}
              transitioning={transitioning}
              onRefresh={() => invalidateDoc()}
            />
          )}
          {tab === "archive_history" && (
            <ArchiveHistoryTab
              documentId={id}
              ownerNames={ownerNames}
              resolveOwner={resolveOwner}
            />
          )}
        </div>
      </div>

      {/* Hidden print target for "View Document" button */}
      {displayVersion && (
        <div style={{ display: "none" }}>
          <SopPrintView
            ref={docPrintRef}
            doc={doc}
            version={displayVersion}
            allVersions={versions}
            ownerNames={ownerNames}
            procedures={printProcedures}
          />
        </div>
      )}

      {/* Action modals */}
      {latestVersion && (
        <>
          <SignAndPinModal
            open={actionModal === "submit"}
            onClose={() => setActionModal(null)}
            title="Submit for approval"
            // The document's owner signs here. Anyone else confirms with the
            // PIN and the owner signs next.
            pinOnly={!isVersionDocOwner}
            confirmLabel={isVersionDocOwner ? "Sign & submit" : "Submit"}
            onConfirm={(sig, pin) =>
              runAction(() =>
                submitVersion(
                  latestVersion.id,
                  isVersionDocOwner ? { signature_image: sig, pin } : { pin },
                ),
              )
            }
          />
          <SignAndPinModal
            open={actionModal === "owner-sign"}
            onClose={() => setActionModal(null)}
            title="Sign as document owner"
            confirmLabel="Sign"
            onConfirm={(sig, pin) =>
              runAction(() => ownerSignVersion(latestVersion.id, { signature_image: sig, pin }))
            }
          />
          <SignAndPinModal
            open={actionModal === "review"}
            onClose={() => setActionModal(null)}
            title="Review & sign"
            confirmLabel="Sign & confirm review"
            onConfirm={(sig, pin) =>
              runAction(() => reviewVersion(latestVersion.id, { signature_image: sig, pin }))
            }
          />
          <SignAndPinModal
            open={actionModal === "approve"}
            onClose={() => setActionModal(null)}
            title="Approve version"
            confirmLabel="Sign & approve"
            onConfirm={(sig, pin) =>
              runAction(() => approveVersion(latestVersion.id, { signature_image: sig, pin }))
            }
          />
          <RejectModal
            open={actionModal === "reject"}
            onClose={() => setActionModal(null)}
            onConfirm={(reason) => runAction(() => rejectVersion(latestVersion.id, reason))}
          />
        </>
      )}

      <RejectModal
        open={docActionModal === "archive"}
        onClose={() => setDocActionModal(null)}
        onConfirm={handleArchive}
        title="Archive document"
        label="Reason for archiving"
        placeholder={`Explain why "${doc.name}" is being archived…`}
        confirmLabel="Archive"
        confirmVariant="outline"
        errorFallback="Failed to archive document."
      />
      <RejectModal
        open={docActionModal === "request_unarchive"}
        onClose={() => setDocActionModal(null)}
        onConfirm={handleRequestUnarchive}
        title="Request unarchive"
        label="Reason for unarchiving"
        placeholder={`Explain why "${doc.name}" should be unarchived…`}
        confirmLabel="Request unarchive"
        confirmVariant="outline"
        errorFallback="Failed to request unarchive."
      />
      <RejectModal
        open={docActionModal === "reject_unarchive"}
        onClose={() => setDocActionModal(null)}
        onConfirm={handleRejectUnarchive}
        title="Reject unarchive request"
        label="Reason for rejecting"
        placeholder="Explain why this request is being declined…"
        confirmLabel="Reject"
        errorFallback="Failed to reject unarchive request."
      />

      <Modal
        open={showResetRevisionModal}
        onClose={() => setShowResetRevisionModal(false)}
        title="Reset Revision Count"
      >
        <p className="text-sm text-muted-foreground">
          This sets the revision count and number back to 0 for every version of{" "}
          <strong className="text-foreground">{doc.name}</strong>, and clears each
          version&apos;s reason for change. This action cannot be reversed.
        </p>
        {resetRevisionError && (
          <div className="mt-3 flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" /> {resetRevisionError}
          </div>
        )}
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={() => setShowResetRevisionModal(false)}
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/50 transition-colors"
          >
            Cancel
          </button>
          <button
            onClick={handleResetRevisionCount}
            disabled={resettingRevision}
            className="flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-medium text-destructive hover:bg-destructive/5 disabled:opacity-60 transition-colors"
          >
            {resettingRevision && <Loader2 className="size-3.5 animate-spin" />}
            Reset
          </button>
        </div>
      </Modal>
    </div>
  );
}

// ── Details tab ───────────────────────────────────────────────────────────────

const SECTIONS: { key: keyof VersionResponse; label: string }[] = [
  { key: "content", label: "Purpose & Scope" },
  { key: "definitions", label: "Definitions" },
  { key: "safety", label: "Safety" },
  { key: "equipment_and_materials", label: "Equipment & Materials" },
  { key: "references", label: "References" },
  { key: "attachments_appendices", label: "Attachments & Appendices" },
];

function DetailsTab({
  doc,
  version,
  proceduresVersionId,
  proceduresEditable,
}: {
  doc: DocumentResponse;
  version: VersionResponse | null;
  proceduresVersionId: string | null;
  proceduresEditable: boolean;
}) {
  return (
    <div className="space-y-4">
      {/* ── Content sections + procedures ── */}
      {version ? (
        <>
          {SECTIONS.map((s) => (
            <section key={s.key} className="rounded-xl border border-border bg-card">
              <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  {s.label}
                </h3>
              </div>
              <div className="px-4 py-3 text-sm">
                <RichTextView
                  html={version[s.key] as string | null}
                  emptyFallback={<span className="text-muted-foreground">N/A</span>}
                />
              </div>
            </section>
          ))}

          {/* The files themselves (Odoo "Attached Files"). Follows the
              Procedures panel below: the draft's files while its author is
              revising it, otherwise the version on display. */}
          <section className="rounded-xl border border-border bg-card">
            <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
                <Paperclip className="size-3.5" />
                Attached Files
              </h3>
              {proceduresEditable && (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-400">
                  Editing
                </span>
              )}
            </div>
            <div className="px-4 py-3">
              {proceduresVersionId ? (
                <VersionAttachments
                  key={proceduresVersionId}
                  versionId={proceduresVersionId}
                  documentId={doc.id}
                  editable={proceduresEditable}
                />
              ) : (
                <p className="text-sm text-muted-foreground">No files attached.</p>
              )}
            </div>
          </section>

          <section className="rounded-xl border border-border bg-card">
            <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30 flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
                <ListTree className="size-3.5" />
                Procedures
              </h3>
              {proceduresEditable && (
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-400">
                  Editing
                </span>
              )}
            </div>
            <div className="px-4 py-3">
              {proceduresVersionId ? (
                <ProcedureManager
                  key={proceduresVersionId}
                  versionId={proceduresVersionId}
                  editable={proceduresEditable}
                />
              ) : (
                <p className="text-sm text-muted-foreground">No procedures added yet.</p>
              )}
            </div>
          </section>
        </>
      ) : (
        <div className="rounded-xl border border-border bg-muted/30 p-8 text-center text-sm text-muted-foreground">
          This document has no versions yet. Use the &quot;Author first version&quot; button to get started.
        </div>
      )}

      {/* ── Chatter — pushed below the form, full width ── */}
      <div className="rounded-xl border border-border bg-card p-4">
        <Chatter resModel="sop_documents" resId={doc.id} />
      </div>
    </div>
  );
}

// ── Readers tab ───────────────────────────────────────────────────────────────

const READ_PILL: Record<ReadStatus, string> = {
  read: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  updated: "bg-sky-500/10 text-sky-700 dark:text-sky-400",
  unread: "bg-amber-500/10 text-amber-700 dark:text-amber-400",
};

function ReadersTab({
  loading,
  error,
  readers,
}: {
  loading: boolean;
  error: string | null;
  readers: DocumentReadStatusItem[] | null;
}) {
  const { formatDate } = useSettings();
  if (loading) {
    return (
      <div className="flex items-center gap-2 text-sm text-muted-foreground py-8 justify-center">
        <Loader2 className="size-4 animate-spin" /> Loading readers…
      </div>
    );
  }
  if (error) {
    return (
      <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
        {error}
      </div>
    );
  }
  if (!readers || readers.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-muted/30 p-8 text-center text-sm text-muted-foreground">
        No readers assigned. Readings are created when an approved version&apos;s document
        belongs to a reading group.
      </div>
    );
  }

  const readCount = readers.filter((r) => r.read_status === "read").length;
  const ordered = [...readers].sort((a, b) =>
    (a.employee_display_name ?? "").localeCompare(b.employee_display_name ?? ""),
  );

  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">
        <span className="font-semibold text-foreground">{readCount}</span> of {readers.length}{" "}
        acknowledged
      </p>
      <div className="rounded-xl border border-border bg-card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b border-border bg-muted/30 text-xs text-muted-foreground">
              <th className="px-4 py-2.5 font-semibold">Employee</th>
              <th className="px-4 py-2.5 font-semibold">Status</th>
              <th className="px-4 py-2.5 font-semibold">Date Read</th>
            </tr>
          </thead>
          <tbody>
            {ordered.map((r) => (
              <tr key={r.user_id} className="border-b border-border last:border-0">
                <td className="px-4 py-2.5 text-foreground">
                  {r.employee_display_name ?? "—"}
                </td>
                <td className="px-4 py-2.5">
                  <span
                    className={cn(
                      "inline-flex items-center text-[10px] font-semibold px-2 py-0.5 rounded-full",
                      READ_PILL[r.read_status],
                    )}
                  >
                    {readStatusLabel(r.read_status)}
                  </span>
                </td>
                <td className="px-4 py-2.5 text-muted-foreground">
                  {r.date_read ? formatDate(r.date_read) : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ── History tab ───────────────────────────────────────────────────────────────

function HistoryTab({
  doc,
  versions,
  ownerNames,
  resolveOwner,
  displayVersionId,
  me,
  canEditVersion,
  isSopAdmin,
  transitioning,
  onRefresh,
}: {
  doc: DocumentResponse;
  versions: VersionListItem[];
  ownerNames: Record<string, string>;
  resolveOwner: (userId: string | null | undefined) => void;
  displayVersionId: string | null;
  me: string | null;
  canEditVersion: (v: { owner_id: string } | null | undefined) => boolean;
  isSopAdmin: boolean;
  transitioning: boolean;
  onRefresh: () => void;
}) {
  const { formatDate } = useSettings();
  const EXPAND_ENABLED = true;

  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [versionDetails, setVersionDetails] = useState<Record<string, VersionResponse>>({});
  const [loadingDetail, setLoadingDetail] = useState<string | null>(null);
  const [selectedVersion, setSelectedVersion] = useState<VersionResponse | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const router = useRouter();

  useEffect(() => {
    for (const v of versions) {
      resolveOwner(v.owner_id);
      resolveOwner(v.document_owner_id);
      resolveOwner(v.approver_id);
    }
  }, [versions, resolveOwner]);

  async function fetchDetail(v: VersionListItem): Promise<VersionResponse | null> {
    if (v.id in versionDetails) return versionDetails[v.id];
    setLoadingDetail(v.id);
    try {
      const detail = await getVersion(v.id);
      setVersionDetails((prev) => ({ ...prev, [v.id]: detail }));
      return detail;
    } catch {
      return null;
    } finally {
      setLoadingDetail(null);
    }
  }

  async function toggleExpand(v: VersionListItem) {
    if (expandedId === v.id) {
      setExpandedId(null);
      return;
    }
    setExpandedId(v.id);
    await fetchDetail(v);
  }

  async function viewFullDetails(v: VersionListItem) {
    const detail = await fetchDetail(v);
    if (detail) setSelectedVersion(detail);
  }

  if (versions.length === 0) {
    return (
      <div className="rounded-xl border border-border bg-muted/30 p-8 text-center text-sm text-muted-foreground">
        No revision history yet.
      </div>
    );
  }

  const ordered = [...versions].sort((a, b) => b.rev_number - a.rev_number);
  const archivedCount = ordered.filter((v) => v.is_archived).length;
  const shown = showArchived ? ordered : ordered.filter((v) => !v.is_archived);

  return (
    <>
      {selectedVersion && (
        <VersionDetailSlider
          doc={doc}
          version={selectedVersion}
          allVersions={versions}
          ownerNames={ownerNames}
          resolveOwner={resolveOwner}
          canManage={isSopAdmin}
          me={me}
          isLatest={selectedVersion.id === displayVersionId}
          onChanged={(updated) => {
            setSelectedVersion(updated);
            setVersionDetails((prev) => ({ ...prev, [updated.id]: updated }));
            onRefresh();
          }}
          onClose={() => { setSelectedVersion(null); onRefresh(); }}
        />
      )}
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-muted/30 text-xs text-muted-foreground">
            <th className="px-4 py-2.5 font-semibold w-8" />
            <th className="px-4 py-2.5 font-semibold">Rev</th>
            <th className="px-4 py-2.5 font-semibold">Status</th>
            <th className="px-4 py-2.5 font-semibold">State</th>
            <th className="px-4 py-2.5 font-semibold whitespace-nowrap">Document Owner</th>
            <th className="px-4 py-2.5 font-semibold">Approver</th>
            <th className="px-4 py-2.5 font-semibold whitespace-nowrap">Date Approved</th>
            <th className="px-4 py-2.5 font-semibold" />
          </tr>
        </thead>
        <tbody>
          {shown.map((v) => (
            <React.Fragment key={v.id}>
              <tr
                className={cn(
                  "border-b border-border last:border-0 transition-colors hover:bg-muted/30",
                  EXPAND_ENABLED && "cursor-pointer",
                  expandedId === v.id ? "bg-muted/20" : "",
                )}
                onClick={EXPAND_ENABLED ? () => toggleExpand(v) : undefined}
              >
                <td className={cn("px-3 py-2.5 text-muted-foreground", !EXPAND_ENABLED && "invisible")}>
                  <ChevronDown
                    className={cn(
                      "size-3.5 transition-transform",
                      expandedId === v.id ? "rotate-180" : "",
                    )}
                  />
                </td>
                <td className="px-4 py-2.5">
                  <span className="font-mono text-xs">{v.rev_number}</span>
                </td>
                <td className="px-4 py-2.5">
                  {v.id === displayVersionId ? (
                    <span className="inline-flex items-center text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20 uppercase tracking-wide">
                      Current Version
                    </span>
                  ) : v.is_archived ? (
                    <span
                      className="inline-flex items-center text-[10px] font-bold px-2 py-0.5 rounded-full bg-muted text-muted-foreground/80 border border-dashed border-border uppercase tracking-wide"
                      title="Older history, kept for the record"
                    >
                      Archived
                    </span>
                  ) : v.state === "approved" && v.duration === "new" ? (
                    <span
                      className="inline-flex items-center text-[10px] font-bold px-2 py-0.5 rounded-full bg-sky-500/10 text-sky-700 dark:text-sky-400 border border-sky-500/20 uppercase tracking-wide"
                      title={isSopAdmin && v.date_effective ? `Takes effect ${formatDate(v.date_effective)}` : undefined}
                    >
                      Pending Effective Date
                    </span>
                  ) : v.state === "approved" ? (
                    <span className="inline-flex items-center text-[10px] font-bold px-2 py-0.5 rounded-full bg-muted text-muted-foreground border border-border uppercase tracking-wide">
                      Previous Version
                    </span>
                  ) : (
                    <span className="inline-flex items-center text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-700 dark:text-amber-400 border border-amber-500/20 uppercase tracking-wide">
                      Unpublished Version
                    </span>
                  )}
                </td>
                <td className="px-4 py-2.5">
                  <StatePill state={v.state} />
                </td>
                <td className="px-4 py-2.5 text-muted-foreground text-xs">
                  {ownerNames[v.document_owner_id ?? v.owner_id] ?? "—"}
                </td>
                <td className="px-4 py-2.5 text-muted-foreground text-xs">
                  {v.approver_id ? ownerNames[v.approver_id] ?? "—" : "—"}
                </td>
                <td className="px-4 py-2.5 text-muted-foreground text-xs">
                  {v.datetime_approved ? formatDate(v.datetime_approved) : "—"}
                </td>
                <td className="px-4 py-2.5 whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                  <div className="flex items-center justify-end gap-3">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        viewFullDetails(v);
                      }}
                      disabled={loadingDetail === v.id}
                      className="flex items-center gap-1.5 text-xs font-medium text-primary hover:underline disabled:opacity-60 shrink-0"
                    >
                      {loadingDetail === v.id ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <ExternalLink className="size-3" />
                      )}
                      View full details
                    </button>
                    {(v.state === "draft" || v.state === "edit" || v.state === "rejected") &&
                      canEditVersion(v) && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          router.push(`/sop-tracker/documents/${doc.id}/versions/${v.id}/edit`);
                        }}
                        disabled={transitioning}
                        className={cn(
                          "flex items-center gap-1 h-6 px-2.5 rounded text-[11px] font-semibold transition-colors shrink-0",
                          transitioning
                            ? "bg-muted text-muted-foreground cursor-not-allowed"
                            : "bg-primary text-primary-foreground hover:bg-primary/90",
                        )}
                      >
                        <FilePen className="size-3" />
                        Make changes
                      </button>
                    )}
                  </div>
                </td>
              </tr>
              {expandedId === v.id && (
                <tr key={`${v.id}-detail`} className="border-b border-border last:border-0 bg-muted/10">
                  <td colSpan={8} className="px-6 py-4 space-y-4">
                    {loadingDetail === v.id ? (
                      <div className="flex items-center gap-2 text-xs text-muted-foreground">
                        <Loader2 className="size-3.5 animate-spin" /> Loading…
                      </div>
                    ) : (() => {
                      const detail = versionDetails[v.id];
                      if (!detail) return (
                        <p className="text-xs text-muted-foreground">Details unavailable.</p>
                      );

                      return (
                        <>
                          <div className="flex flex-wrap gap-3 text-xs min-w-0 mb-1">
                            {!isRichTextEmpty(detail.reason_for_change) && (
                              <div className="min-w-0">
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Reason for change</span>
                                <RichTextView html={detail.reason_for_change} className="mt-0.5 text-foreground break-words" />
                              </div>
                            )}
                            {detail.reason_for_reject && (
                              <div className="rounded-md bg-destructive/5 border border-destructive/20 px-3 py-2 min-w-0">
                                <span className="text-[10px] font-semibold uppercase tracking-wide text-destructive">Reason for rejection</span>
                                <p className="mt-0.5 text-foreground break-words">{richTextToPlain(detail.reason_for_reject)}</p>
                              </div>
                            )}
                          </div>

                          {v.rev_number > 0 && (
                            <>
                              <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                                Changes from previous revision
                              </p>
                              <DiffView
                                html={detail.diff}
                                noDiffMessage="No diff available for this revision."
                                htmlSourceMessage={
                                  <>This revision modifies formatted content. Open &quot;View full details&quot; to review the complete version.</>
                                }
                                className="w-full"
                              />
                            </>
                          )}
                        </>
                      );
                    })()}
                  </td>
                </tr>
              )}
            </React.Fragment>
          ))}
        </tbody>
      </table>
      {archivedCount > 0 && (
        <button
          type="button"
          onClick={() => setShowArchived((v) => !v)}
          className="w-full border-t border-border px-4 py-2.5 text-left text-xs font-medium text-muted-foreground hover:bg-muted/30 hover:text-foreground transition-colors"
        >
          {showArchived
            ? "Hide archived versions"
            : `Show ${archivedCount} archived version${archivedCount === 1 ? "" : "s"}`}
        </button>
      )}
    </div>
    </>
  );
}

// ── VersionDetailSlider ───────────────────────────────────────────────────────

function VersionDetailSlider({
  doc,
  version,
  allVersions,
  ownerNames,
  resolveOwner,
  canManage,
  me,
  isLatest,
  onChanged,
  onClose,
}: {
  doc: DocumentResponse;
  version: VersionResponse;
  allVersions: VersionListItem[];
  ownerNames: Record<string, string>;
  resolveOwner: (userId: string | null | undefined) => void;
  canManage: boolean;
  me: string | null;
  isLatest: boolean;
  onChanged: (updated: VersionResponse) => void;
  onClose: () => void;
}) {
  const { formatDate, settings } = useSettings();
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [ownerPickerOpen, setOwnerPickerOpen] = useState(false);
  const [pendingOwnerId, setPendingOwnerId] = useState("");
  // The one picker serves both buttons: which person it is choosing.
  const [pickerTarget, setPickerTarget] = useState<"document_owner" | "submitter">(
    "document_owner",
  );
  const [effectiveDatePickerOpen, setEffectiveDatePickerOpen] = useState(false);
  const [pendingEffectiveDate, setPendingEffectiveDate] = useState("");
  // The day the picker starts on: the effective date as the company sees it.
  const currentEffectiveDay = version.date_effective
    ? dateIsoInZone(version.date_effective, settings.timezone)
    : "";

  // Owner list is only needed once the picker is open.
  const {
    data: ownerUsersPage,
    isLoading: ownerUsersLoading,
    error: ownerUsersError,
  } = useQuery({
    queryKey: queryKeys.users.directory(true),
    queryFn: () => listAllUsers(),
    enabled: ownerPickerOpen,
    staleTime: 5 * 60 * 1000,
  });
  const ownerUsers = (ownerUsersPage ?? []).filter((u) => u.active);
  const ownerUsersMessage = ownerUsersLoading
    ? "Loading users…"
    : (userListErrorMessage(ownerUsersError) ??
      (ownerUsers.length === 0 ? "No users available to transfer to." : null));

  // The document owner of this version: who signs it as author and is printed
  // beside "Prepared by". Update Document Owner changes this, never the
  // submitter (version.owner_id).
  const versionDocumentOwnerId = version.document_owner_id ?? doc.owner_id;

  // Mirror the backend's guards (change_version_document_owner) so the button
  // isn't offered to people who would only get a 403: the version's document
  // owner, the owner of the document itself, or an admin (canManage).
  const canReassign =
    canManage || doc.owner_id === me || versionDocumentOwnerId === me;

  // Once a version is signed and on its way to approval, or approved, its
  // document owner is part of the signed record. Matches the backend's
  // _DOCUMENT_OWNER_CHANGEABLE_STATES.
  const ownerReassignable = [
    "draft",
    "edit",
    "awaiting_owner",
    "rejected",
  ].includes(version.state);

  // Update Submitter hands the revision itself to someone else: only its
  // submitter may edit, submit or resubmit it, so one who has left would
  // strand it. Mirrors reassign_version_owner: the outgoing submitter, the
  // document's owner or an admin, in any state before approval
  // (_OWNER_REASSIGNABLE_STATES).
  const canChangeSubmitter =
    canManage || doc.owner_id === me || version.owner_id === me;
  const submitterChangeable = [
    "draft",
    "edit",
    "awaiting_owner",
    "in_review",
    "inqueue",
    "rejected",
  ].includes(version.state);
  const pickingSubmitter = pickerTarget === "submitter";
  const pickerCurrentId = pickingSubmitter ? version.owner_id : versionDocumentOwnerId;

  async function runAction(action: () => Promise<VersionResponse>) {
    setBusy(true);
    setActionError(null);
    try {
      const updated = await action();
      resolveOwner(updated.owner_id);
      resolveOwner(updated.document_owner_id);
      onChanged(updated);
      setOwnerPickerOpen(false);
      setEffectiveDatePickerOpen(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  const printRef = useRef<HTMLDivElement>(null);
  const [slidePdfLoading, setSlidePdfLoading] = useState(false);
  const handlePrint = async () => {
    if (slidePdfLoading) return;
    setSlidePdfLoading(true);
    try {
      const blob = await fetchSopVersionPdf(version.id);
      window.open(URL.createObjectURL(blob), "_blank", "noopener");
    } finally {
      setSlidePdfLoading(false);
    }
  };

  const { data: sliderProcedures = [] } = useQuery({
    queryKey: queryKeys.sopTracker.versions.procedures(version.id),
    queryFn: () => getVersionProcedures(version.id),
    staleTime: 0,
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const META: { label: string; value: React.ReactNode }[] = [
    ...(canManage
      ? [
          {
            label: "Effective Date",
            value: version.date_effective ? formatDate(version.date_effective) : "—",
          },
        ]
      : []),
    { label: "Is Effective", value: version.is_effective ? "Yes" : "No" },
    { label: "Document Owner Signed", value: version.submitter_signature_id ? "Yes" : "No" },
    ...(version.reviewer_signature_id
      ? [{ label: "Reviewer Signed", value: "Yes" }]
      : []),
    { label: "Approver Signed", value: version.approver_signature_id ? "Yes" : "No" },
    // This is the DMR's own author, not Document.owner_id — they are different
    // people and different powers (submit/edit vs approve/reject).
    { label: "Submitter", value: ownerNames[version.owner_id] ?? "—" },
    // The document's owner as of this version: signs as author, printed beside
    // "Prepared by".
    {
      label: "Document Owner",
      value: version.document_owner_id
        ? (ownerNames[version.document_owner_id] ?? "—")
        : "—",
    },
    { label: "History Title", value: richTextToPlain(version.reason_for_change) || "—" },
    { label: "Approver", value: version.approver_id ? (ownerNames[version.approver_id] ?? "—") : "—" },
    { label: "Date Approved", value: version.datetime_approved ? formatDate(version.datetime_approved) : "—" },
    { label: "Can Edit", value: version.can_edit ? "Yes" : "No" },
    { label: "Locked", value: version.locked ? "Yes" : "No" },
    { label: "Revision Count", value: version.revision_count },
    { label: "Revision Number", value: version.rev_number },
  ];

  return (
    <>
      <div
        className="fixed inset-0 z-40 bg-black/50 transition-opacity"
        onClick={onClose}
      />
      <div className="fixed inset-y-0 right-0 z-50 flex flex-col w-full max-w-2xl bg-card border-l border-border shadow-2xl">
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-border bg-muted/30 shrink-0">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-sm font-semibold text-foreground truncate">
              Document Modification Request — Rev {version.rev_number}
            </span>
            {isLatest && (
              <span className="shrink-0 inline-flex items-center text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary/10 text-primary border border-primary/20 uppercase tracking-wide">
                Latest
              </span>
            )}
            <StatePill state={version.state} />
          </div>
          <button
            onClick={onClose}
            className="shrink-0 flex items-center justify-center size-7 rounded-full text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Short one-line labels: the full names wrapped onto two lines inside
            these 28 px buttons. Each keeps its full name as the accessible
            name; the row wraps on a narrow panel. */}
        <div className="flex flex-wrap items-center gap-2 px-5 py-2.5 border-b border-border bg-card/50 shrink-0">
          <button
            onClick={() => handlePrint()}
            disabled={slidePdfLoading}
            className="flex items-center gap-1.5 h-7 px-3 rounded-md border border-primary/40 bg-primary/5 text-xs text-primary whitespace-nowrap hover:bg-primary/10 disabled:opacity-60 transition-colors font-medium cursor-pointer"
          >
            {slidePdfLoading ? <Loader2 className="size-3.5 animate-spin" /> : <FileText className="size-3.5" />}
            {slidePdfLoading ? "Generating…" : "Preview PDF"}
          </button>
          <button
            aria-label="Update Document Owner"
            disabled={!canReassign || busy || !ownerReassignable}
            onClick={() => {
              setActionError(null);
              setPendingOwnerId(versionDocumentOwnerId);
              setOwnerPickerOpen((open) => (pickingSubmitter ? true : !open));
              setPickerTarget("document_owner");
            }}
            title={
              !canReassign
                ? "You do not have permission to change this version's document owner"
                : !ownerReassignable
                  ? "A signed version's document owner is part of the signed record"
                  : "Name a different document owner to sign this version"
            }
            className={cn(
              "flex items-center gap-1.5 h-7 px-3 rounded-md border text-xs whitespace-nowrap transition-colors",
              canReassign && ownerReassignable && !busy
                ? "border-border bg-card text-foreground hover:bg-muted cursor-pointer"
                : "border-border bg-muted/40 text-muted-foreground cursor-not-allowed",
            )}
          >
            <UserCog className="size-3.5 shrink-0" />
            Edit Doc Owner
          </button>
          <button
            aria-label="Update Submitter"
            disabled={!canChangeSubmitter || busy || !submitterChangeable}
            onClick={() => {
              setActionError(null);
              setPendingOwnerId(version.owner_id);
              setOwnerPickerOpen((open) => (pickingSubmitter ? !open : true));
              setPickerTarget("submitter");
            }}
            title={
              !canChangeSubmitter
                ? "You do not have permission to change this version's submitter"
                : !submitterChangeable
                  ? "An approved version's submitter is part of the signed record"
                  : "Hand this revision to a different submitter"
            }
            className={cn(
              "flex items-center gap-1.5 h-7 px-3 rounded-md border text-xs whitespace-nowrap transition-colors",
              canChangeSubmitter && submitterChangeable && !busy
                ? "border-border bg-card text-foreground hover:bg-muted cursor-pointer"
                : "border-border bg-muted/40 text-muted-foreground cursor-not-allowed",
            )}
          >
            <UserCog className="size-3.5 shrink-0" />
            Edit Submitter
          </button>
          {canManage && version.state === "approved" && (
            <button
              disabled={busy}
              onClick={() => {
                setActionError(null);
                setPendingEffectiveDate(currentEffectiveDay);
                setEffectiveDatePickerOpen((open) => !open);
              }}
              aria-label="Change Effective Date"
              title="SOP Administrator override — moves when this version takes effect"
              className={cn(
                "flex items-center gap-1.5 h-7 px-3 rounded-md border text-xs whitespace-nowrap transition-colors",
                !busy
                  ? "border-border bg-card text-foreground hover:bg-muted cursor-pointer"
                  : "border-border bg-muted/40 text-muted-foreground cursor-not-allowed",
              )}
            >
              <Calendar className="size-3.5 shrink-0" />
              Edit Effective Date
            </button>
          )}
        </div>

        {ownerPickerOpen && (
          <div className="flex items-center gap-2 px-5 py-2.5 border-b border-border bg-muted/20 shrink-0">
            <label className="text-xs text-muted-foreground shrink-0">
              {pickingSubmitter ? "New submitter" : "New document owner"}
            </label>
            {ownerUsersMessage ? (
              <span className="flex-1 text-xs text-muted-foreground">
                {ownerUsersMessage}
              </span>
            ) : (
              <select
                value={pendingOwnerId}
                onChange={(e) => setPendingOwnerId(e.target.value)}
                disabled={busy}
                className="flex-1 h-7 rounded-md border border-input bg-background px-2 text-xs text-foreground"
              >
                {ownerUsers.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name || u.email}
                  </option>
                ))}
              </select>
            )}
            <Button
              size="sm"
              className="h-7 text-xs"
              disabled={
                busy ||
                !!ownerUsersMessage ||
                !pendingOwnerId ||
                pendingOwnerId === pickerCurrentId
              }
              onClick={() =>
                runAction(() =>
                  pickingSubmitter
                    ? updateVersionOwner(version.id, pendingOwnerId)
                    : updateVersionDocumentOwner(version.id, pendingOwnerId),
                )
              }
            >
              Transfer
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="h-7 text-xs"
              disabled={busy}
              onClick={() => setOwnerPickerOpen(false)}
            >
              Cancel
            </Button>
          </div>
        )}

        {effectiveDatePickerOpen && (
          <div className="flex items-center gap-2 px-5 py-2.5 border-b border-border bg-muted/20 shrink-0">
            <label className="text-xs text-muted-foreground shrink-0">
              Effective date
            </label>
            <input
              type="date"
              value={pendingEffectiveDate}
              onChange={(e) => setPendingEffectiveDate(e.target.value)}
              disabled={busy}
              className="flex-1 h-7 rounded-md border border-input bg-background px-2 text-xs text-foreground"
            />
            <Button
              size="sm"
              className="h-7 text-xs"
              disabled={
                busy ||
                !pendingEffectiveDate ||
                pendingEffectiveDate === currentEffectiveDay
              }
              onClick={() =>
                runAction(() =>
                  // The plain day: the server makes it midnight in the
                  // company's time zone (as UTC midnight it showed a day early).
                  updateVersionEffectiveDate(version.id, pendingEffectiveDate),
                )
              }
            >
              Save
            </Button>
            <Button
              size="sm"
              variant="outline"
              className="h-7 text-xs"
              disabled={busy}
              onClick={() => setEffectiveDatePickerOpen(false)}
            >
              Cancel
            </Button>
          </div>
        )}

        {actionError && (
          <div className="flex items-start gap-2 px-5 py-2.5 border-b border-border bg-destructive/5 text-xs text-destructive shrink-0">
            <AlertCircle className="size-3.5 shrink-0 mt-0.5" />
            {actionError}
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-5">
          <section className="rounded-xl border border-border bg-card">
            <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Details</h3>
            </div>
            <dl className="divide-y divide-border">
              {META.map(({ label, value }) => (
                <div key={label} className="flex items-start justify-between gap-3 px-4 py-2.5">
                  <dt className="text-xs text-muted-foreground shrink-0">{label}</dt>
                  <dd className="text-xs text-foreground text-right">{value}</dd>
                </div>
              ))}
            </dl>
          </section>

          {version.reason_for_reject && (
            <div className="rounded-md bg-destructive/5 border border-destructive/20 px-4 py-3">
              <p className="text-[10px] font-semibold uppercase tracking-wide text-destructive mb-1">Reason for Rejection</p>
              <p className="text-sm text-foreground">{richTextToPlain(version.reason_for_reject)}</p>
            </div>
          )}

          {SECTIONS.map((s) => (
            <section key={s.key} className="rounded-xl border border-border bg-card">
              <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">{s.label}</h3>
              </div>
              <div className="px-4 py-3 text-sm">
                <RichTextView
                  html={version[s.key] as string | null}
                  emptyFallback={<span className="text-muted-foreground">N/A</span>}
                />
              </div>
            </section>
          ))}

          <section className="rounded-xl border border-border bg-card">
            <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
                <Paperclip className="size-3.5" />
                Attached Files
              </h3>
            </div>
            <div className="px-4 py-3">
              <VersionAttachments
                key={version.id}
                versionId={version.id}
                documentId={doc.id}
                editable={false}
              />
            </div>
          </section>

          <section className="rounded-xl border border-border bg-card">
            <div className="px-4 py-2.5 rounded-t-xl border-b border-border bg-muted/30">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground flex items-center gap-1.5">
                <ListTree className="size-3.5" />
                Procedures
              </h3>
            </div>
            <div className="px-4 py-3">
              <ProcedureManager
                key={version.id}
                versionId={version.id}
                editable={false}
              />
            </div>
          </section>

          {version.rev_number > 0 && (
            <section>
              <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground mb-2">
                Changes from previous revision
              </p>
              <DiffView html={version.diff} />
            </section>
          )}
        </div>
      </div>

      <div style={{ display: "none" }}>
        <SopPrintView
          ref={printRef}
          doc={doc}
          version={version}
          allVersions={allVersions}
          ownerNames={ownerNames}
          procedures={sliderProcedures}
        />
      </div>
    </>
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

