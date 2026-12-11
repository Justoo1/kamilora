"use client";

/**
 * Create a study.
 *
 * A study is created during an enquiry, long before most of its design is
 * known, so the only required field is a title. The three that compose a study
 * number are offered here because setting them early is what lets the number be
 * generated the moment the study is won — but they stay optional, because
 * refusing to record an enquiry for want of a species is how work ends up in
 * someone's inbox instead of in the system.
 *
 * The sale order is the exception worth explaining. A study originates from a
 * **confirmed** order, and takes its client and its agreed value from it rather
 * than having them typed in twice. Only confirmed orders are offered: a draft
 * quotation's value and even its customer can still change, and a study derived
 * from one would be derived from a guess.
 *
 * The derivation is a default, not a lock — both fields stay editable on the
 * study afterwards.
 */

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertCircle, FileText } from "lucide-react";
import { AccessDenied } from "@/components/shared/AccessDenied";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { fetchSaleOrders } from "@/lib/sales";
import {
  createStudy,
  fetchReferenceValues,
  formatMoney,
  type ReferenceDomain,
  type ReferenceValue,
} from "@/lib/study-radar";

/** The three reference lists a study number is composed from (spec 5.2). */
const NUMBER_PARTS: { domain: ReferenceDomain; label: string; key: string }[] = [
  { domain: "study_code", label: "Study Code", key: "study_code_id" },
  { domain: "site", label: "Site", key: "site_id" },
  { domain: "species", label: "Species", key: "species_id" },
];

function Select({
  id,
  label,
  options,
  value,
  onChange,
}: {
  id: string;
  label: string;
  options: ReferenceValue[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-muted-foreground mb-1">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full h-9 rounded-md border border-border bg-background px-3 text-sm"
      >
        <option value="">—</option>
        {options.map((option) => (
          <option key={option.id} value={option.id}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function NewStudyForm() {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [isGlp, setIsGlp] = useState(false);
  const [design, setDesign] = useState<Record<string, string>>({});
  const [saleOrderId, setSaleOrderId] = useState("");
  const [error, setError] = useState<string | null>(null);

  const { data: references = [] } = useQuery({
    queryKey: queryKeys.studyRadar.config.referenceValues(),
    queryFn: () => fetchReferenceValues(),
    staleTime: 5 * 60 * 1000,
  });

  // Confirmed and flagged `study_sale` only. Offering a draft would let
  // somebody pick an order whose value the study would then be built on
  // before it was agreed; offering a plain order would let a normal sale get
  // attached to a study by accident, with no Invoice Schedule to build its
  // billing schedule from.
  const { data: orders } = useQuery({
    // Its own picker key, not a studies-list key: invalidating a study must not
    // drop the order list, and the two are not the same data.
    queryKey: queryKeys.studyRadar.orderPicker(),
    queryFn: () => fetchSaleOrders({ state: "sale", study_sale: true, size: 100 }),
    staleTime: 60 * 1000,
  });
  const confirmedOrders = orders?.items ?? [];
  const chosenOrder = confirmedOrders.find((o) => o.id === saleOrderId);

  const create = useMutation({
    mutationFn: () =>
      createStudy({
        title: title.trim(),
        is_glp: isGlp,
        sale_order_id: saleOrderId || undefined,
        // Only send what was actually chosen: an empty string is not a UUID,
        // and sending one would turn a blank dropdown into a 422.
        design: Object.fromEntries(
          Object.entries(design).filter(([, value]) => value !== ""),
        ),
      }),
    onSuccess: (study) => router.push(`/study-radar/studies/${study.id}`),
    onError: (err) =>
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : "Could not create the study.",
      ),
  });

  return (
    /* `min-h-full`: the form is taller than the viewport on a small screen, and
     *  a page capped at viewport height leaves its overflow to chance. */
    <div className="flex flex-col min-h-full">
      <div className="flex items-center justify-between px-4 py-2 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-2 text-sm">
          <Link
            href="/study-radar/studies"
            className="text-muted-foreground hover:text-primary"
          >
            Studies
          </Link>
          <span className="text-muted-foreground">/</span>
          <span className="text-foreground font-medium">New study</span>
        </div>
      </div>

      <form
        className="p-6 max-w-3xl space-y-6"
        onSubmit={(e) => {
          e.preventDefault();
          setError(null);
          if (title.trim()) create.mutate();
        }}
      >
        <div>
          <label
            htmlFor="sr-new-title"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Study Title <span className="text-destructive">*</span>
          </label>
          <Input
            id="sr-new-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            autoFocus
            placeholder="e.g. 28-day repeat dose oral toxicity in rats"
            className="h-11 text-base"
          />
        </div>

        <div>
          <h2 className="text-sm font-semibold text-foreground mb-1">
            Sale order
          </h2>
          <div className="border-b border-border mb-4" />
          <label
            htmlFor="sr-new-order"
            className="block text-xs font-medium text-muted-foreground mb-1"
          >
            Confirmed order
          </label>
          <select
            id="sr-new-order"
            value={saleOrderId}
            onChange={(e) => setSaleOrderId(e.target.value)}
            className="h-9 w-full rounded-md border border-border bg-background px-2 text-sm"
          >
            <option value="">None yet — this is an enquiry</option>
            {confirmedOrders.map((order) => (
              <option key={order.id} value={order.id}>
                {order.name ?? "Unnamed"} — {order.partner_name} (
                {formatMoney(order.amount_total, order.currency)})
              </option>
            ))}
          </select>

          {chosenOrder ? (
            /* Shown before the study is created, not after: the client and the
               value are derived, and somebody should see what they are getting
               rather than discover it on the detail page. */
            <div className="mt-3 flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-sm">
              <FileText className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div>
                <p className="text-foreground">
                  Client{" "}
                  <span className="font-medium">{chosenOrder.partner_name}</span>
                  , base value{" "}
                  <span className="font-medium tabular-nums">
                    {formatMoney(chosenOrder.amount_total, chosenOrder.currency)}
                  </span>
                </p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  Both are taken from the order. Either can be changed on the
                  study afterwards — work placed through an agent is billed to
                  somebody other than the order&apos;s customer often enough to
                  need that.
                </p>
              </div>
            </div>
          ) : (
            <p className="mt-2 text-xs text-muted-foreground">
              Only confirmed orders are listed. A study takes its client and its
              agreed value from the order, so both have to have stopped moving
              first. An enquiry can be recorded without one and attached later.
            </p>
          )}
        </div>

        <div>
          <h2 className="text-sm font-semibold text-foreground mb-1">
            Study number parts
          </h2>
          <div className="border-b border-border mb-4" />
          <p className="text-xs text-muted-foreground mb-4">
            Optional now. The study number is generated when the study is won,
            and needs all three by then.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            {NUMBER_PARTS.map((part) => (
              <Select
                key={part.key}
                id={`sr-new-${part.key}`}
                label={part.label}
                options={references.filter((r) => r.domain === part.domain)}
                value={design[part.key] ?? ""}
                onChange={(value) =>
                  setDesign((d) => ({ ...d, [part.key]: value }))
                }
              />
            ))}
          </div>
        </div>

        <label className="flex items-center gap-2 text-sm text-foreground">
          <input
            type="checkbox"
            checked={isGlp}
            onChange={(e) => setIsGlp(e.target.checked)}
            className="accent-primary"
          />
          This is a GLP study
        </label>

        {error && (
          <div className="flex items-start gap-2 rounded-md border border-destructive/40 bg-destructive/10 p-3 text-sm text-destructive">
            <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="flex items-center gap-2 pt-2">
          <Button type="submit" disabled={!title.trim() || create.isPending}>
            {create.isPending ? "Creating…" : "Create study"}
          </Button>
          <Button type="button" variant="outline" asChild>
            <Link href="/study-radar/studies">Cancel</Link>
          </Button>
        </div>
      </form>
    </div>
  );
}

export default function NewStudyPage() {
  return (
    <PermissionGate appId="study_radar" action="create" fallback={<AccessDenied />}>
      <NewStudyForm />
    </PermissionGate>
  );
}
