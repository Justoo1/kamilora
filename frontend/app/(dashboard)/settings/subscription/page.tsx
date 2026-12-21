"use client";

/**
 * Settings → Subscription (school administrators): where the school stands
 * with the people who run the server (backend `GET /tenants/my`): its state,
 * its plan and changing it, its use against the plan's limits, its invoices
 * (PDF, pay online), the bank details for a transfer, support access, its
 * full export and the history it is shown. Open even while the school is read-only or switched off. The
 * payment page brings the administrator back with `?payment=<reference>`.
 */

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  Banknote,
  CreditCard,
  FileText,
  History,
  LifeBuoy,
  Loader2,
  Package,
  Gauge,
} from "lucide-react";

import { SettingsSection } from "@/components/settings/SettingsSection";
import { GhostButton, PageHeader, PrimaryButton, StatusPill } from "@/components/erp";
import { ExportList, SupportAccess } from "@/components/tenants/SchoolData";
import {
  BankDetailsBlock,
  InvoiceList,
  PaymentNotice,
  PlanChangeDialog,
} from "@/components/tenants/SubscriptionBilling";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { formErrorFrom } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import {
  PERIOD_LABELS,
  STATE_TONES,
  exportPending,
  getMySubscription,
  myExportFile,
  requestMyExport,
  priceText,
  usageText,
  type MySubscription,
} from "@/lib/tenants";

const CRUMBS = [{ label: "Settings", href: "/settings" }];

function stateLine(sub: MySubscription, formatDate: (iso: string) => string): string {
  const until = sub.covered_until ? formatDate(sub.covered_until) : null;
  switch (sub.state) {
    case "trial":
      if (!until) return "Your school is on a free trial.";
      return sub.days_left !== null && sub.days_left <= 0
        ? `Your free trial ends today (${until}).`
        : `Your free trial runs until ${until}${sub.days_left !== null ? `: ${sub.days_left} day${sub.days_left === 1 ? "" : "s"} left` : ""}.`;
    case "active":
      return until ? `Paid until ${until}.` : "Your school's account is active.";
    case "read_only":
      return "Your school is read-only: everyone can sign in and look things up, but nothing can be saved until the subscription is paid. The family portal and the website keep working.";
    case "off":
      return "Your school's account is switched off. Nothing has been deleted: paying turns everything back on at once.";
    case "closed":
      return sub.delete_after
        ? `Your school's account is closed. Its data is kept until ${formatDate(sub.delete_after)} and then deleted for good: export it before then.`
        : "Your school's account is closed.";
  }
}

function UsageRow({ label, used, limit }: { label: string; used: number | string; limit: number | null }) {
  const over = limit !== null && Number(used) >= limit;
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <p className="text-sm text-foreground">{label}</p>
      <p className={over ? "text-sm font-medium text-amber-700 dark:text-amber-400" : "text-sm text-muted-foreground"}>
        {usageText(used, limit)}
        {limit === null && <span className="ml-1 text-xs">(no limit)</span>}
      </p>
    </div>
  );
}

/** The note about a payment just made, from `?payment=`. */
function PaymentFromQuery() {
  const reference = useSearchParams().get("payment");
  return reference ? <PaymentNotice key={reference} reference={reference} /> : null;
}

function SubscriptionPage() {
  const router = useRouter();
  const { state } = useAuth();
  const { formatDate, formatDateTime } = useSettings();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;
  const [changing, setChanging] = useState(0);

  useEffect(() => {
    if (state.status === "authenticated" && !state.user.is_admin) router.replace("/apps");
  }, [state, router]);

  const queryClient = useQueryClient();
  const { data: sub, error, isLoading } = useQuery({
    queryKey: queryKeys.tenants.my(),
    queryFn: getMySubscription,
    enabled: isAdmin,
    // While an export is being made, ask again until it is ready.
    refetchInterval: (query) => (exportPending(query.state.data?.exports ?? []) ? 5000 : false),
  });
  const exportNow = useMutation({
    mutationFn: requestMyExport,
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.tenants.my(), data);
      toast("Export asked for");
    },
  });

  if (!isAdmin || isLoading) {
    return (
      <div className="flex h-full items-center justify-center text-muted-foreground">
        <Loader2 className="size-5 animate-spin" aria-label="Loading" />
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title="Subscription"
        status={sub ? <StatusPill tone={STATE_TONES[sub.state]}>{sub.state_label}</StatusPill> : undefined}
      />
      <div className="min-h-0 flex-1 overflow-auto">
        <div className="max-w-3xl space-y-3 px-4 py-5 sm:px-6">
          {error && (
            <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive">
              {formErrorFrom(error, "Couldn't load the subscription.")}
            </p>
          )}
          {isAdmin && <PaymentFromQuery />}
          {sub && (
            <>
              <SettingsSection icon={CreditCard} title="Your account">
                <div className="space-y-2 py-3">
                  <p className="text-sm text-foreground">{stateLine(sub, formatDate)}</p>
                  {sub.state_reason && sub.state !== "active" && sub.state !== "trial" && (
                    <p className="text-xs text-muted-foreground">Reason: {sub.state_reason}</p>
                  )}
                  {sub.support_until && (
                    <p className="text-xs text-muted-foreground">
                      Support access is on until {formatDateTime(sub.support_until)}.
                    </p>
                  )}
                </div>
              </SettingsSection>

              <SettingsSection icon={Package} title="Plan">
                {sub.plan ? (
                  <div className="space-y-1 py-3">
                    <p className="text-sm font-medium text-foreground">{sub.plan.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {priceText(sub.plan)}
                      {!sub.plan.is_free && ` (${PERIOD_LABELS[sub.plan.period_months] ?? ""})`}
                    </p>
                    {sub.plan.description && (
                      <p className="whitespace-pre-line text-xs text-muted-foreground">{sub.plan.description}</p>
                    )}
                    {sub.next_plan && (
                      <p className="text-xs text-muted-foreground">
                        From the next period: <span className="font-medium text-foreground">{sub.next_plan.name}</span>.
                      </p>
                    )}
                    {sub.state !== "closed" && sub.plans.length > 1 && (
                      <div className="pt-2">
                        <GhostButton onClick={() => setChanging((n) => n + 1)}>Change plan</GhostButton>
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="py-3 text-sm text-muted-foreground">
                    Your school has no plan: nothing is limited and nothing is billed.
                  </p>
                )}
              </SettingsSection>

              <SettingsSection icon={Gauge} title="Use" description="Counted now, against your plan's limits">
                <UsageRow label="Active students" used={sub.usage.students} limit={sub.usage.max_students} />
                <UsageRow label="Staff accounts (invitations included)" used={sub.usage.staff} limit={sub.usage.max_staff} />
                <UsageRow label="Stored files (MB)" used={sub.usage.storage_mb} limit={sub.usage.max_storage_mb} />
              </SettingsSection>

              {sub.plan && (
                <SettingsSection icon={FileText} title="Invoices" description="Issued before each period starts">
                  <InvoiceList invoices={sub.invoices} canPayOnline={sub.can_pay_online} />
                </SettingsSection>
              )}

              {sub.plan && !sub.plan.is_free && (
                <SettingsSection icon={Banknote} title="Paying by bank transfer">
                  <BankDetailsBlock details={sub.bank_details} />
                </SettingsSection>
              )}

              {sub.state !== "closed" && (
                <SettingsSection icon={LifeBuoy} title="Support access">
                  <SupportAccess sub={sub} />
                </SettingsSection>
              )}

              <SettingsSection
                icon={Archive}
                title="Export your data"
                description="Everything your school holds: a CSV file per table and every stored file, in one zip"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 pt-3">
                  <p className="text-xs text-muted-foreground">Made in the background; each one can be downloaded for 7 days.</p>
                  <PrimaryButton
                    onClick={() => exportNow.mutate()}
                    disabled={exportNow.isPending || exportPending(sub.exports)}
                    title={exportPending(sub.exports) ? "An export is being made" : undefined}
                  >
                    {exportNow.isPending && <Loader2 className="size-4 animate-spin" aria-hidden="true" />}
                    Export everything
                  </PrimaryButton>
                </div>
                {exportNow.error && (
                  <p role="alert" className="pt-2 text-sm text-destructive">
                    {formErrorFrom(exportNow.error, "Couldn't ask for the export.")}
                  </p>
                )}
                <ExportList exports={sub.exports} fetchFile={myExportFile} fileStem="school" />
              </SettingsSection>

              <SettingsSection icon={History} title="History">
                {sub.events.length === 0 ? (
                  <p className="py-3 text-sm text-muted-foreground">Nothing yet.</p>
                ) : (
                  <ul className="divide-y divide-border">
                    {sub.events.map((e) => (
                      <li key={e.id} className="py-2.5">
                        <p className="text-sm text-foreground">{e.body}</p>
                        <p className="text-xs text-muted-foreground">
                          {e.created_at ? formatDateTime(e.created_at) : ""}
                          {e.actor_name ? ` · ${e.actor_name}` : ""}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </SettingsSection>
            </>
          )}
        </div>
      </div>
      {sub && changing > 0 && (
        <PlanChangeDialog key={changing} sub={sub} open onClose={() => setChanging(0)} />
      )}
    </div>
  );
}

export default function Page() {
  // useSearchParams needs a Suspense boundary.
  return (
    <Suspense fallback={null}>
      <SubscriptionPage />
    </Suspense>
  );
}
