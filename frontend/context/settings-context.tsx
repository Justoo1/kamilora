"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useAuth } from "./auth-context";
import { apiClient } from "@/lib/api-client";
import {
  DEFAULT_SETTINGS,
  formatDate,
  formatDateTime,
  formatTime,
  formatShortDate,
  formatNumber,
  type AppSettings,
} from "@/lib/format";

// ── Types ─────────────────────────────────────────────────────────────────────

type CompanySettingsResponse = {
  timezone?: string | null;
  language?: string | null;
  date_format?: string | null;
  number_format?: string | null;
  default_currency?: string | null;
  decimal_accuracy?: number | null;
  expiration_duration?: number | null;
  default_terms_and_conditions?: string | null;
};

type SettingsContextValue = {
  settings: AppSettings;
  defaultCurrency: string;
  decimalAccuracy: number;
  /** Default number of days after the order date a new quotation expires. */
  expirationDurationDays: number;
  /** Company-wide default terms and conditions text for new orders' notes. */
  defaultTermsAndConditions: string;
  /** Format a date-only ISO string per the admin's date format + timezone. */
  formatDate: (iso: string) => string;
  /** Format a full ISO timestamp (date + time) per the admin's settings. */
  formatDateTime: (iso: string) => string;
  /** Format a Date object as a clock time string (for the Topbar). */
  formatTime: (date: Date) => string;
  /** Format a Date as an abbreviated "Mon DD" string (for the Topbar). */
  formatShortDate: (date: Date) => string;
  /** Format a number using the admin's thousands/decimal separator style. */
  formatNumber: (n: number, opts?: Intl.NumberFormatOptions) => string;
  /** Re-fetch settings from /company/ — call after admin saves. */
  reloadSettings: () => void;
};

// ── Context ───────────────────────────────────────────────────────────────────

const SettingsContext = createContext<SettingsContextValue | null>(null);

// ── Remembered formats ────────────────────────────────────────────────────────
// The company's date, number and time-zone settings (nothing personal), kept
// so the offline pages show dates the same way with no connection.

const FORMATS_KEY = "kamilora_formats";

function rememberFormats(company: CompanySettingsResponse) {
  try {
    localStorage.setItem(
      FORMATS_KEY,
      JSON.stringify({
        timezone: company.timezone ?? DEFAULT_SETTINGS.timezone,
        language: company.language ?? DEFAULT_SETTINGS.language,
        dateFormat: company.date_format ?? DEFAULT_SETTINGS.dateFormat,
        numberFormat: company.number_format ?? DEFAULT_SETTINGS.numberFormat,
        decimalAccuracy: company.decimal_accuracy ?? DEFAULT_SETTINGS.decimalAccuracy,
      }),
    );
  } catch {
    /* Storage full or blocked: offline pages use the defaults. */
  }
}

function rememberedFormats(): AppSettings | null {
  try {
    const raw = localStorage.getItem(FORMATS_KEY);
    return raw ? { ...DEFAULT_SETTINGS, ...(JSON.parse(raw) as Partial<AppSettings>) } : null;
  } catch {
    return null;
  }
}

// ── Provider ──────────────────────────────────────────────────────────────────

export function SettingsProvider({ children }: { children: React.ReactNode }) {
  const { state: authState } = useAuth();
  const [settings, setSettings] = useState<AppSettings>(DEFAULT_SETTINGS);
  const [defaultCurrency, setDefaultCurrency] = useState("USD");
  const [decimalAccuracy, setDecimalAccuracy] = useState(DEFAULT_SETTINGS.decimalAccuracy);
  const [expirationDurationDays, setExpirationDurationDays] = useState(90);
  const [defaultTermsAndConditions, setDefaultTermsAndConditions] = useState("");
  const fetchedRef = useRef(false);

  const applyCompanyResponse = useCallback((company: CompanySettingsResponse) => {
    rememberFormats(company);
    setSettings({
      timezone:        company.timezone        ?? DEFAULT_SETTINGS.timezone,
      language:        company.language        ?? DEFAULT_SETTINGS.language,
      dateFormat:      company.date_format     ?? DEFAULT_SETTINGS.dateFormat,
      numberFormat:    company.number_format   ?? DEFAULT_SETTINGS.numberFormat,
      decimalAccuracy: company.decimal_accuracy ?? DEFAULT_SETTINGS.decimalAccuracy,
    });
    if (company.default_currency) setDefaultCurrency(company.default_currency);
    if (company.decimal_accuracy != null) setDecimalAccuracy(company.decimal_accuracy);
    if (company.expiration_duration != null) setExpirationDurationDays(company.expiration_duration);
    if (company.default_terms_and_conditions != null) {
      setDefaultTermsAndConditions(company.default_terms_and_conditions);
    }
  }, []);

  // ── Signed out — forget the company ───────────────────────────────────────
  // The next sign-in on this browser may be someone at another school (Phase
  // 15), so it fetches afresh instead of keeping these. The remembered
  // formats stay: the offline pages need them, and each sign-in rewrites them.
  const [seenStatus, setSeenStatus] = useState(authState.status);
  if (seenStatus !== authState.status) {
    setSeenStatus(authState.status);
    if (authState.status === "unauthenticated") {
      setSettings(DEFAULT_SETTINGS);
      setDefaultCurrency("USD");
      setDecimalAccuracy(DEFAULT_SETTINGS.decimalAccuracy);
      setExpirationDurationDays(90);
      setDefaultTermsAndConditions("");
    }
  }
  useEffect(() => {
    if (authState.status === "unauthenticated") fetchedRef.current = false;
  }, [authState.status]);

  // ── Fetch after auth ──────────────────────────────────────────────────────

  useEffect(() => {
    if (authState.status !== "authenticated" || fetchedRef.current) return;
    fetchedRef.current = true;

    apiClient
      .get<CompanySettingsResponse>("/company/")
      .then(applyCompanyResponse)
      .catch(() => {
        // Non-fatal — keep defaults
      });
  }, [authState.status, applyCompanyResponse]);

  // ── Reload (called by General settings page after admin saves) ────────────

  const reloadSettings = useCallback(() => {
    apiClient
      .get<CompanySettingsResponse>("/company/")
      .then(applyCompanyResponse)
      .catch(() => {});
  }, [applyCompanyResponse]);

  // ── Pre-bound formatters (memoized per settings change) ───────────────────

  // Offline the company can't be asked: use the formats remembered from the
  // last visit.
  const isOffline = authState.status === "offline";
  const remembered = useMemo(() => (isOffline ? rememberedFormats() : null), [isOffline]);
  const shown = remembered ?? settings;

  const value = useMemo<SettingsContextValue>(
    () => ({
      settings: shown,
      defaultCurrency,
      decimalAccuracy,
      expirationDurationDays,
      defaultTermsAndConditions,
      formatDate:      (iso)        => formatDate(iso, shown),
      formatDateTime:  (iso)        => formatDateTime(iso, shown),
      formatTime:      (date)       => formatTime(date, shown),
      formatShortDate: (date)       => formatShortDate(date, shown),
      formatNumber:    (n, opts)    => formatNumber(n, shown, opts),
      reloadSettings,
    }),
    [
      shown,
      defaultCurrency,
      decimalAccuracy,
      expirationDurationDays,
      defaultTermsAndConditions,
      reloadSettings,
    ],
  );

  return (
    <SettingsContext.Provider value={value}>
      {children}
    </SettingsContext.Provider>
  );
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useSettings(): SettingsContextValue {
  const ctx = useContext(SettingsContext);
  if (!ctx) throw new Error("useSettings must be used inside <SettingsProvider>");
  return ctx;
}

/**
 * The same value, or null outside a provider.
 *
 * For small display components that also render where no provider is mounted
 * (component tests, previews). They should fall back to the default settings
 * rather than throw.
 */
export function useOptionalSettings(): SettingsContextValue | null {
  return useContext(SettingsContext);
}
