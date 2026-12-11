"use client";

import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { todayIsoInZone } from "@/lib/format";
import { useEffect, useState } from "react";
import {
  Bell,
  CheckCircle2,
  Download,
  Eye,
  History,
  KeyRound,
  Loader2,
  PenLine,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/shared/Modal";
import { SlideOver } from "@/components/shared/SlideOver";
import { cn } from "@/lib/utils";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { ApiError } from "@/lib/api-client";
import { toast } from "@/lib/toast";
import { SignaturePad } from "@/components/hr/SignaturePad";
import { SignaturePinDialog } from "@/components/shared/SignaturePinDialog";
import {
  type ApprovalAction,
  type ApprovalState,
  type ApprovalTrack,
  type ApprovalTrackRoute,
  type DocumentHistoryItem,
  type SignableDocument,
  APPROVAL_STATE_LABELS,
  approverSign,
  employeeSign,
  fetchCurriculumReportPreview,
  fetchCvReportPreview,
  fetchDocumentVersionPdf,
  fetchHandsonReportPreview,
  fetchJobDescriptionReportPreview,
  fetchSessionReportPreview,
  getDocumentHistory,
  getSignableDocument,
  notifyApprover,
  userLabel,
} from "@/lib/hr";
import { fetchSopReadPdf } from "@/lib/sop-tracker";

// Document types signed at the employee level (one report per employee per tab).
export type SignableDocType =
  | "handson"
  | "session"
  | "cv"
  | "job_description"
  | "sop"
  | "curriculum";

export type Perms = ReturnType<typeof useAppPermissions>;

// handson/curriculum have independent Perform/Train approver e-signatures;
// every other document type has a single combined approver signature.
function isDualTrackDoc(t: SignableDocType): t is "handson" | "curriculum" {
  return t === "handson" || t === "curriculum";
}

/** Today's date (YYYY-MM-DD) in the company time zone — the `max` for
 *  past-only date inputs such as "date attended" (QA CB-02). */
export function useHrToday(): string {
  const { settings } = useSettings();
  return todayIsoInZone(settings.timezone);
}

/** Dates in the company's date format and time zone (QA CB-04/05); "—" when empty. */
export function useHrDate(): (iso: string | null | undefined) => string {
  const { formatDate } = useSettings();
  return (iso) => (iso ? formatDate(iso) : "—");
}

const STATE_BADGE: Record<ApprovalState, string> = {
  submitted: "bg-amber-400/10 text-amber-700 border-amber-400/20",
  approved: "bg-emerald-500/10 text-emerald-700 border-emerald-500/20",
  rejected: "bg-destructive/10 text-destructive border-destructive/20",
};

export function StateBadge({ state }: { state: ApprovalState }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium",
        STATE_BADGE[state],
      )}
    >
      {APPROVAL_STATE_LABELS[state]}
    </span>
  );
}

/** A single Perform/Train approval track (status + approve/reject/cancel). Shared
 *  by hands-on and curriculum records. */
export function ApprovalTrackPanel({
  label,
  state,
  date,
  approver,
  canApprove,
  busy,
  prefix,
  onAction,
}: {
  label: string;
  state: ApprovalState;
  date: string | null;
  approver: string | null;
  canApprove: boolean;
  busy: string | null;
  prefix: ApprovalTrack;
  onAction: (action: ApprovalAction) => void;
}) {
  const formatDate = useHrDate();
  return (
    <div className="rounded-lg border border-border p-3">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-medium text-foreground">{label}</p>
        <StateBadge state={state} />
      </div>
      {state !== "submitted" && (
        <p className="mb-2 text-xs text-muted-foreground">
          {approver ?? "—"} · {formatDate(date)}
        </p>
      )}
      {canApprove && (
        <div className="flex flex-wrap gap-1.5">
          {state !== "approved" && (
            <Button
              size="xs"
              onClick={() => onAction("approve")}
              disabled={busy === `${prefix}:approve`}
            >
              Approve
            </Button>
          )}
          {state === "submitted" && (
            <Button
              size="xs"
              variant="destructive"
              onClick={() => onAction("reject")}
              disabled={busy === `${prefix}:reject`}
            >
              Reject
            </Button>
          )}
          {state !== "submitted" && (
            <Button
              size="xs"
              variant="outline"
              onClick={() => onAction("cancel")}
              disabled={busy === `${prefix}:cancel`}
            >
              Cancel
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

/** Open a PDF blob inline in a new tab (authenticated fetch first). */
export async function openBlobInline(blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.target = "_blank";
  a.rel = "noreferrer";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

const REPORT_META: Record<
  SignableDocType,
  { label: string; fetch: (employeeId: string) => Promise<Blob> }
> = {
  handson: { label: "Hands-On Training Report", fetch: fetchHandsonReportPreview },
  session: {
    label: "Training Sessions Attended Report",
    fetch: fetchSessionReportPreview,
  },
  cv: { label: "Curriculum Vitae", fetch: fetchCvReportPreview },
  job_description: {
    label: "Job Description",
    fetch: fetchJobDescriptionReportPreview,
  },
  sop: { label: "SOP Reading Record", fetch: fetchSopReadPdf },
  curriculum: { label: "Curriculum Report", fetch: fetchCurriculumReportPreview },
};

/**
 * Odoo-style "Print" dropdown. Lists the report that can be previewed on demand
 * from current data (rendered inline), chosen by document type.
 */
export function PrintMenu({
  employeeId,
  documentType,
}: {
  employeeId: string;
  documentType: SignableDocType;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const meta = REPORT_META[documentType];

  async function preview() {
    setBusy(true);
    setError(null);
    try {
      await openBlobInline(await meta.fetch(employeeId));
      setOpen(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not open the report");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative">
      <Button size="sm" variant="outline" onClick={() => setOpen((v) => !v)}>
        Print
      </Button>
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute right-0 z-50 mt-1 w-64 rounded-lg border border-border bg-card p-1 shadow-lg">
            <button
              onClick={preview}
              disabled={busy}
              className="flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-sm hover:bg-muted/50 disabled:opacity-50"
            >
              {busy ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Eye className="size-3.5" />
              )}
              {meta.label}
            </button>
            {error && <p className="px-3 py-1 text-xs text-destructive">{error}</p>}
          </div>
        </>
      )}
    </div>
  );
}

/**
 * Tab-level dual e-signature panel — the whole document (hands-on / sessions / CV)
 * is signed once per employee. Keyed by `documentType` + `employeeId`.
 *
 * handson/curriculum show two independent Approver slots (Perform, Train) —
 * see `isDualTrackDoc`; every other document type shows the single slot it
 * always has.
 */
export function SignOffPanel({
  documentType,
  employeeId,
  perms,
  reloadKey,
  approverPerms,
  isOwnRecord = false,
}: {
  documentType: SignableDocType;
  employeeId: string;
  perms: Perms;
  reloadKey: number;
  // When the approver e-signature lives in a different sub-resource than the
  // record management (e.g. curriculum → hr_curriculum), pass its perms here.
  approverPerms?: Perms;
  // True when the signed-in user is the employee on this record. "Notify
  // approver" is the employee's own nudge after signing — it is hidden when
  // someone else (e.g. an approver) is viewing the record.
  isOwnRecord?: boolean;
}) {
  const [doc, setDoc] = useState<SignableDocument | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [signRole, setSignRole] = useState<"employee" | "approver" | null>(null);
  const [signTrack, setSignTrack] = useState<ApprovalTrack | undefined>(undefined);
  const [showHistory, setShowHistory] = useState(false);
  // Bumped when the server reports the document changed since it was signed
  // (409): re-reading the sign-off shows the voided signatures.
  const [staleKey, setStaleKey] = useState(0);
  const refetch = () => setStaleKey((k) => k + 1);

  const { state: auth } = useAuth();
  const myUserId = auth.status === "authenticated" ? auth.user.id : null;
  const dualTrack = isDualTrackDoc(documentType);
  const approverGate = approverPerms ?? perms;
  // Only the employee signs as the employee — not a Training Manager, an
  // approver or an administrator viewing their record (the server refuses it).
  const canSignEmployee = isOwnRecord;
  const canSignApprover = approverGate.has("sign_approver");
  const canSignApproverPerform = approverGate.has("approve_perform");
  const canSignApproverTrain = approverGate.has("approve_train");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const d = await getSignableDocument(documentType, employeeId);
        if (!cancelled) setDoc(d);
      } catch (e) {
        if (!cancelled && e instanceof ApiError && e.status === 404) setDoc(null);
      } finally {
        if (!cancelled) setLoaded(true);
      }
    })();
    return () => {
      cancelled = true;
    };
    // reloadKey re-fetches when an approval/edit flips the dirty flag.
  }, [documentType, employeeId, reloadKey, staleKey]);

  const employeeSigned = !!doc?.employee_signed_date;
  const approverSigned = !!doc?.approver_signed_date;
  const approverTrainSigned = !!doc?.approver_train_signed_date;
  // The content changed after it was signed, so every signature was voided
  // and the employee signs again (which re-notifies the approvers).
  const needsResign = !!doc && doc.is_updated && !employeeSigned;

  // Only the employee's direct manager approves, and only while they hold the
  // approver role for that signature — the server decides (approval_route) and
  // enforces it; the role check below just mirrors the user's own groups.
  const managerName = doc?.approval_route?.manager_name ?? null;
  function routeFor(track: ApprovalTrack | null) {
    return doc?.approval_route?.tracks.find((t) => t.track === track) ?? null;
  }
  function isMyApproval(track: ApprovalTrack | null) {
    const route = routeFor(track);
    return !!myUserId && route?.approver_id === myUserId;
  }
  const blockedTracks = (doc?.approval_route?.tracks ?? []).filter((t) => !t.approver_id);

  function openApproverSign(track?: ApprovalTrack) {
    setSignTrack(track);
    setSignRole("approver");
  }

  return (
    <div className="rounded-lg border border-border p-3">
      <div className="mb-2 flex items-center justify-between">
        <p className="text-xs font-medium text-foreground">Document sign-off</p>
        <Button size="xs" variant="ghost" onClick={() => setShowHistory(true)}>
          <History className="size-3" />
          History
        </Button>
      </div>

      {!loaded ? (
        <Loader2 className="size-4 animate-spin text-muted-foreground" />
      ) : (
        <div className={cn("grid gap-3", dualTrack ? "sm:grid-cols-3" : "sm:grid-cols-2")}>
          {/* Employee */}
          <div className="space-y-1.5">
            <p className="text-[10px] uppercase text-muted-foreground">Employee</p>
            {employeeSigned ? (
              <SignatureChip
                signature={doc!.employee_signature}
                who={userLabel(doc!.employee_signed_by)}
                date={doc!.employee_signed_date}
              />
            ) : canSignEmployee ? (
              <Button size="xs" variant="outline" onClick={() => setSignRole("employee")}>
                <PenLine className="size-3" />
                {needsResign ? "Sign again" : "Sign"}
              </Button>
            ) : (
              <span className="text-xs text-muted-foreground">
                Awaiting the employee&apos;s signature
              </span>
            )}
          </div>

          {dualTrack ? (
            <>
              <ApproverSignatureCell
                label="Approver (Perform)"
                signed={approverSigned}
                signature={doc?.approver_signature ?? null}
                who={userLabel(doc?.approver)}
                date={doc?.approver_signed_date ?? null}
                canSign={canSignApproverPerform && isMyApproval("perform")}
                route={routeFor("perform")}
                managerName={managerName}
                employeeSigned={employeeSigned}
                onSign={() => openApproverSign("perform")}
              />
              <ApproverSignatureCell
                label="Approver (Train)"
                signed={approverTrainSigned}
                signature={doc?.approver_train_signature ?? null}
                who={userLabel(doc?.approver_train)}
                date={doc?.approver_train_signed_date ?? null}
                canSign={canSignApproverTrain && isMyApproval("train")}
                route={routeFor("train")}
                managerName={managerName}
                employeeSigned={employeeSigned}
                onSign={() => openApproverSign("train")}
              />
            </>
          ) : (
            <ApproverSignatureCell
              label="Approver"
              signed={approverSigned}
              signature={doc?.approver_signature ?? null}
              who={userLabel(doc?.approver)}
              date={doc?.approver_signed_date ?? null}
              canSign={canSignApprover && isMyApproval(null)}
              route={routeFor(null)}
              managerName={managerName}
              employeeSigned={employeeSigned}
              onSign={() => openApproverSign(undefined)}
            />
          )}
        </div>
      )}

      {/* Signing notifies the approvers (in-app + email) automatically; after
          signing their OWN record, the employee can send that reminder again.
          Hidden when someone else (e.g. an approver) is viewing the record. */}
      {isOwnRecord && employeeSigned && (dualTrack ? !approverSigned || !approverTrainSigned : !approverSigned) && (
        <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-border pt-3">
          <p className="w-full text-xs text-muted-foreground">
            {blockedTracks.length > 0
              ? "This document can't be approved yet, so an administrator was told why when you signed."
              : `Your direct manager${managerName ? `, ${managerName},` : ""} was notified by email when you signed. Send a reminder if they haven't signed yet.`}
          </p>
          {dualTrack ? (
            <>
              {!approverSigned && (
                <NotifyApproverButton
                  documentType={documentType}
                  employeeId={employeeId}
                  onStale={refetch}
                  track="perform"
                  label="Notify Perform approver"
                />
              )}
              {!approverTrainSigned && (
                <NotifyApproverButton
                  documentType={documentType}
                  employeeId={employeeId}
                  onStale={refetch}
                  track="train"
                  label="Notify Train approver"
                />
              )}
            </>
          ) : (
            <NotifyApproverButton
              documentType={documentType}
              employeeId={employeeId}
              onStale={refetch}
            />
          )}
        </div>
      )}

      {needsResign && (
        <p className="mt-2 inline-flex items-center gap-1 text-xs text-amber-600">
          Re-signature required — the record changed after it was signed, so the
          employee and the approvers must sign again.
        </p>
      )}

      {signRole && (
        <SignModal
          documentType={documentType}
          role={signRole}
          track={signRole === "approver" ? signTrack : undefined}
          sourceRecordId={employeeId}
          onStale={refetch}
          onClose={() => {
            setSignRole(null);
            setSignTrack(undefined);
          }}
          onSigned={(updated) => {
            const blocked = updated.approval_route?.tracks.some((t) => !t.approver_id);
            toast(
              signRole !== "employee"
                ? "Signed"
                : blocked
                  ? "Signed — it can't be approved yet; an administrator has been told why"
                  : "Signed — your direct manager has been notified",
            );
            setDoc(updated);
            setSignRole(null);
            setSignTrack(undefined);
          }}
        />
      )}

      {showHistory && (
        <HistorySlideOver
          documentType={documentType}
          sourceRecordId={employeeId}
          onClose={() => setShowHistory(false)}
        />
      )}
    </div>
  );
}

function ApproverSignatureCell({
  label,
  signed,
  signature,
  who,
  date,
  canSign,
  route,
  managerName,
  employeeSigned,
  onSign,
}: {
  label: string;
  signed: boolean;
  signature: string | null;
  who: string | null;
  date: string | null;
  canSign: boolean;
  route: ApprovalTrackRoute | null;
  managerName: string | null;
  employeeSigned: boolean;
  onSign: () => void;
}) {
  return (
    <div className="space-y-1.5">
      <p className="text-[10px] uppercase text-muted-foreground">{label}</p>
      {signed ? (
        <SignatureChip signature={signature} who={who} date={date} />
      ) : canSign ? (
        <Button
          size="xs"
          variant="outline"
          onClick={onSign}
          disabled={!employeeSigned}
          title={!employeeSigned ? "The employee must sign first" : undefined}
        >
          <PenLine className="size-3" />
          Approve &amp; sign
        </Button>
      ) : route?.blocker ? (
        <p className="text-xs text-amber-600" title={route.fix ?? undefined}>
          Can&apos;t be approved yet: {route.blocker}
        </p>
      ) : (
        <span className="block truncate text-xs text-muted-foreground" title={managerName ?? undefined}>
          {managerName ? `Awaiting approval by ${managerName}` : "Awaiting approval"}
        </span>
      )}
    </div>
  );
}

/** Self-contained "Notify approver" nudge — manages its own busy/notified/error
 *  state so a dual-track document can show two independent instances. */
function NotifyApproverButton({
  documentType,
  employeeId,
  track,
  label = "Notify approver",
  onStale,
}: {
  documentType: SignableDocType;
  employeeId: string;
  track?: ApprovalTrack;
  label?: string;
  /** The document changed since it was signed (409) — reload the sign-off. */
  onStale: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [notified, setNotified] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleNotify() {
    setBusy(true);
    setError(null);
    try {
      await notifyApprover({
        document_type: documentType,
        source_record_id: employeeId,
        track,
      });
      setNotified(true);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) onStale();
      setError(e instanceof ApiError ? e.message : "Could not notify the approver");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="xs" variant="outline" onClick={handleNotify} disabled={busy || notified}>
        {busy ? (
          <Loader2 className="size-3 animate-spin" />
        ) : notified ? (
          <CheckCircle2 className="size-3" />
        ) : (
          <Bell className="size-3" />
        )}
        {notified ? "Reminder sent" : label}
      </Button>
      {error && <span className="text-xs text-destructive">{error}</span>}
    </div>
  );
}

function SignatureChip({
  signature,
  who,
  date,
}: {
  signature: string | null;
  who: string | null;
  date: string | null;
}) {
  const formatDate = useHrDate();
  return (
    <div className="flex items-center gap-2">
      {signature && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={signature}
          alt="signature"
          className="h-8 w-20 rounded border border-border bg-white object-contain"
        />
      )}
      <div className="text-xs">
        <p className="text-emerald-600">Signed</p>
        <p className="text-muted-foreground">
          {who ?? "—"} · {formatDate(date)}
        </p>
      </div>
    </div>
  );
}

function SignModal({
  documentType,
  role,
  track,
  sourceRecordId,
  onClose,
  onSigned,
  onStale,
}: {
  documentType: SignableDocType;
  role: "employee" | "approver";
  // Required when role="approver" and documentType is handson/curriculum.
  track?: ApprovalTrack;
  sourceRecordId: string;
  onClose: () => void;
  onSigned: (doc: SignableDocument) => void;
  /** The document changed since it was signed (409) — reload the sign-off. */
  onStale: () => void;
}) {
  const [signature, setSignature] = useState<string | null>(null);
  // Every signature — employee and approver — re-authenticates the signer
  // with their signature PIN (21 CFR Part 11).
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsPin, setNeedsPin] = useState(false);
  const [pinSetupOpen, setPinSetupOpen] = useState(false);

  async function submit() {
    const missing = [
      !signature && "a signature",
      !/^\d{4,6}$/.test(pin) && "your 4–6 digit signature PIN",
    ].filter(Boolean);
    if (missing.length > 0) {
      setError(`Please provide ${missing.join(" and ")}.`);
      return;
    }
    setBusy(true);
    setError(null);
    setNeedsPin(false);
    try {
      const doc =
        role === "employee"
          ? await employeeSign({
              document_type: documentType,
              source_record_id: sourceRecordId,
              signature: signature!,
              pin,
            })
          : await approverSign({
              document_type: documentType,
              source_record_id: sourceRecordId,
              signature: signature!,
              pin,
              track,
            });
      onSigned(doc);
    } catch (e) {
      if (e instanceof ApiError && e.status === 412) setNeedsPin(true);
      if (e instanceof ApiError && e.status === 409) onStale();
      setError(e instanceof ApiError ? e.message : "Signing failed");
    } finally {
      setBusy(false);
    }
  }

  const title =
    role === "employee"
      ? "Employee signature"
      : track
        ? `Approver signature (${track === "perform" ? "Perform" : "Train"})`
        : "Approver signature";

  return (
    <>
      <Modal open onClose={onClose} title={title}>
        <div className="space-y-4">
          <SignaturePad onChange={setSignature} />
          <div>
            <label
              htmlFor="sign-modal-pin"
              className="mb-1 block text-xs font-medium text-muted-foreground"
            >
              Signature PIN
            </label>
            <Input
              id="sign-modal-pin"
              type="password"
              inputMode="numeric"
              autoComplete="off"
              maxLength={6}
              value={pin}
              onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 6))}
              placeholder="4–6 digits"
            />
          </div>
          {error && (
            <div className="space-y-2">
              <p className="text-xs text-destructive">{error}</p>
              {needsPin && (
                <Button size="sm" variant="outline" onClick={() => setPinSetupOpen(true)}>
                  <KeyRound className="size-3.5" />
                  Set your PIN
                </Button>
              )}
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Button size="sm" onClick={submit} disabled={busy}>
              {busy && <Loader2 className="size-3 animate-spin" />}
              Sign
            </Button>
          </div>
        </div>
      </Modal>
      <SignaturePinDialog
        open={pinSetupOpen}
        onClose={() => setPinSetupOpen(false)}
        allowClear={false}
        onSaved={() => {
          setNeedsPin(false);
          setError(null);
        }}
      />
    </>
  );
}

function HistorySlideOver({
  documentType,
  sourceRecordId,
  onClose,
}: {
  documentType: SignableDocType;
  sourceRecordId: string;
  onClose: () => void;
}) {
  const formatDate = useHrDate();
  const [items, setItems] = useState<DocumentHistoryItem[] | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getDocumentHistory({ document_type: documentType, source_record_id: sourceRecordId })
      .then(setItems)
      .catch(() => setItems([]));
  }, [documentType, sourceRecordId]);

  // Fetch the PDF with the auth header (a plain link can't send the in-memory
  // token), then open it inline (view) or save it (download) via a blob URL.
  async function openPdf(v: DocumentHistoryItem, download: boolean) {
    setBusyId(v.id);
    setError(null);
    try {
      const blob = await fetchDocumentVersionPdf(v.id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      if (download) {
        a.download = v.pdf_filename ?? `document_v${v.version_number}.pdf`;
      } else {
        a.target = "_blank";
        a.rel = "noreferrer";
      }
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not open the PDF");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <SlideOver open onClose={onClose} title="Signed document history">
      {error && <p className="mb-3 text-xs text-destructive">{error}</p>}
      {items === null ? (
        <div className="flex items-center justify-center py-10">
          <Loader2 className="size-5 animate-spin text-muted-foreground" />
        </div>
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No signed versions yet.</p>
      ) : (
        <ul className="space-y-3">
          {items.map((v) => (
            <li key={v.id} className="rounded-lg border border-border p-3">
              <div className="flex items-center justify-between">
                <p className="flex items-center gap-1.5 text-sm font-medium text-foreground">
                  Version {v.version_number}
                  {v.track && (
                    <span className="rounded-full border border-border px-1.5 py-0.5 text-[10px] font-normal uppercase text-muted-foreground">
                      {v.track}
                    </span>
                  )}
                </p>
                <span className="text-xs text-muted-foreground">
                  {formatDate(v.approval_date)}
                </span>
              </div>
              {v.pdf_checksum && (
                <p className="mt-1 truncate font-mono text-[10px] text-muted-foreground">
                  SHA-256 {v.pdf_checksum}
                </p>
              )}
              <div className="mt-2 flex items-center gap-2">
                <Button
                  size="xs"
                  variant="outline"
                  disabled={!v.has_pdf || busyId === v.id}
                  title={
                    !v.has_pdf ? "Available once the signed PDF is generated" : undefined
                  }
                  onClick={() => openPdf(v, false)}
                >
                  {busyId === v.id ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : (
                    <Eye className="size-3" />
                  )}
                  View
                </Button>
                <Button
                  size="xs"
                  variant="ghost"
                  disabled={!v.has_pdf || busyId === v.id}
                  title={
                    !v.has_pdf ? "Available once the signed PDF is generated" : undefined
                  }
                  onClick={() => openPdf(v, true)}
                >
                  <Download className="size-3" />
                  Download
                </Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </SlideOver>
  );
}
