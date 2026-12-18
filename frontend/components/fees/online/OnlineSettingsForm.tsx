"use client";

/**
 * Fees → Configuration → Online payments: the gateway and its keys, who
 * bears the gateway's charge, the smallest amount, whether bill and
 * reminder emails carry a "Pay online" link, and the two accounts the
 * payments are booked with (the Online payments journal, whose debit
 * account is the clearing account, and the gateway charges account).
 *
 * The secret key is never sent back: the form shows whether one is set and
 * its last four characters; typing a new one replaces it. "Check keys" asks
 * the gateway whether it accepts them. Switching on is refused, with the
 * reasons, until everything above is set.
 */

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, KeyRound, Wand2 } from "lucide-react";

import { AccessDenied } from "@/components/shared/AccessDenied";
import { Chatter } from "@/components/shared/Chatter/Chatter";
import { ConfirmDialog } from "@/components/shared/ConfirmDialog";
import { PermissionGate } from "@/components/shared/PermissionGate";
import { SearchableSelect } from "@/components/shared/SearchableSelect";
import {
  CheckField,
  ErpInput,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
  StatusPill,
} from "@/components/erp";
import { useSettings } from "@/context/settings-context";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { formatMoney } from "@/lib/fees";
import {
  OPAY_LIMITS,
  SETTINGS_RES_MODEL,
  amountProblem,
  checkOnlineKeys,
  chargeFor,
  getOnlineOptions,
  getOnlineSettings,
  padAmount,
  setupOnlineAccounts,
  updateOnlineSettings,
  type CheckKeysResult,
  type OnlineSettings,
  type Provider,
} from "@/lib/online-payments";
import { queryKeys } from "@/lib/query-keys";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useAppPermissions } from "@/lib/use-app-permissions";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";

import { ErrorBanner, FieldError } from "../FeesShared";

interface Values {
  enabled: boolean;
  provider: Provider;
  public_key: string;
  secret_key: string;
  clear_secret_key: boolean;
  payer_bears_charge: boolean;
  charge_percent: string;
  minimum_amount: string;
  pay_links_in_emails: boolean;
  journal_id: string;
  charges_account_id: string;
}

function valuesFrom(s: OnlineSettings): Values {
  return {
    enabled: s.enabled,
    provider: s.provider,
    public_key: s.public_key ?? "",
    secret_key: "",
    clear_secret_key: false,
    payer_bears_charge: s.payer_bears_charge,
    charge_percent: s.charge_percent.toFixed(2),
    minimum_amount: s.minimum_amount.toFixed(2),
    pay_links_in_emails: s.pay_links_in_emails,
    journal_id: s.journal?.id ?? "",
    charges_account_id: s.charges_account?.id ?? "",
  };
}


function SettingsInner() {
  const { data, error } = useQuery({
    queryKey: queryKeys.fees.online.settings(),
    queryFn: getOnlineSettings,
  });
  if (error && !data) {
    return <ErrorBanner className="m-6">{formErrorFrom(error, "Couldn't load the online payment settings.")}</ErrorBanner>;
  }
  if (!data) {
    return (
      <div className="p-6">
        <div className="h-8 w-64 animate-pulse rounded bg-muted/40" />
      </div>
    );
  }
  return <SettingsFields initial={data} />;
}

function SettingsFields({ initial }: { initial: OnlineSettings }) {
  const queryClient = useQueryClient();
  const { formatDateTime } = useSettings();
  const canConfigure = useAppPermissions("fees").has("configure");
  const readOnly = !canConfigure;

  const [saved, setSaved] = useState(initial);
  const [values, setValues] = useState<Values>(() => valuesFrom(initial));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [checked, setChecked] = useState<CheckKeysResult | null>(null);
  const [copied, setCopied] = useState(false);
  const [confirmLive, setConfirmLive] = useState(false);

  const { data: options } = useQuery({
    queryKey: queryKeys.fees.online.options(),
    queryFn: getOnlineOptions,
    enabled: canConfigure,
  });
  const journalOptions = useMemo(() => {
    const list = [...(options?.journals ?? [])];
    if (saved.journal && !list.some((j) => j.id === saved.journal?.id)) list.push(saved.journal);
    return [{ value: "", label: "—" }, ...list.map((j) => ({ value: j.id, label: j.name }))];
  }, [options, saved.journal]);
  const accountOptions = useMemo(() => {
    const list = [...(options?.charges_accounts ?? [])];
    if (saved.charges_account && !list.some((a) => a.id === saved.charges_account?.id)) list.push(saved.charges_account);
    return [{ value: "", label: "—" }, ...list.map((a) => ({ value: a.id, label: a.name }))];
  }, [options, saved.charges_account]);

  const base = valuesFrom(saved);
  const dirty = JSON.stringify(values) !== JSON.stringify(base);
  const isPaystack = values.provider === "paystack";
  const typedLive = values.secret_key.startsWith("sk_live_");

  const adopt = (next: OnlineSettings) => {
    setSaved(next);
    setValues(valuesFrom(next));
    queryClient.setQueryData(queryKeys.fees.online.settings(), next);
    queryClient.invalidateQueries({ queryKey: queryKeys.fees.online.summary() });
    refreshChatter(SETTINGS_RES_MODEL, next.id);
  };

  const save = useMutation({
    mutationFn: () =>
      updateOnlineSettings({
        enabled: values.enabled,
        provider: values.provider,
        public_key: values.public_key.trim() || null,
        secret_key: values.secret_key.trim() || null,
        clear_secret_key: values.clear_secret_key,
        payer_bears_charge: values.payer_bears_charge,
        charge_percent: values.charge_percent || "0",
        minimum_amount: values.minimum_amount,
        pay_links_in_emails: values.pay_links_in_emails,
        journal_id: values.journal_id || null,
        charges_account_id: values.charges_account_id || null,
      }),
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      setChecked(null);
      toast("Saved");
      adopt(next);
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the online payment settings."));
    },
  });

  const setup = useMutation({
    mutationFn: setupOnlineAccounts,
    onSuccess: (next) => {
      setFormError(null);
      toast("Accounts set up");
      // Keep what is being typed; take the two accounts from the server.
      setSaved(next);
      setValues((prev) => ({
        ...prev,
        journal_id: next.journal?.id ?? "",
        charges_account_id: next.charges_account?.id ?? "",
      }));
      queryClient.setQueryData(queryKeys.fees.online.settings(), next);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.online.options() });
    },
    onError: (err) => setFormError(formErrorFrom(err, "Couldn't set up the accounts.")),
  });

  const check = useMutation({
    mutationFn: checkOnlineKeys,
    onSuccess: (res) => {
      setChecked(res);
      queryClient.invalidateQueries({ queryKey: queryKeys.fees.online.settings() });
    },
    onError: (err) => setChecked({ ok: false, message: formErrorFrom(err, "Couldn't check the keys.") ?? "Couldn't check the keys.", test_mode: false }),
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !save.isPending);

  const set = <K extends keyof Values>(field: K, value: Values[K]) => {
    setValues((prev) => ({ ...prev, [field]: value }));
    setErrors((prev) => clearField(prev, field));
  };

  const validate = (): boolean => {
    const next: FieldErrors = {};
    const pctText = values.charge_percent.trim() || "0";
    const pct = Number(pctText);
    if (Number.isNaN(pct) || !/^-?(\d+(\.\d*)?|\.\d+)$/.test(pctText)) next.charge_percent = "Charge must be a number, such as 1.95.";
    else if (pct < 0) next.charge_percent = "Charge can't be negative.";
    else if (/\.\d{3,}$/.test(pctText)) next.charge_percent = "Charge can have at most 2 decimal places.";
    else if (pct > OPAY_LIMITS.maxPercent) next.charge_percent = `Charge must be ${OPAY_LIMITS.maxPercent}% or less.`;
    const minProblem = amountProblem(values.minimum_amount, "Smallest amount");
    if (minProblem) next.minimum_amount = minProblem;
    else if (!(Number(values.minimum_amount) > 0)) next.minimum_amount = "Smallest amount must be more than 0.";
    if (isPaystack && values.secret_key && !/^sk_(test|live)_/.test(values.secret_key.trim())) {
      next.secret_key = "A Paystack secret key starts with sk_test_ or sk_live_.";
    }
    if (isPaystack && values.public_key && !/^pk_(test|live)_/.test(values.public_key.trim())) {
      next.public_key = "A Paystack public key starts with pk_test_ or pk_live_.";
    }
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (readOnly || !validate()) return;
    // Live keys take real money: say so before they are saved.
    if (typedLive) {
      setConfirmLive(true);
      return;
    }
    save.mutate();
  };

  const discard = () =>
    guard(() => {
      setValues(valuesFrom(saved));
      setErrors({});
      setFormError(null);
    });

  const copyWebhook = async () => {
    try {
      await navigator.clipboard.writeText(saved.webhook_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      toast("Couldn't copy: select the address and copy it", "error");
    }
  };

  const example = 100;
  const exampleCharge = chargeFor(example, Number(values.charge_percent || "0"), values.payer_bears_charge);
  const providerOptions = saved.providers.map((p) => ({ value: p.value, label: p.label }));

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <PageHeader
        crumbs={[{ label: "Fees", href: "/fees" }]}
        title="Online payments"
        status={
          saved.ready ? (
            <StatusPill tone="good">{saved.test_mode ? "On · test mode" : "On"}</StatusPill>
          ) : saved.enabled ? (
            <StatusPill tone="warn">On, not ready</StatusPill>
          ) : (
            <StatusPill tone="neutral">Off</StatusPill>
          )
        }
        actions={
          !readOnly ? (
            <div className="flex flex-wrap items-center gap-2">
              <GhostButton onClick={discard} disabled={!dirty} title={!dirty ? "Nothing has changed yet" : undefined}>
                Discard
              </GhostButton>
              <PrimaryButton
                type="submit"
                disabled={save.isPending || !dirty}
                title={!dirty ? "Nothing has changed yet" : undefined}
              >
                {save.isPending ? "Saving…" : "Save changes"}
              </PrimaryButton>
            </div>
          ) : undefined
        }
      />
      <div className="flex-1 overflow-y-auto">
        {formError && <ErrorBanner className="mx-6 mt-6">{formError}</ErrorBanner>}
        {saved.problems.length > 0 && (
          <div className="mx-6 mt-6 rounded-lg border border-amber-300/60 bg-amber-50 px-4 py-3 text-sm text-amber-900 dark:border-amber-500/30 dark:bg-amber-500/10 dark:text-amber-200">
            <p className="font-medium">Before families can pay online:</p>
            <ul className="mt-1 list-disc pl-5">
              {saved.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </div>
        )}

        <FormSection heading="Gateway" columns={2}>
          <CheckField
            className="md:col-span-2"
            label="Take payments online"
            help="Families see Pay online on the portal and in emailed bills; applicants pay the application fee from their status page."
            checked={values.enabled}
            disabled={readOnly}
            onChange={(v) => set("enabled", v)}
          />
          <FieldError message={errors.enabled} />
          <Field label="Provider" htmlFor="opay-provider" required>
            <SearchableSelect
              id="opay-provider"
              value={values.provider}
              onChange={(v) => set("provider", (v || "paystack") as Provider)}
              options={providerOptions}
              placeholder="Paystack"
              searchPlaceholder="Search…"
              disabled={readOnly}
            />
            <FieldError message={errors.provider} />
          </Field>
          {isPaystack ? (
            <>
              <Field
                label="Public key"
                htmlFor="opay-public"
                help="From Paystack's dashboard, Settings → API Keys & Webhooks. Starts with pk_test_ or pk_live_."
              >
                <ErpInput
                  id="opay-public"
                  autoComplete="off"
                  spellCheck={false}
                  maxLength={OPAY_LIMITS.key}
                  value={values.public_key}
                  disabled={readOnly}
                  onChange={(e) => set("public_key", e.target.value.trim())}
                />
                <FieldError message={errors.public_key} />
              </Field>
              <Field
                label="Secret key"
                htmlFor="opay-secret"
                help={
                  saved.secret_key_set
                    ? `A key ending in ${saved.secret_key_hint ?? "…"} is set. Type a new one to replace it.`
                    : "Starts with sk_test_ (no real money) or sk_live_. It is stored encrypted and never shown again."
                }
              >
                <ErpInput
                  id="opay-secret"
                  type="password"
                  autoComplete="new-password"
                  spellCheck={false}
                  maxLength={OPAY_LIMITS.key}
                  placeholder={saved.secret_key_set ? `•••• ${saved.secret_key_hint ?? ""}` : ""}
                  value={values.secret_key}
                  disabled={readOnly || values.clear_secret_key}
                  onChange={(e) => set("secret_key", e.target.value.trim())}
                />
                <FieldError message={errors.secret_key} />
                {saved.secret_key_set && !readOnly && (
                  <CheckField
                    className="mt-2"
                    label="Remove the secret key"
                    checked={values.clear_secret_key}
                    onChange={(v) => {
                      set("clear_secret_key", v);
                      if (v) set("secret_key", "");
                    }}
                  />
                )}
              </Field>
              <div className="flex flex-wrap items-center gap-3 md:col-span-2">
                {!readOnly && (
                  <GhostButton
                    onClick={() => check.mutate()}
                    disabled={check.isPending || !saved.secret_key_set || dirty}
                    title={
                      !saved.secret_key_set
                        ? "Save a secret key first"
                        : dirty
                          ? "Save your changes first"
                          : "Ask Paystack whether it accepts the saved key"
                    }
                  >
                    <KeyRound className="size-3.5" aria-hidden="true" />
                    {check.isPending ? "Checking…" : "Check keys"}
                  </GhostButton>
                )}
                {saved.secret_key_set && (
                  <StatusPill tone={saved.test_mode ? "info" : "warn"}>
                    {saved.test_mode ? "Test keys: no real money" : "Live keys: real money"}
                  </StatusPill>
                )}
                {checked ? (
                  <span className={checked.ok ? "text-[13px] text-emerald-700 dark:text-emerald-400" : "text-[13px] text-destructive"}>
                    {checked.message}
                  </span>
                ) : saved.keys_checked_at ? (
                  <span className="text-[13px] text-muted-foreground">
                    Last checked {formatDateTime(saved.keys_checked_at)}
                  </span>
                ) : null}
              </div>
              <Field
                className="md:col-span-2"
                label="Webhook address"
                help="Paste this into Paystack's dashboard, Settings → API Keys & Webhooks → Webhook URL. Paystack tells the school about each payment through it."
              >
                <div className="flex flex-wrap items-center gap-2">
                  <code className="min-w-0 max-w-full truncate rounded bg-muted px-2 py-1 text-xs" title={saved.webhook_url}>
                    {saved.webhook_url}
                  </code>
                  <GhostButton onClick={() => void copyWebhook()} title="Copy the webhook address">
                    {copied ? <Check className="size-3.5" aria-hidden="true" /> : <Copy className="size-3.5" aria-hidden="true" />}
                    {copied ? "Copied" : "Copy"}
                  </GhostButton>
                </div>
              </Field>
            </>
          ) : (
            <p className="text-[13px] text-muted-foreground md:col-span-2">
              The sandbox takes no money: its payment page has a Pay and a Decline button. It is only offered on a
              development server.
            </p>
          )}
        </FormSection>

        <FormSection heading="Paying" columns={2}>
          <CheckField
            className="md:col-span-2"
            label="The payer pays the gateway's charge"
            help="Off: the school bears it and the gateway's charge is booked as an expense when the payout is recorded."
            checked={values.payer_bears_charge}
            disabled={readOnly}
            onChange={(v) => set("payer_bears_charge", v)}
          />
          <Field
            label="Gateway charge (%)"
            htmlFor="opay-percent"
            help={
              values.payer_bears_charge
                ? `A ${formatMoney(example, saved.currency)} payment then costs the payer ${formatMoney(example + exampleCharge, saved.currency)}.`
                : "Used only when the payer pays the charge. Paystack's Ghana rate is 1.95%."
            }
          >
            <ErpInput
              id="opay-percent"
              inputMode="decimal"
              className="w-32"
              value={values.charge_percent}
              disabled={readOnly}
              onChange={(e) => set("charge_percent", e.target.value)}
            />
            <FieldError message={errors.charge_percent} />
          </Field>
          <Field label={`Smallest amount (${saved.currency})`} htmlFor="opay-min" required>
            <ErpInput
              id="opay-min"
              inputMode="decimal"
              className="w-40"
              value={values.minimum_amount}
              disabled={readOnly}
              onChange={(e) => set("minimum_amount", e.target.value)}
              onBlur={() => set("minimum_amount", padAmount(values.minimum_amount))}
            />
            <FieldError message={errors.minimum_amount} />
          </Field>
          <CheckField
            className="md:col-span-2"
            label="Put a Pay online link in bill and reminder emails"
            help="The link opens a page for that one bill, without signing in. It works for 60 days."
            checked={values.pay_links_in_emails}
            disabled={readOnly}
            onChange={(v) => set("pay_links_in_emails", v)}
          />
        </FormSection>

        <FormSection heading="Accounts" columns={2}>
          <p className="text-[13px] text-muted-foreground md:col-span-2">
            A payment is booked in the Online payments journal: its debit account is the clearing account, money the
            gateway holds for the school until it pays it out. Recording a payout moves it to the bank and books the
            gateway&apos;s charges.
            {saved.clearing_account && <> Clearing account: {saved.clearing_account.name}.</>}
          </p>
          <Field label="Online payments journal" htmlFor="opay-journal" required>
            <SearchableSelect
              id="opay-journal"
              value={values.journal_id}
              onChange={(v) => set("journal_id", v)}
              options={journalOptions}
              placeholder="—"
              searchPlaceholder="Search journals…"
              disabled={readOnly}
            />
            <FieldError message={errors.journal_id} />
          </Field>
          <Field label="Gateway charges account" htmlFor="opay-charges" required>
            <SearchableSelect
              id="opay-charges"
              value={values.charges_account_id}
              onChange={(v) => set("charges_account_id", v)}
              options={accountOptions}
              placeholder="—"
              searchPlaceholder="Search accounts…"
              disabled={readOnly}
            />
            <FieldError message={errors.charges_account_id} />
          </Field>
          {!readOnly && (!saved.journal || !saved.charges_account) && (
            <div className="md:col-span-2">
              <GhostButton onClick={() => setup.mutate()} disabled={setup.isPending}>
                <Wand2 className="size-3.5" aria-hidden="true" />
                {setup.isPending ? "Setting up…" : "Set up online payment accounts"}
              </GhostButton>
              <p className="mt-1 text-xs text-muted-foreground">
                Adds 1180 Online payments clearing, 6180 Payment gateway charges and an Online payments (OPAY) journal
                where the chart has none, and fills them in here.
              </p>
            </div>
          )}
        </FormSection>

        <div className="border-t border-border px-6 py-5">
          <Chatter resModel={SETTINGS_RES_MODEL} resId={saved.id} />
        </div>
      </div>
      {dialog}
      <ConfirmDialog
        open={confirmLive}
        title="Save live keys?"
        message="With live keys, payments take real money from families' Mobile Money wallets and cards. Check that the webhook address is set in Paystack before switching on."
        confirmLabel="Save live keys"
        pending={save.isPending}
        onConfirm={() => {
          setConfirmLive(false);
          save.mutate();
        }}
        onCancel={() => setConfirmLive(false)}
      />
    </form>
  );
}

export function OnlineSettingsForm() {
  return (
    <PermissionGate appId="fees" action="read" fallback={<AccessDenied />}>
      <SettingsInner />
    </PermissionGate>
  );
}
