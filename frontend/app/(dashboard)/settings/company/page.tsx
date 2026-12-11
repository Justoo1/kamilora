"use client";

import { useState, useEffect, useRef } from "react";
import {
  Save,
  Building2,
  MapPin,
  Phone,
  Globe,
  Mail,
  Camera,
  DollarSign,
  FileText,
  Palette,
  RotateCcw,
  Loader2,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiClient } from "@/lib/api-client";
import { queryKeys } from "@/lib/query-keys";
import { useAuth } from "@/context/auth-context";
import { useBrand } from "@/context/brand-context";
import type { BrandColors } from "@/lib/color-utils";
import { COUNTRIES } from "@/lib/countries";
import { resolveUploadUrl } from "@/lib/uploads";
import { RichTextEditor } from "@/components/shared/RichTextEditor";

// ── API type ──────────────────────────────────────────────────────────────────

type CompanyData = {
  id?: number;
  company_name: string;
  tagline: string;
  website: string;
  email: string;
  phone: string;
  fax: string;
  address_line1: string;
  city: string;
  state: string;
  postal_code: string;
  country: string;
  default_currency: string;
  fiscal_year_end: string;
  tax_id: string;
  registration_number: string;
  default_terms_and_conditions: string;
  expiration_duration: number | null;
  primary_color: string | null;
  secondary_color: string | null;
  accent_color: string | null;
  logo: string | null;
  favicon: string | null;
};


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
        <div className="flex items-center justify-center size-8 rounded-lg bg-primary/10 dark:bg-primary/20">
          <Icon className="size-4 text-primary" />
        </div>
        <div>
          <p className="text-sm font-semibold text-foreground">{title}</p>
          <p className="text-xs text-muted-foreground">{description}</p>
        </div>
      </div>
      <div className="p-5">{children}</div>
    </div>
  );
}

// ── Field ─────────────────────────────────────────────────────────────────────

function Field({
  label,
  children,
  className,
}: {
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("space-y-1.5", className)}>
      <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
        {label}
      </label>
      {children}
    </div>
  );
}

// ── Color picker field ─────────────────────────────────────────────────────────

function ColorField({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: string;
  onChange: (hex: string) => void;
  disabled?: boolean;
}) {
  return (
    <Field label={label}>
      <div className="flex items-center gap-2">
        <input
          type="color"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          disabled={disabled}
          className="h-9 w-12 rounded-md cursor-pointer border border-input bg-muted/30 p-0.5 disabled:opacity-50 disabled:cursor-not-allowed"
          aria-label={label}
        />
        <Input
          value={value}
          onChange={(e) => {
            const v = e.target.value;
            if (/^#[0-9a-fA-F]{0,6}$/.test(v)) onChange(v);
          }}
          disabled={disabled}
          placeholder="#ef5425"
          className="h-9 text-sm bg-muted/30 font-mono text-xs"
          maxLength={7}
        />
      </div>
    </Field>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────

export default function CompanyPage() {
  const { state: authState } = useAuth();
  const brand = useBrand();
  const isAdmin =
    authState.status === "authenticated" && authState.user.is_admin;

  // ── Form state ─────────────────────────────────────────────────────────────
  const [companyName, setCompanyName] = useState("");
  const [tagline, setTagline] = useState("");
  const [website, setWebsite] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [fax, setFax] = useState("");
  const [street, setStreet] = useState("");
  const [city, setCity] = useState("");
  const [stateVal, setStateVal] = useState("");
  const [zip, setZip] = useState("");
  const [country, setCountry] = useState("United States");
  const [currency, setCurrency] = useState("USD");
  const [fiscalYear, setFiscalYear] = useState("December");
  const [taxId, setTaxId] = useState("");
  const [registrationNumber, setRegistrationNumber] = useState("");
  const [defaultTermsAndConditions, setDefaultTermsAndConditions] = useState("");
  const [expirationDuration, setExpirationDuration] = useState("90");

  // ── Brand color state ──────────────────────────────────────────────────────
  const [primaryColor, setPrimaryColor] = useState("#ef5425");
  const [secondaryColor, setSecondaryColor] = useState("#f0ebe8");
  const [accentColor, setAccentColor] = useState("#fde8df");

  // ── File upload state ──────────────────────────────────────────────────────
  const [logoFile, setLogoFile] = useState<File | null>(null);
  const [logoPreview, setLogoPreview] = useState<string | null>(null);
  const [faviconFile, setFaviconFile] = useState<File | null>(null);
  const [faviconPreview, setFaviconPreview] = useState<string | null>(null);
  const logoInputRef = useRef<HTMLInputElement>(null);
  const faviconInputRef = useRef<HTMLInputElement>(null);

  // ── Async state ────────────────────────────────────────────────────────────
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);

  // ── Server data fetch ─────────────────────────────────────────────────────
  const { data: companyData, isLoading: loading, error: fetchError } = useQuery({
    queryKey: queryKeys.settings.company(),
    queryFn: () => apiClient.get<CompanyData>("/company/"),
    staleTime: 5 * 60 * 1000,
  });

  // ── Seed form fields from server data (once) ──────────────────────────────
  const seededRef = useRef(false);
  useEffect(() => {
    if (!companyData || seededRef.current) return;
    seededRef.current = true;
    setCompanyName(companyData.company_name ?? "");
    setTagline(companyData.tagline ?? "");
    setWebsite(companyData.website ?? "");
    setEmail(companyData.email ?? "");
    setPhone(companyData.phone ?? "");
    setFax(companyData.fax ?? "");
    setStreet(companyData.address_line1 ?? "");
    setCity(companyData.city ?? "");
    setStateVal(companyData.state ?? "");
    setZip(companyData.postal_code ?? "");
    setCountry(companyData.country ?? "United States");
    setCurrency(companyData.default_currency ?? "USD");
    setFiscalYear(companyData.fiscal_year_end ?? "December");
    setTaxId(companyData.tax_id ?? "");
    setRegistrationNumber(companyData.registration_number ?? "");
    setDefaultTermsAndConditions(companyData.default_terms_and_conditions ?? "");
    setExpirationDuration(String(companyData.expiration_duration ?? 90));
    setPrimaryColor(companyData.primary_color ?? "#ef5425");
    setSecondaryColor(companyData.secondary_color ?? "#f0ebe8");
    setAccentColor(companyData.accent_color ?? "#fde8df");
    if (companyData.logo) {
      setLogoPreview(resolveUploadUrl(companyData.logo));
    }
    if (companyData.favicon) {
      setFaviconPreview(resolveUploadUrl(companyData.favicon));
    }
  }, [companyData]);

  // ── Live color preview ─────────────────────────────────────────────────────
  function handleColorChange(
    field: "primary" | "secondary" | "accent",
    value: string
  ) {
    if (field === "primary") setPrimaryColor(value);
    else if (field === "secondary") setSecondaryColor(value);
    else setAccentColor(value);

    // Live preview — apply to the page immediately
    if (/^#[0-9a-fA-F]{6}$/.test(value)) {
      const colors: BrandColors = {
        primary: field === "primary" ? value : primaryColor,
        secondary: field === "secondary" ? value : secondaryColor,
        accent: field === "accent" ? value : accentColor,
      };
      brand.applyColors(colors);
    }
  }

  // ── Logo upload ────────────────────────────────────────────────────────────
  function handleLogoChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setLogoFile(file);
    setLogoPreview(URL.createObjectURL(file));
  }

  function handleFaviconChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setFaviconFile(file);
    setFaviconPreview(URL.createObjectURL(file));
  }

  // ── Save ───────────────────────────────────────────────────────────────────
  async function handleSave() {
    setSaving(true);
    setSaveError(null);
    setSaveSuccess(false);

    const form = new FormData();
    form.append("company_name", companyName);
    form.append("tagline", tagline);
    form.append("website", website);
    form.append("email", email);
    form.append("phone", phone);
    form.append("fax", fax);
    form.append("address_line1", street);
    form.append("city", city);
    form.append("state", stateVal);
    form.append("postal_code", zip);
    form.append("country", country);
    form.append("default_currency", currency);
    form.append("fiscal_year_end", fiscalYear);
    form.append("tax_id", taxId);
    form.append("registration_number", registrationNumber);
    form.append("default_terms_and_conditions", defaultTermsAndConditions);
    form.append("expiration_duration", expirationDuration);
    form.append("primary_color", primaryColor);
    form.append("secondary_color", secondaryColor);
    form.append("accent_color", accentColor);
    if (logoFile) form.append("logo", logoFile);
    if (faviconFile) form.append("favicon", faviconFile);

    try {
      await apiClient.patchForm("/company/update", form);
      // Apply brand colors permanently after successful save
      brand.applyColors({
        primary: primaryColor,
        secondary: secondaryColor,
        accent: accentColor,
      });
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : "Failed to save changes.");
    } finally {
      setSaving(false);
    }
  }

  // ── Loading / error states ─────────────────────────────────────────────────
  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="size-6 animate-spin text-primary" />
      </div>
    );
  }

  if (fetchError) {
    return (
      <div className="flex flex-col items-center justify-center h-64 gap-3">
        <p className="text-sm text-destructive">
          {fetchError instanceof Error ? fetchError.message : "Failed to load company settings."}
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col h-full">
      {/* ── Header ──────────────────────────────────── */}
      <div className="flex items-center justify-between gap-3 px-6 py-3 border-b border-border bg-card/50 shrink-0">
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <span className="text-foreground font-medium">Settings</span>
          <span>/</span>
          <span>Company</span>
        </div>
        <div className="flex items-center gap-2">
          {saveSuccess && (
            <span className="text-xs text-emerald-500 font-medium">Saved!</span>
          )}
          {saveError && (
            <span className="text-xs text-destructive">{saveError}</span>
          )}
          <Button
            size="sm"
            disabled={saving || !isAdmin}
            onClick={handleSave}
            className="h-8 gap-1.5 text-xs bg-primary hover:bg-primary/85 text-primary-foreground"
          >
            {saving ? (
              <Loader2 className="size-3.5 animate-spin" />
            ) : (
              <Save className="size-3.5" />
            )}
            {saving ? "Saving…" : "Save Changes"}
          </Button>
        </div>
      </div>

      {!isAdmin && (
        <div className="px-6 py-2 bg-muted/40 border-b border-border text-xs text-muted-foreground">
          You have read-only access. Contact an administrator to make changes.
        </div>
      )}

      {/* ── Scrollable content ────────────────────── */}
      <div className="flex-1 overflow-auto px-6 py-5">
        <div className="max-w-3xl space-y-5">

          {/* Branding — Logo & Favicon */}
          <Section
            icon={Camera}
            title="Branding"
            description="Company logo and favicon"
          >
            <div className="flex flex-col sm:flex-row gap-6">
              {/* Logo */}
              <div className="flex items-center gap-5">
                <div
                  className={cn(
                    "size-20 rounded-xl border-2 border-dashed border-border bg-muted/30",
                    "flex flex-col items-center justify-center gap-1 overflow-hidden",
                    isAdmin && "cursor-pointer hover:border-primary/40 hover:bg-primary/[0.03] transition-colors"
                  )}
                  onClick={() => isAdmin && logoInputRef.current?.click()}
                >
                  {logoPreview ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img
                      src={logoPreview}
                      alt="Logo preview"
                      className="w-full h-full object-contain"
                    />
                  ) : (
                    <>
                      <Camera className="size-5 text-muted-foreground/50" />
                      <span className="text-[10px] text-muted-foreground/60">Upload</span>
                    </>
                  )}
                </div>
                <div className="space-y-1">
                  <p className="text-sm font-medium text-foreground">Company Logo</p>
                  <p className="text-xs text-muted-foreground">PNG or JPG (SVG auto-converted). 200×200px recommended.</p>
                  <div className="flex gap-2 mt-2">
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 text-xs"
                      disabled={!isAdmin}
                      onClick={() => logoInputRef.current?.click()}
                    >
                      Upload Logo
                    </Button>
                    {logoPreview && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 text-xs text-muted-foreground"
                        disabled={!isAdmin}
                        onClick={() => {
                          setLogoFile(null);
                          setLogoPreview(null);
                        }}
                      >
                        Remove
                      </Button>
                    )}
                  </div>
                  <input
                    ref={logoInputRef}
                    type="file"
                    accept="image/*"
                    className="hidden"
                    onChange={handleLogoChange}
                  />
                </div>
              </div>

              {/* Favicon */}
              <div className="flex items-center gap-5">
                <div
                  className={cn(
                    "size-12 rounded-lg border-2 border-dashed border-border bg-muted/30",
                    "flex flex-col items-center justify-center gap-0.5 overflow-hidden",
                    isAdmin && "cursor-pointer hover:border-primary/40 transition-colors"
                  )}
                  onClick={() => isAdmin && faviconInputRef.current?.click()}
                >
                  {faviconPreview ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={faviconPreview} alt="Favicon preview" className="w-full h-full object-contain" />
                  ) : (
                    <>
                      <Camera className="size-3.5 text-muted-foreground/50" />
                      <span className="text-[9px] text-muted-foreground/60">Fav</span>
                    </>
                  )}
                </div>
                <div className="space-y-1">
                  <p className="text-sm font-medium text-foreground">Favicon</p>
                  <p className="text-xs text-muted-foreground">ICO, PNG. 32×32px.</p>
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-7 text-xs mt-1"
                    disabled={!isAdmin}
                    onClick={() => faviconInputRef.current?.click()}
                  >
                    Upload Favicon
                  </Button>
                  <input
                    ref={faviconInputRef}
                    type="file"
                    accept="image/*,.ico"
                    className="hidden"
                    onChange={handleFaviconChange}
                  />
                </div>
              </div>
            </div>
          </Section>

          {/* Brand Colors */}
          <Section
            icon={Palette}
            title="Brand Colors"
            description="Theme colors applied across the platform"
          >
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <ColorField
                  label="Primary Color"
                  value={primaryColor}
                  onChange={(v) => handleColorChange("primary", v)}
                  disabled={!isAdmin}
                />
                <ColorField
                  label="Secondary Color"
                  value={secondaryColor}
                  onChange={(v) => handleColorChange("secondary", v)}
                  disabled={!isAdmin}
                />
                <ColorField
                  label="Accent Color"
                  value={accentColor}
                  onChange={(v) => handleColorChange("accent", v)}
                  disabled={!isAdmin}
                />
              </div>
              {isAdmin && (
                <div className="flex items-center gap-2 pt-1">
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-7 text-xs gap-1.5"
                    onClick={() => {
                      brand.resetColors();
                      setPrimaryColor("#ef5425");
                      setSecondaryColor("#f0ebe8");
                      setAccentColor("#fde8df");
                    }}
                  >
                    <RotateCcw className="size-3" />
                    Reset to Default
                  </Button>
                  <p className="text-xs text-muted-foreground">
                    Changes preview live. Save to persist.
                  </p>
                </div>
              )}
            </div>
          </Section>

          {/* General Information */}
          <Section
            icon={Building2}
            title="General Information"
            description="Core company identity"
          >
            <div className="grid grid-cols-2 gap-4">
              <Field label="Company Name" className="col-span-2">
                <Input
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                  disabled={!isAdmin}
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="Tagline / Description" className="col-span-2">
                <Input
                  value={tagline}
                  onChange={(e) => setTagline(e.target.value)}
                  disabled={!isAdmin}
                  placeholder="Short description of the company"
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="Website">
                <div className="relative">
                  <Globe className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                  <Input
                    value={website}
                    onChange={(e) => setWebsite(e.target.value)}
                    disabled={!isAdmin}
                    className="h-9 text-sm bg-muted/30 pl-8"
                  />
                </div>
              </Field>
              <Field label="Company Email">
                <div className="relative">
                  <Mail className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                  <Input
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    disabled={!isAdmin}
                    className="h-9 text-sm bg-muted/30 pl-8"
                  />
                </div>
              </Field>
              <Field label="Phone">
                <div className="relative">
                  <Phone className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                  <Input
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                    disabled={!isAdmin}
                    className="h-9 text-sm bg-muted/30 pl-8"
                  />
                </div>
              </Field>
              <Field label="Fax">
                <Input
                  value={fax}
                  onChange={(e) => setFax(e.target.value)}
                  disabled={!isAdmin}
                  placeholder="Optional"
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
            </div>
          </Section>

          {/* Address */}
          <Section
            icon={MapPin}
            title="Address"
            description="Primary business location"
          >
            <div className="grid grid-cols-2 gap-4">
              <Field label="Street Address" className="col-span-2">
                <Input
                  value={street}
                  onChange={(e) => setStreet(e.target.value)}
                  disabled={!isAdmin}
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="City">
                <Input
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  disabled={!isAdmin}
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="State / Province">
                <Input
                  value={stateVal}
                  onChange={(e) => setStateVal(e.target.value)}
                  disabled={!isAdmin}
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="ZIP / Postal Code">
                <Input
                  value={zip}
                  onChange={(e) => setZip(e.target.value)}
                  disabled={!isAdmin}
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="Country">
                <select
                  value={country}
                  onChange={(e) => setCountry(e.target.value)}
                  disabled={!isAdmin}
                  className={cn(
                    "w-full h-9 rounded-md border border-input bg-muted/30 px-3 text-sm",
                    "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                    "disabled:opacity-50 disabled:cursor-not-allowed"
                  )}
                >
                  {COUNTRIES.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </Field>
            </div>
          </Section>

          {/* Financial & Legal */}
          <Section
            icon={DollarSign}
            title="Financial & Legal"
            description="Currency and registration details"
          >
            <div className="grid grid-cols-2 gap-4">
              <Field label="Default Currency">
                <select
                  value={currency}
                  onChange={(e) => setCurrency(e.target.value)}
                  disabled={!isAdmin}
                  className={cn(
                    "w-full h-9 rounded-md border border-input bg-muted/30 px-3 text-sm",
                    "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                    "disabled:opacity-50 disabled:cursor-not-allowed"
                  )}
                >
                  <option value="USD">USD — US Dollar</option>
                  <option value="EUR">EUR — Euro</option>
                  <option value="GBP">GBP — British Pound</option>
                  <option value="CAD">CAD — Canadian Dollar</option>
                  <option value="AUD">AUD — Australian Dollar</option>
                  <option value="AED">AED — UAE Dirham</option>
                  <option value="KES">KES — Kenyan Shilling</option>
                  <option value="GHS">GHS — Ghanaian Cedi</option>
                  <option value="JPY">JPY — Japanese Yen</option>
                  <option value="CHF">CHF — Swiss Franc</option>
                  <option value="CNY">CNY — Chinese Yuan</option>
                  <option value="INR">INR — Indian Rupee</option>
                  <option value="ZAR">ZAR — South African Rand</option>
                  <option value="NZD">NZD — New Zealand Dollar</option>
                  <option value="SGD">SGD — Singapore Dollar</option>
                  <option value="HKD">HKD — Hong Kong Dollar</option>
                  <option value="MXN">MXN — Mexican Peso</option>
                  <option value="BRL">BRL — Brazilian Real</option>
                  <option value="SEK">SEK — Swedish Krona</option>
                  <option value="NOK">NOK — Norwegian Krone</option>
                  <option value="DKK">DKK — Danish Krone</option>
                </select>
              </Field>
              <Field label="Fiscal Year End">
                <select
                  value={fiscalYear}
                  onChange={(e) => setFiscalYear(e.target.value)}
                  disabled={!isAdmin}
                  className={cn(
                    "w-full h-9 rounded-md border border-input bg-muted/30 px-3 text-sm",
                    "text-foreground focus:outline-none focus:ring-2 focus:ring-ring",
                    "disabled:opacity-50 disabled:cursor-not-allowed"
                  )}
                >
                  {[
                    "January","February","March","April","May","June",
                    "July","August","September","October","November","December",
                  ].map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </Field>
              <Field label="Tax ID / EIN">
                <div className="relative">
                  <FileText className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                  <Input
                    value={taxId}
                    onChange={(e) => setTaxId(e.target.value)}
                    disabled={!isAdmin}
                    placeholder="XX-XXXXXXX"
                    className="h-9 text-sm bg-muted/30 pl-8"
                  />
                </div>
              </Field>
              <Field label="Registration Number">
                <Input
                  value={registrationNumber}
                  onChange={(e) => setRegistrationNumber(e.target.value)}
                  disabled={!isAdmin}
                  placeholder="Optional"
                  className="h-9 text-sm bg-muted/30"
                />
              </Field>
              <Field label="Expiration Duration">
                <div className="relative">
                  <Input
                    type="number"
                    min={0}
                    value={expirationDuration}
                    onChange={(e) => setExpirationDuration(e.target.value)}
                    disabled={!isAdmin}
                    placeholder="90"
                    className="h-9 text-sm bg-muted/30 pr-12"
                  />
                  <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-muted-foreground">
                    days
                  </span>
                </div>
              </Field>
              <Field label="Default Terms and Conditions" className="col-span-2">
                <RichTextEditor
                  value={defaultTermsAndConditions}
                  onChange={setDefaultTermsAndConditions}
                  disabled={!isAdmin}
                  placeholder="Default terms and conditions text…"
                />
              </Field>
            </div>
          </Section>
        </div>
      </div>
    </div>
  );
}
