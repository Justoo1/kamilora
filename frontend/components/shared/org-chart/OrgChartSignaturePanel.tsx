"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { format } from "date-fns";
import { CheckCircle2, AlertCircle, PenLine } from "lucide-react";

import { SignAndPinModal } from "@/components/sop-tracker/SignAndPinModal";

export interface OrgChartSignatureStatus {
  signed: boolean;
  signed_by_name: string | null;
  signed_by_title: string | null;
  signed_at: string | null;
  signature: string | null;
}

/**
 * Sign-off panel shown under an org chart page. Signing attests to the
 * reporting structure as a whole (not a particular rendering variant), so one
 * panel covers all variant tabs on a page. The signature is wiped server-side
 * whenever the underlying structure changes, and the designated signers are
 * emailed to re-sign — this panel just reflects that state and lets an
 * authorized user draw + PIN-confirm a new signature.
 */
export function OrgChartSignaturePanel({
  chartLabel,
  queryKey,
  getSignature,
  signChart,
  canSign,
}: {
  chartLabel: string;
  queryKey: readonly unknown[];
  getSignature: () => Promise<OrgChartSignatureStatus>;
  signChart: (signature: string, pin: string) => Promise<OrgChartSignatureStatus>;
  canSign: boolean;
}) {
  const qc = useQueryClient();
  const [modalOpen, setModalOpen] = useState(false);

  const { data, isLoading, error } = useQuery({ queryKey, queryFn: getSignature });

  async function handleConfirm(signature: string, pin: string) {
    await signChart(signature, pin);
    qc.invalidateQueries({ queryKey });
  }

  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3">
      <div className="flex items-center gap-2.5 min-w-0">
        {isLoading ? (
          <span className="text-xs text-muted-foreground">Checking sign-off status…</span>
        ) : error ? (
          <span className="flex items-center gap-1.5 text-xs text-destructive">
            <AlertCircle className="size-3.5 shrink-0" />
            Failed to load sign-off status.
          </span>
        ) : data?.signed ? (
          <>
            <span className="flex size-7 items-center justify-center rounded-lg bg-emerald-100 text-emerald-600 dark:bg-emerald-900/30 dark:text-emerald-400 shrink-0">
              <CheckCircle2 className="size-4" />
            </span>
            <div className="min-w-0">
              <p className="text-xs font-medium text-foreground truncate">
                Signed by {data.signed_by_name ?? "someone"}
                {data.signed_by_title ? `, ${data.signed_by_title}` : ""}
              </p>
              <p className="text-[11px] text-muted-foreground">
                {data.signed_at ? format(new Date(data.signed_at), "PPp") : ""}
              </p>
            </div>
            {data.signature && (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={data.signature}
                alt="Signature"
                className="h-8 ml-2 rounded border border-border bg-white"
              />
            )}
          </>
        ) : (
          <span className="flex items-center gap-1.5 text-xs text-amber-600 dark:text-amber-400">
            <AlertCircle className="size-3.5 shrink-0" />
            {chartLabel} org chart needs sign-off
          </span>
        )}
      </div>

      {canSign && (
        <button
          onClick={() => setModalOpen(true)}
          className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium hover:bg-muted transition-colors shrink-0"
        >
          <PenLine className="size-3.5" />
          {data?.signed ? "Re-sign" : "Sign"}
        </button>
      )}

      <SignAndPinModal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={`Sign ${chartLabel} Org Chart`}
        confirmLabel="Sign"
        onConfirm={handleConfirm}
      />
    </div>
  );
}
