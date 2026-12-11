"use client";

import { useState, useEffect, useMemo, useRef } from "react";
import { Save, Bell, Lock, Globe, Building2, Loader2, Check, KeyRound } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { SignaturePinDialog } from "@/components/shared/SignaturePinDialog";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAuth } from "@/context/auth-context";
import { useSettings } from "@/context/settings-context";
import { getTimezones, formatTimezoneLabel } from "@/lib/timezones";
import { PRODUCT_NAME } from "@/lib/product";

// ── Local-only settings key ───────────────────────────────────────────────────
const LOCAL_KEY = "kamilora_general_settings";

type LocalSettings = {
  twoFactor: boolean;
  auditLog: boolean;
  emailNotifs: boolean;
  taskReminders: boolean;
  systemAlerts: boolean;
};

const DEFAULT_LOCAL: LocalSettings = {
  twoFactor: false,
  auditLog: true,
  emailNotifs: true,
  taskReminders: true,
  systemAlerts: true,
};

function loadLocal(): LocalSettings {
  try {
    const raw = localStorage.getItem(LOCAL_KEY);
    if (!raw) return DEFAULT_LOCAL;
    return { ...DEFAULT_LOCAL, ...JSON.parse(raw) };
  } catch {
    return DEFAULT_LOCAL;
  }
}

// ── Toggle Switch ─────────────────────────────────────────────────────────────

function Toggle({
  checked,
  onChange,
  disabled,
  "aria-label": ariaLabel,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  "aria-label"?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel}
      onClick={() => !disabled && onChange(!checked)}
      disabled={disabled}
      className={cn(
        "relative inline-flex h-5 w-9 shrink-0 rounded-full border-2 border-transparent",
        "transition-colors duration-200 focus-visible:outline-none",
        disabled ? "cursor-not-allowed opacity-50" : "cursor-pointer",
        checked ? "bg-primary" : "bg-muted"
      )}
    >
      <span
        className={cn(
          "pointer-events-none inline-block size-4 rounded-full bg-white shadow-sm",
          "transition-transform duration-200",
          checked ? "translate-x-4" : "translate-x-0"
        )}
      />
    </button>
  );
}

// ── Section ───────────────────────────────────────────────────────────────────

function Section({
  icon: Icon,
  title,
  description,
  children,
}: {
  icon: React.ElementType;
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border bg-card overflow-hidden">
      <div className="flex items-center gap-3 px-5 py-4 border-b border-border bg-muted/20">
        <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/8">
          <Icon className="size-4 text-primary" />
        </div>
        <div>
          <p className="text-sm font-semibold text-foreground">{title}</p>
          <p className="text-xs text-muted-foreground">{description}</p>
        </div>
      </div>
      <div className="p-5 space-y-4">{children}</div>
    </div>
  );
}

// ── Setting Row ───────────────────────────────────────────────────────────────

function SettingRow({
  label,
  description,
  children,
}: {
  label: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-6 py-2">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-foreground">{label}</p>
        {description && (
          <p className="text-xs text-muted-foreground mt-0.5">{description}</p>
        )}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function GeneralSettingsPage() {
  const { state } = useAuth();
  const isAdmin = state.status === "authenticated" && state.user.is_admin;
  const { settings, reloadSettings } = useSettings();

  // ── Backend-backed fields ─────────────────────────────────────────────────
  const [platformName, setPlatformName] = useState("");
  const [supportEmail, setSupportEmail] = useState("");
  const [timezone, setTimezone] = useState(settings.timezone);
  const timezones = useMemo(() => getTimezones(), []);
  const [language, setLanguage] = useState(settings.language);
  const [dateFormat, setDateFormat] = useState(settings.dateFormat);
  const [numberFormat, setNumberFormat] = useState(settings.numberFormat);
  const [decimalAccuracy, setDecimalAccuracy] = useState(settings.decimalAccuracy);

  const [pinOpen, setPinOpen] = useState(false);

  // ── Local-only fields ─────────────────────────────────────────────────────
  const [twoFactor, setTwoFactor] = useState(DEFAULT_LOCAL.twoFactor);
  const [auditLog, setAuditLog] = useState(DEFAULT_LOCAL.auditLog);
  const [emailNotifs, setEmailNotifs] = useState(DEFAULT_LOCAL.emailNotifs);
  const [taskReminders, setTaskReminders] = useState(DEFAULT_LOCAL.taskReminders);
  const [systemAlerts, setSystemAlerts] = useState(DEFAULT_LOCAL.systemAlerts);

  // ── Save state ────────────────────────────────────────────────────────────
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  // ── Server data fetch ─────────────────────────────────────────────────────
  const { data: generalData, isLoading: loadingData } = useQuery({
    queryKey: queryKeys.settings.general(),
    queryFn: () =>
      apiClient.get<{
        company_name?: string;
        email?: string;
        timezone?: string | null;
        language?: string | null;
        date_format?: string | null;
        number_format?: string | null;
        decimal_accuracy?: number | null;
      }>("/company/"),
    staleTime: 5 * 60 * 1000,
  });


  // ── Seed form fields from server data (once) ──────────────────────────────
  const seededRef = useRef(false);
  useEffect(() => {
    if (!generalData || seededRef.current) return;
    seededRef.current = true;
    setPlatformName(generalData.company_name ?? "");
    setSupportEmail(generalData.email ?? "");
    if (generalData.timezone)              setTimezone(generalData.timezone);
    if (generalData.language)              setLanguage(generalData.language);
    if (generalData.date_format)           setDateFormat(generalData.date_format);
    if (generalData.number_format)         setNumberFormat(generalData.number_format);
    if (generalData.decimal_accuracy != null) setDecimalAccuracy(generalData.decimal_accuracy);
  }, [generalData]);


  // ── Load local-only settings on mount ────────────────────────────────────
  useEffect(() => {
    const local = loadLocal();
    setTwoFactor(local.twoFactor);
    setAuditLog(local.auditLog);
    setEmailNotifs(local.emailNotifs);
    setTaskReminders(local.taskReminders);
    setSystemAlerts(local.systemAlerts);
  }, []);

  // ── Save handler ──────────────────────────────────────────────────────────
  async function handleSave() {
    setSaving(true);
    setSaveError(null);
    setSaved(false);

    try {
      // Persist backend-managed fields
      const form = new FormData();
      if (platformName.trim())  form.append("company_name",   platformName.trim());
      if (supportEmail.trim())  form.append("email",          supportEmail.trim());
      form.append("timezone",      timezone);
      form.append("language",      language);
      form.append("date_format",      dateFormat);
      form.append("number_format",    numberFormat);
      form.append("decimal_accuracy", String(decimalAccuracy));
      await apiClient.patchForm("/company/update", form);

      // Refresh SettingsContext so all consumers pick up the new values immediately
      reloadSettings();

      // Persist local-only toggles
      localStorage.setItem(LOCAL_KEY, JSON.stringify({
        twoFactor, auditLog, emailNotifs, taskReminders, systemAlerts,
      } satisfies LocalSettings));

      setSaved(true);
      setTimeout(() => setSaved(false), 2500);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save settings.");
    } finally {
      setSaving(false);
    }
  }

  const selectCn = cn(
    "w-full h-9 rounded-md border border-input bg-muted/30 px-3 text-sm",
    "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
    "disabled:cursor-not-allowed disabled:opacity-50",
  );

  return (
    <div className="flex flex-col h-full">
      {/* ── Header ──────────────────────────────────── */}
      <div className="flex items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>General</span>
        </div>
        <div className="flex items-center gap-2">
          {saveError && (
            <p className="text-xs text-destructive">{saveError}</p>
          )}
          {isAdmin && (
            <Button
              size="sm"
              onClick={handleSave}
              disabled={saving || loadingData}
              className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-white"
            >
              {saving ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : saved ? (
                <Check className="size-3.5" />
              ) : (
                <Save className="size-3.5" />
              )}
              {saved ? "Saved!" : "Save Changes"}
            </Button>
          )}
        </div>
      </div>
      {!isAdmin && (
        <div className="px-6 py-2 bg-muted/40 border-b border-border text-xs text-muted-foreground">
          You have read-only access. Contact an administrator to make changes.
        </div>
      )}

      {/* ── Scrollable content ────────────────────── */}
      <div className="flex-1 overflow-auto px-6 py-5 space-y-5 max-w-3xl">

        {/* Platform */}
        <Section
          icon={Building2}
          title="Platform"
          description="Basic platform identity and contact information"
        >
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Platform Name
              </label>
              <Input
                value={platformName}
                onChange={(e) => setPlatformName(e.target.value)}
                placeholder={loadingData ? "Loading…" : PRODUCT_NAME}
                disabled={loadingData || !isAdmin}
                className="h-9 text-sm bg-muted/30"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Support Email
              </label>
              <Input
                type="email"
                value={supportEmail}
                onChange={(e) => setSupportEmail(e.target.value)}
                placeholder={loadingData ? "Loading…" : "support@example.com"}
                disabled={loadingData || !isAdmin}
                className="h-9 text-sm bg-muted/30"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Default Timezone
              </label>
              <select
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                disabled={loadingData || !isAdmin}
                className={selectCn}
              >
                {timezones.map((tz) => (
                  <option key={tz} value={tz}>
                    {formatTimezoneLabel(tz)}
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
                Language
              </label>
              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                disabled={loadingData || !isAdmin}
                className={selectCn}
              >
                <option value="en_US">English (US)</option>
                <option value="en_GB">English (UK)</option>
                <option value="es">Spanish</option>
                <option value="fr">French</option>
              </select>
            </div>
          </div>
        </Section>

        {/* Security */}
        <Section
          icon={Lock}
          title="Security"
          description="Authentication and access control settings"
        >
          <SettingRow
            label="Two-Factor Authentication"
            description="Require 2FA for all users on login"
          >
            <Toggle checked={twoFactor} onChange={setTwoFactor} aria-label="Two-Factor Authentication" />
          </SettingRow>
          <div className="border-t border-border" />
          <SettingRow
            label="Audit Log"
            description="Track and record all user actions and system events"
          >
            <Toggle checked={auditLog} onChange={setAuditLog} aria-label="Audit Log" />
          </SettingRow>
          <div className="border-t border-border" />
          <SettingRow
            label="Signature PIN"
            description="Your 4–6 digit PIN for electronically signing submissions and approvals."
          >
            <Button variant="outline" size="sm" onClick={() => setPinOpen(true)}>
              <KeyRound className="size-3.5 mr-1.5" />
              Set / Change
            </Button>
          </SettingRow>
        </Section>

        <SignaturePinDialog open={pinOpen} onClose={() => setPinOpen(false)} />

        {/* Notifications */}
        <Section
          icon={Bell}
          title="Notifications"
          description="Configure system-wide notification preferences"
        >
          <SettingRow
            label="Email Notifications"
            description="Send email alerts for important events and actions"
          >
            <Toggle checked={emailNotifs} onChange={setEmailNotifs} aria-label="Email Notifications" />
          </SettingRow>
          <div className="border-t border-border" />
          <SettingRow
            label="Task Reminders"
            description="Remind users of upcoming due dates and assignments"
          >
            <Toggle checked={taskReminders} onChange={setTaskReminders} aria-label="Task Reminders" />
          </SettingRow>
          <div className="border-t border-border" />
          <SettingRow
            label="System Alerts"
            description="Notify administrators of system-level issues"
          >
            <Toggle checked={systemAlerts} onChange={setSystemAlerts} aria-label="System Alerts" />
          </SettingRow>
        </Section>

        {/* Localization */}
        <Section
          icon={Globe}
          title="Localization"
          description="Regional format settings — applied system-wide for all users"
        >
          <SettingRow
            label="Date Format"
            description="How dates are displayed across the platform"
          >
            <select
              value={dateFormat}
              onChange={(e) => setDateFormat(e.target.value)}
              disabled={loadingData || !isAdmin}
              className={cn(
                "h-8 rounded-md border border-input bg-muted/30 px-3 text-sm",
                "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                "disabled:cursor-not-allowed disabled:opacity-50",
              )}
            >
              <option value="MM/DD/YYYY">MM/DD/YYYY</option>
              <option value="DD/MM/YYYY">DD/MM/YYYY</option>
              <option value="YYYY-MM-DD">YYYY-MM-DD</option>
              <option value="DD-MON-YYYY">DD-MON-YYYY (08-SEP-2026)</option>
              <option value="MON-DD-YYYY">MON-DD-YYYY (SEP-08-2026)</option>
            </select>
          </SettingRow>
          <div className="border-t border-border" />
          <SettingRow
            label="Number Format"
            description="Thousands separator and decimal style"
          >
            <select
              value={numberFormat}
              onChange={(e) => setNumberFormat(e.target.value)}
              disabled={loadingData || !isAdmin}
              className={cn(
                "h-8 rounded-md border border-input bg-muted/30 px-3 text-sm",
                "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                "disabled:cursor-not-allowed disabled:opacity-50",
              )}
            >
              <option value="1,000.00">1,000.00</option>
              <option value="1.000,00">1.000,00</option>
              <option value="1 000.00">1 000.00</option>
            </select>
          </SettingRow>
          <div className="border-t border-border" />
          <SettingRow
            label="Decimal Accuracy"
            description="Number of decimal places shown on all amount fields"
          >
            <select
              value={decimalAccuracy}
              onChange={(e) => setDecimalAccuracy(Number(e.target.value))}
              disabled={loadingData || !isAdmin}
              className={cn(
                "h-8 rounded-md border border-input bg-muted/30 px-3 text-sm",
                "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                "disabled:cursor-not-allowed disabled:opacity-50",
              )}
            >
              <option value={0}>0 — Whole numbers</option>
              <option value={1}>1 — e.g. 1,234.5</option>
              <option value={2}>2 — e.g. 1,234.56 (default)</option>
              <option value={3}>3 — e.g. 1,234.567</option>
              <option value={4}>4 — e.g. 1,234.5678</option>
            </select>
          </SettingRow>
        </Section>

        {/* Synapse settings moved to Settings → Technical → Synapse. */}

      </div>
    </div>
  );
}
