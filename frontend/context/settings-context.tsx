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

  const value = useMemo<SettingsContextValue>(
    () => ({
      settings,
      defaultCurrency,
      decimalAccuracy,
      expirationDurationDays,
      defaultTermsAndConditions,
      formatDate:      (iso)        => formatDate(iso, settings),
      formatDateTime:  (iso)        => formatDateTime(iso, settings),
      formatTime:      (date)       => formatTime(date, settings),
      formatShortDate: (date)       => formatShortDate(date, settings),
      formatNumber:    (n, opts)    => formatNumber(n, settings, opts),
      reloadSettings,
    }),
    [
      settings,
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
