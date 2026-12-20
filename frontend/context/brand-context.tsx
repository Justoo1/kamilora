"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { useAuth } from "./auth-context";
import { apiClient } from "@/lib/api-client";
import { hexToOklch, type BrandColors } from "@/lib/color-utils";
import { getBrandPreset } from "@/lib/brand-presets";
import { PRODUCT_NAME } from "@/lib/product";

// ── Types ─────────────────────────────────────────────────────────────────────

type CompanyBrandResponse = {
  primary_color: string | null;
  secondary_color: string | null;
  accent_color: string | null;
  logo: string | null;
  favicon: string | null;
  company_name: string | null;
};

type BrandContextValue = {
  colors: BrandColors | null;
  logoUrl: string | null;
  companyName: string | null;
  applyColors: (colors: BrandColors) => void;
  resetColors: () => void;
};

// ── Context ───────────────────────────────────────────────────────────────────

const BrandContext = createContext<BrandContextValue | null>(null);

const STORAGE_KEY = "kamilora_brand_theme";
const STYLE_TAG_ID = "kamilora-brand-dynamic";
const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ── CSS Injection ─────────────────────────────────────────────────────────────

// The brand's primary is used as text (links, active nav, "Current session")
// as well as a button fill with white text. On the dark theme a deep brand
// colour (indigo, purple, navy) is ~3:1 as text, so dark mode lifts its
// lightness to this floor — 4.8:1 on a card while white button text keeps
// ~3.6:1, the same as the default orange. Hue and chroma are untouched.
const DARK_PRIMARY_MIN_L = 0.65;

function parseOklch(value: string): [number, number, number] | null {
  const match = value.match(/oklch\(([\d.]+)\s+([\d.]+)\s+([\d.]+)\)/);
  return match ? [Number(match[1]), Number(match[2]), Number(match[3])] : null;
}

function applyBrandColors(colors: BrandColors) {
  const primaryOklch = hexToOklch(colors.primary);
  const parsed = parseOklch(primaryOklch);
  if (!parsed) return;
  const [l, c, h] = parsed;

  const primaryDark = `oklch(${Math.max(l, DARK_PRIMARY_MIN_L).toFixed(3)} ${c} ${h})`;
  // Light mode accent: very light tint (high L, low C)
  const accentLight = `oklch(${Math.min(l + 0.32, 0.97).toFixed(2)} ${(c * 0.12).toFixed(3)} ${h})`;
  const accentFgLight = `oklch(${(l - 0.08).toFixed(2)} ${(c * 0.9).toFixed(3)} ${h})`;
  // Dark mode accent: a faint brand tint a step above the card, light text on it
  const accentDark = `oklch(0.29 ${(c * 0.15).toFixed(3)} ${h})`;
  const accentFgDark = `oklch(0.83 ${(c * 0.5).toFixed(3)} ${h})`;

  // The company's secondary is a light tint chosen for the light theme, so it
  // only applies there; dark mode keeps the theme's own secondary.
  //
  // `html:root` / `html.dark` outrank globals.css's `:root` / `.dark` whatever
  // order the stylesheets land in, and (unlike an inline style on <html>) still
  // let the dark rule win over the light one.
  document.getElementById(STYLE_TAG_ID)?.remove();
  const style = document.createElement("style");
  style.id = STYLE_TAG_ID;
  style.textContent = `
    html:root {
      --primary: ${primaryOklch};
      --ring: ${primaryOklch};
      --sidebar-primary: ${primaryOklch};
      --sidebar-ring: ${primaryOklch};
      --accent: ${accentLight};
      --accent-foreground: ${accentFgLight};
    }
    html.dark {
      --primary: ${primaryDark};
      --ring: ${primaryDark};
      --sidebar-primary: ${primaryDark};
      --sidebar-ring: ${primaryDark};
      --accent: ${accentDark};
      --accent-foreground: ${accentFgDark};
    }
    html:not(.dark) {
      --secondary: ${hexToOklch(colors.secondary)};
    }
  `;
  document.head.appendChild(style);
}

function clearBrandColors() {
  document.getElementById(STYLE_TAG_ID)?.remove();
}

function applyFavicon(url: string) {
  const link =
    (document.querySelector("link[rel~='icon']") as HTMLLinkElement | null) ??
    (() => {
      const el = document.createElement("link");
      el.rel = "icon";
      document.head.appendChild(el);
      return el;
    })();
  link.href = url;
}

// ── Provider ──────────────────────────────────────────────────────────────────

export function BrandProvider({ children }: { children: React.ReactNode }) {
  const { state: authState } = useAuth();
  // Initialize synchronously on the client: apply preset, then override with
  // localStorage cache. Guards are required because this runs during SSR too.
  const [colors, setColors] = useState<BrandColors | null>(() => {
    const preset = getBrandPreset(process.env.NEXT_PUBLIC_BRAND);
    if (typeof window === "undefined") return preset; // SSR — skip DOM/localStorage
    applyBrandColors(preset);
    try {
      const cached = localStorage.getItem(STORAGE_KEY);
      if (cached) {
        const parsed: BrandColors = JSON.parse(cached);
        applyBrandColors(parsed);
        return parsed;
      }
    } catch {
      // Ignore malformed cache
    }
    return preset;
  });
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [companyName, setCompanyName] = useState<string | null>(null);
  const fetchedRef = useRef(false);

  // ── Signed out — back to the product's own look ───────────────────────────
  // Many schools share one app address (Phase 15): the next person to sign in
  // on this browser may be at another school, and the sign-in page is the
  // product's, so one school's colours, logo and name never outlive its
  // session.
  const [seenStatus, setSeenStatus] = useState(authState.status);
  if (seenStatus !== authState.status) {
    setSeenStatus(authState.status);
    if (authState.status === "unauthenticated") {
      setColors(getBrandPreset(process.env.NEXT_PUBLIC_BRAND));
      setLogoUrl(null);
      setCompanyName(null);
    }
  }
  useEffect(() => {
    if (authState.status !== "unauthenticated") return;
    fetchedRef.current = false;
    try {
      localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Storage unavailable — nothing cached to clear
    }
    clearBrandColors();
    applyBrandColors(getBrandPreset(process.env.NEXT_PUBLIC_BRAND));
  }, [authState.status]);

  // ── After auth — fetch company colors from API ────────────────────────────
  useEffect(() => {
    if (authState.status !== "authenticated" || fetchedRef.current) return;
    fetchedRef.current = true;

    apiClient
      .get<CompanyBrandResponse>("/company/")
      .then((company) => {
        const primary = company.primary_color ?? "#ef5425";
        const secondary = company.secondary_color ?? "#f0ebe8";
        const accent = company.accent_color ?? "#fde8df";

        const brandColors: BrandColors = { primary, secondary, accent };
        applyBrandColors(brandColors);
        setColors(brandColors);
        localStorage.setItem(STORAGE_KEY, JSON.stringify(brandColors));

        if (company.logo) {
          setLogoUrl(company.logo.startsWith("http") ? company.logo : `${API_BASE_URL}${company.logo}`);
        }
        if (company.company_name) setCompanyName(company.company_name);
        if (company.favicon) {
          applyFavicon(company.favicon.startsWith("http") ? company.favicon : `${API_BASE_URL}${company.favicon}`);
        }
      })
      .catch(() => {
        // Non-fatal — keep preset/cached colors
      });
  }, [authState.status]);

  // The tab shows the company's name. Next.js puts the root layout's default
  // title (the product name) back on some client-side navigations, so watch
  // for that default and replace it; any other title (a print's file name, a
  // page's own) is left alone.
  const titleSet = useRef<string | null>(null);
  useEffect(() => {
    if (!companyName) return;
    const apply = () => {
      const now = document.title;
      if (now === companyName) return;
      if (now === PRODUCT_NAME || now === "" || now === titleSet.current) {
        document.title = companyName;
        titleSet.current = companyName;
      }
    };
    apply();
    const observer = new MutationObserver(apply);
    observer.observe(document.head, { subtree: true, childList: true, characterData: true });
    return () => observer.disconnect();
  }, [companyName]);

  // ── Public API ────────────────────────────────────────────────────────────

  const applyColors = useCallback((newColors: BrandColors) => {
    applyBrandColors(newColors);
    setColors(newColors);
    localStorage.setItem(STORAGE_KEY, JSON.stringify(newColors));
  }, []);

  const resetColors = useCallback(() => {
    clearBrandColors();
    localStorage.removeItem(STORAGE_KEY);
    const preset = getBrandPreset(process.env.NEXT_PUBLIC_BRAND);
    applyBrandColors(preset);
    setColors(preset);
  }, []);

  return (
    <BrandContext.Provider value={{ colors, logoUrl, companyName, applyColors, resetColors }}>
      {children}
    </BrandContext.Provider>
  );
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useBrand(): BrandContextValue {
  const ctx = useContext(BrandContext);
  if (!ctx) throw new Error("useBrand must be used inside <BrandProvider>");
  return ctx;
}
