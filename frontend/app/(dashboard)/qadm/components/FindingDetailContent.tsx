"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle } from "lucide-react";

import {
  getAudit,
  getFinding,
  getFindingSignatures,
  transitionFinding,
  convertFindingToCapa,
  refreshHistory,
  FINDING_STATE_LABELS,
  FINDING_CLASSIFICATION_LABELS,
  FINDING_DISPOSITION_LABELS,
  type FindingDispositionOutcome,
  type FindingState,
  FINDING_PAGER_SCOPE,
} from "@/lib/qadm";
import { formErrorFrom, isNotFound } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useSettings } from "@/context/settings-context";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { LinkedDocuments } from "@/components/shared/LinkedDocuments";
import { OverdueBadge } from "@/components/shared/OverdueBadge";
import { RecordNotFound } from "@/components/shared/RecordNotFound";
import { RecordPager } from "@/components/shared/RecordPager";
import { SignatureConfirmDialog } from "@/components/shared/SignatureConfirmDialog";
import { QadmDetailHeader } from "./QadmDetailHeader";
import { useQadmUsers, useTransitionGuards } from "./qadm-hooks";
import { StatusBadge } from "./StatusBadge";
import { SeverityBadge } from "./SeverityBadge";

function SectionCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-border bg-card">
      <div className="px-4 py-3 border-b border-border bg-muted/20 rounded-t-xl">
        <h2 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">
          {title}
        </h2>
      </div>
      <div className="px-4">{children}</div>
    </div>
  );
}

const DISPOSITION_OPTIONS = Object.entries(FINDING_DISPOSITION_LABELS) as [
  FindingDispositionOutcome,
  string,
][];

const primary =
  "rounded-lg bg-primary px-3 py-1.5 text-xs font-medium text-primary-foreground hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed transition-colors";

export function FindingDetailContent({ findingId }: { findingId: string }) {
  const router = useRouter();
  const qc = useQueryClient();
  const perms = useAppPermissions("qadm");
  const { formatDate, formatDateTime } = useSettings();
  const { userName } = useQadmUsers();

  // No outcome is pre-selected: "Close" stays disabled until one is chosen,
  // so the signature dialog never opens for a close that would fail
  // (QADM-BUG-07).
  const [dispositionOutcome, setDispositionOutcome] = useState<FindingDispositionOutcome | "">("");
  const [signing, setSigning] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const { data: finding, isLoading, error } = useQuery({
    queryKey: queryKeys.qadm.findings.detail(findingId),
    queryFn: () => getFinding(findingId),
    staleTime: 0,
    retry: (count, err) => !isNotFound(err) && count < 2,
  });

  const { data: audit } = useQuery({
    queryKey: queryKeys.qadm.audits.detail(finding?.audit_id ?? ""),
    queryFn: () => getAudit(finding!.audit_id),
    enabled: !!finding,
  });

  const { data: signatures = [] } = useQuery({
    queryKey: queryKeys.qadm.findings.signatures(findingId),
    queryFn: () => getFindingSignatures(findingId),
    enabled: !!finding,
  });

  const { blocked } = useTransitionGuards(
    "findings",
    findingId,
    queryKeys.qadm.findings.transitions(findingId, dispositionOutcome),
    { enabled: !!finding, extra: { disposition_outcome: dispositionOutcome || undefined } },
  );

  function invalidate() {
    qc.invalidateQueries({ queryKey: queryKeys.qadm.findings.detail(findingId) });
    qc.invalidateQueries({ queryKey: queryKeys.qadm.findings.signatures(findingId) });
    qc.invalidateQueries({ queryKey: ["qadm", "findings", findingId, "transitions"] });
    if (finding) {
      qc.invalidateQueries({ queryKey: queryKeys.qadm.audits.findings(finding.audit_id) });
    }
    refreshHistory("qadm_finding", findingId);
  }

  const transition = useMutation({
    mutationFn: (vars: {
      target: FindingState;
      reason?: string;
      pin?: string;
      disposition_outcome?: FindingDispositionOutcome;
      signature_image?: string;
    }) => transitionFinding(findingId, vars),
    onSuccess: (_data, vars) => {
      setSigning(false);
      setActionError(null);
      invalidate();
      toast(`Moved to ${FINDING_STATE_LABELS[vars.target]}`);
    },
    onError: (err) => {
      if (!signing) setActionError(formErrorFrom(err));
    },
  });

  const convertToCapa = useMutation({
    mutationFn: () => convertFindingToCapa(findingId),
    onSuccess: (capa) => {
      toast(`CAPA ${capa.capa_number} created`);
      router.push(`/qadm/capas/${capa.id}`);
    },
    onError: (err) => setActionError(formErrorFrom(err)),
  });

  function advance(target: FindingState) {
    setActionError(null);
    transition.mutate({ target });
  }

  if (isNotFound(error)) {
    return <RecordNotFound listHref="/qadm/audits" listLabel="Audits" what="finding" />;
  }
  if (isLoading || !finding) {
    return <p className="p-6 text-sm text-muted-foreground">Loading finding…</p>;
  }

  const canManage = perms.has("manage_findings");
  const canDispose = perms.has("dispose_finding");
  const isOpen = finding.state !== "closed";
  const closeBlocked = !dispositionOutcome
    ? "Choose a disposition outcome first."
    : blocked("closed");

  return (
    <div className="flex flex-col h-full">
      <QadmDetailHeader
        pager={
          <RecordPager
            scope={FINDING_PAGER_SCOPE}
            id={findingId}
            hrefFor={(fid) => `/qadm/audits/${finding.audit_id}/findings/${fid}`}
          />
        }
        crumbs={[
          { label: "QADM", href: "/qadm" },
          { label: "Audits", href: "/qadm/audits" },
          { label: audit?.audit_number ?? "Audit", href: `/qadm/audits/${finding.audit_id}` },
          { label: `Finding F${finding.sequence_in_audit}` },
        ]}
        title={finding.title}
        badges={
          <>
            <StatusBadge status={finding.state} label={FINDING_STATE_LABELS[finding.state]} />
            <SeverityBadge severity={finding.severity} />
            <OverdueBadge due={finding.due_date} open={isOpen} />
          </>
        }
        actions={
          <>
            {finding.state === "open" && canManage && (
              <button
                onClick={() => advance("in_progress")}
                disabled={!!blocked("in_progress") || transition.isPending}
                title={blocked("in_progress") ?? undefined}
                className={primary}
              >
                Start Work
              </button>
            )}
            {finding.state === "in_progress" && canManage && (
              <button
                onClick={() => advance("disposition_pending")}
                disabled={!!blocked("disposition_pending") || transition.isPending}
                title={blocked("disposition_pending") ?? undefined}
                className={primary}
              >
                Ready for Disposition
              </button>
            )}
          </>
        }
      />

      <div className="flex-1 overflow-auto px-4 py-5 flex flex-col gap-5 max-w-4xl mx-auto w-full">
        {actionError && (
          <div className="flex items-center gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
            <AlertCircle className="size-4 shrink-0" />
            {actionError}
          </div>
        )}

        <SectionCard title="Finding Details">
          <div className="py-4 grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
            <div className="sm:col-span-2">
              <p className="text-xs text-muted-foreground">Description</p>
              <p className="text-foreground whitespace-pre-wrap break-words">{finding.description}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Classification</p>
              <p className="text-foreground">
                {FINDING_CLASSIFICATION_LABELS[finding.classification]}
              </p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Assignee</p>
              <p className="text-foreground">{userName(finding.assignee_id)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">Due Date</p>
              <p className="flex items-center gap-2 text-foreground">
                {finding.due_date ? formatDate(finding.due_date) : "—"}
                <OverdueBadge due={finding.due_date} open={isOpen} />
              </p>
            </div>
            {finding.disposition_outcome && (
              <>
                <div>
                  <p className="text-xs text-muted-foreground">Disposition</p>
                  <p className="text-foreground">
                    {FINDING_DISPOSITION_LABELS[finding.disposition_outcome]}
                  </p>
                </div>
                <div>
                  <p className="text-xs text-muted-foreground">Disposition Reason</p>
                  <p className="text-foreground">{finding.disposition_reason || "—"}</p>
                </div>
              </>
            )}
            {finding.capa_id && (
              <div>
                <p className="text-xs text-muted-foreground">Linked CAPA</p>
                <button
                  type="button"
                  onClick={() => router.push(`/qadm/capas/${finding.capa_id}`)}
                  className="text-primary hover:underline text-left"
                >
                  View CAPA →
                </button>
              </div>
            )}
          </div>
        </SectionCard>

        {finding.state === "disposition_pending" && canDispose && (
          <SectionCard title="Disposition">
            <div className="py-4 flex flex-col gap-3">
              <div className="flex flex-col gap-1 max-w-sm">
                <label
                  htmlFor="finding-disposition"
                  className="text-xs font-medium text-muted-foreground"
                >
                  Disposition Outcome <span className="text-destructive">*</span>
                </label>
                <select
                  id="finding-disposition"
                  value={dispositionOutcome}
                  onChange={(e) =>
                    setDispositionOutcome(e.target.value as FindingDispositionOutcome | "")
                  }
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm text-foreground h-9"
                >
                  <option value="">Choose an outcome…</option>
                  {DISPOSITION_OPTIONS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
                {dispositionOutcome === "capa_initiated" && !finding.capa_id && (
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-xs text-amber-600 dark:text-amber-400">
                      This disposition cannot be closed until a CAPA is linked.
                    </p>
                    {perms.has("capa_manage") && (
                      <button
                        type="button"
                        onClick={() => convertToCapa.mutate()}
                        disabled={convertToCapa.isPending}
                        className="rounded-md border border-border px-2 py-1 text-xs font-medium text-foreground hover:bg-muted/50 disabled:opacity-50 transition-colors shrink-0"
                      >
                        {convertToCapa.isPending ? "Converting…" : "Convert to CAPA"}
                      </button>
                    )}
                  </div>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={() => {
                    transition.reset();
                    setSigning(true);
                  }}
                  disabled={!!closeBlocked}
                  title={closeBlocked ?? undefined}
                  className={primary}
                >
                  Close Finding
                </button>
                {closeBlocked && (
                  <span className="text-xs text-muted-foreground">{closeBlocked}</span>
                )}
              </div>
            </div>
          </SectionCard>
        )}

        {signatures.length > 0 && (
          <SectionCard title="Electronic Signatures">
            <div className="py-4 flex flex-col gap-3">
              {signatures.map((s) => (
                <div
                  key={s.id}
                  className="flex items-start gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/5 px-3 py-2 text-sm"
                >
                  <div className="flex-1">
                    <p className="text-foreground">{s.signed_meaning}</p>
                    <p className="text-xs text-muted-foreground">
                      {userName(s.signer_id, "—")} · {formatDateTime(s.signed_at)}
                      {s.reason ? ` — ${s.reason}` : ""}
                    </p>
                  </div>
                  {s.signature_image_base64 && (
                    // eslint-disable-next-line @next/next/no-img-element -- base64 data URI, next/image doesn't apply
                    <img
                      src={s.signature_image_base64}
                      alt={`Signature of ${userName(s.signer_id, "the signer")}`}
                      className="h-10 rounded border border-border bg-background"
                    />
                  )}
                </div>
              ))}
            </div>
          </SectionCard>
        )}

        <SectionCard title="Documents">
          <div className="py-4">
            <LinkedDocuments resModel="qadm_finding" resId={finding.id} />
          </div>
        </SectionCard>

        <SectionCard title="History">
          <div className="py-4">
            <Chatter resModel="qadm_finding" resId={finding.id} />
          </div>
        </SectionCard>
      </div>

      {signing && dispositionOutcome && (
        <SignatureConfirmDialog
          credential="pin"
          checkRecord={{ module: "qadm", entity: "findings", recordId: finding.id }}
          title="Close Finding"
          attestationText={`I have reviewed this finding and confirm its disposition (${FINDING_DISPOSITION_LABELS[dispositionOutcome]}) and closure.`}
          reasonLabel="Reason"
          reasonRequired
          requireSignatureImage
          pending={transition.isPending}
          error={transition.error}
          onCancel={() => {
            transition.reset();
            setSigning(false);
          }}
          onSubmit={({ pin, reason, signatureImage }) =>
            transition.mutate({
              target: "closed",
              pin,
              reason,
              disposition_outcome: dispositionOutcome,
              signature_image: signatureImage,
            })
          }
        />
      )}
    </div>
  );
}
