"use client";

/**
 * The look of the site: its four colours, fonts, button shape, header style,
 * logo and browser-tab icon, beside a preview that follows every change
 * before it is saved. Text must stay readable on the background (the server
 * refuses a contrast under 4.5), so the form says so as the colours change.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { BlockList } from "@/components/website/blocks/Blocks";
import { previewContext } from "@/components/website/blocks/context";
import { SiteFooter, SiteFrame, SiteHeader } from "@/components/website/blocks/SiteChrome";
import { MediaField } from "@/components/website/MediaPicker";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import { ErpInput, Field, FormSection, GhostButton, PageHeader, PrimaryButton } from "@/components/erp";
import { API_BASE } from "@/lib/api-client";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { queryKeys } from "@/lib/query-keys";
import { toast } from "@/lib/toast";
import { resolveUploadUrl } from "@/lib/uploads";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  BUTTON_STYLE_LABELS,
  FONT_PAIR_LABELS,
  HEADER_STYLE_LABELS,
  contrastRatio,
  fetchPreview,
  isHexColour,
  readableOn,
  updateSite,
  type ButtonStyle,
  type FontPair,
  type HeaderStyle,
  type MediaFile,
  type PreviewData,
  type Site,
  type SiteUpdate,
  type Theme,
} from "@/lib/website";
import { newBlock, type Block } from "@/lib/website-blocks";

import { Banner, CRUMBS, FieldError, invalidateSite } from "./shared";

/** The least contrast text may have against the background (the server's rule). */
export const MIN_CONTRAST = 4.5;
/** The server's wording when text can't be read on the background. */
export const LOW_CONTRAST_MESSAGE =
  "Text colour is too close to the background to read. Choose a darker text or a lighter background.";

type ColourKey = "primary" | "accent" | "background" | "text";

const COLOURS: { key: ColourKey; label: string; help: string }[] = [
  { key: "primary", label: "Primary colour", help: "Buttons, links and coloured sections." },
  { key: "accent", label: "Accent colour", help: "Buttons on coloured sections and highlights." },
  { key: "background", label: "Background colour", help: "Behind every page." },
  { key: "text", label: "Text colour", help: "Headings and paragraphs." },
];

const PALETTES: { name: string; colours: Record<ColourKey, string> }[] = [
  { name: "Blue and amber", colours: { primary: "#1d4ed8", accent: "#f59e0b", background: "#ffffff", text: "#111827" } },
  { name: "Forest", colours: { primary: "#166534", accent: "#ca8a04", background: "#ffffff", text: "#1c1917" } },
  { name: "Maroon", colours: { primary: "#7f1d1d", accent: "#d97706", background: "#fffbf5", text: "#1f1410" } },
  { name: "Plum", colours: { primary: "#6d28d9", accent: "#db2777", background: "#ffffff", text: "#1e1b2e" } },
  { name: "Night", colours: { primary: "#38bdf8", accent: "#fbbf24", background: "#0f172a", text: "#f1f5f9" } },
];

/** The families of each font pair, as `blocks/site.css` sets them. */
const SANS = '"Inter Variable", "Inter", ui-sans-serif, system-ui, sans-serif';
const ELEGANT = '"Iowan Old Style", "Palatino Linotype", Palatino, "Book Antiqua", Georgia, serif';
const FONT_FAMILIES: Record<FontPair, { heading: string; body: string }> = {
  modern: { heading: SANS, body: SANS },
  classic: { heading: 'Georgia, "Times New Roman", Times, serif', body: SANS },
  friendly: {
    heading: 'ui-rounded, "Nunito", "Segoe UI", "Helvetica Neue", Arial, sans-serif',
    body: 'ui-rounded, "Nunito", "Segoe UI", "Helvetica Neue", Arial, sans-serif',
  },
  elegant: { heading: ELEGANT, body: ELEGANT },
};

const BUTTON_RADIUS: Record<ButtonStyle, string> = { rounded: "0.5rem", pill: "999px", square: "0" };

type Device = "desktop" | "tablet" | "phone";
const DEVICES: { key: Device; label: string; width: string }[] = [
  { key: "desktop", label: "Desktop", width: "100%" },
  { key: "tablet", label: "Tablet", width: "768px" },
  { key: "phone", label: "Phone", width: "390px" },
];

interface Values {
  theme: Theme;
  logo: MediaFile | null;
  favicon: MediaFile | null;
}

const valuesFrom = (site: Site): Values => ({
  theme: { ...site.theme },
  logo: site.logo,
  favicon: site.favicon,
});

/** The theme as it would be stored: trimmed, colours in lower case. */
function cleanTheme(theme: Theme): Theme {
  const next = { ...theme };
  for (const { key } of COLOURS) next[key] = theme[key].trim().toLowerCase();
  return next;
}

const themeKey = (theme: Theme) => JSON.stringify(cleanTheme(theme), Object.keys(theme).sort());

/** What changed since `saved`, as the API wants it; empty when nothing did. */
export function appearanceChanges(saved: Values, values: Values): SiteUpdate {
  const body: SiteUpdate = {};
  if (themeKey(saved.theme) !== themeKey(values.theme)) body.theme = cleanTheme(values.theme);
  if ((saved.logo?.id ?? null) !== (values.logo?.id ?? null)) body.logo_media_id = values.logo?.id ?? null;
  if ((saved.favicon?.id ?? null) !== (values.favicon?.id ?? null)) {
    body.favicon_media_id = values.favicon?.id ?? null;
  }
  return body;
}

function Choice<T extends string>({
  name,
  value,
  current,
  onChange,
  children,
}: {
  name: string;
  value: T;
  current: T;
  onChange: (value: T) => void;
  children: React.ReactNode;
}) {
  const on = value === current;
  return (
    <label
      className={`flex min-w-0 cursor-pointer items-start gap-2.5 rounded-lg border p-3 text-[13px] ${
        on ? "border-primary bg-primary/5" : "border-border hover:bg-muted/40"
      }`}
    >
      <input
        type="radio"
        name={name}
        value={value}
        checked={on}
        onChange={() => onChange(value)}
        className="mt-0.5 size-4 shrink-0 accent-[hsl(var(--foreground))]"
      />
      <span className="min-w-0 flex-1">{children}</span>
    </label>
  );
}

function Preview({ data, site, theme, logo, companyLogoUrl }: {
  data: PreviewData;
  site: Site;
  theme: Theme;
  logo: MediaFile | null;
  companyLogoUrl: string | null;
}) {
  const [device, setDevice] = useState<Device>("desktop");
  const frame = useRef<HTMLDivElement>(null);
  // Sample content, made once so its ids stay the same between renders.
  const [blocks] = useState<Block[]>(() => {
    const hero = newBlock("hero");
    const cta = newBlock("cta");
    return [
      hero.type === "hero"
        ? {
            ...hero,
            eyebrow: "Welcome",
            heading: site.name,
            text: site.tagline ?? "This is how headings, text and buttons look on your pages.",
            primary: { label: "Find out more", href: "#" },
            secondary: { label: "Contact us", href: "#" },
          }
        : hero,
      cta.type === "cta"
        ? {
            ...cta,
            section: { ...cta.section, background: "brand" as const },
            text: "A coloured section uses your primary colour, with the accent colour on its button.",
            primary: { label: "Get in touch", href: "#" },
          }
        : cta,
    ];
  });

  // Links in the preview go nowhere. Caught on the window, ahead of the
  // unsaved-changes prompt, which would otherwise offer to leave the page.
  useEffect(() => {
    const stop = (event: MouseEvent) => {
      const target = event.target as Element | null;
      if (frame.current && target && frame.current.contains(target) && target.closest?.("a")) {
        event.preventDefault();
      }
    };
    window.addEventListener("click", stop, true);
    return () => window.removeEventListener("click", stop, true);
  }, []);

  const drawn = useMemo(
    () => ({
      ...data.site,
      theme,
      on_primary: readableOn(theme.primary),
      on_accent: readableOn(theme.accent),
      logo,
      logo_url: logo ? data.site.logo_url : companyLogoUrl,
    }),
    [data.site, theme, logo, companyLogoUrl],
  );
  const ctx = useMemo(
    () => previewContext(blocks, { ...data, site: drawn }, {}, API_BASE, "/"),
    [blocks, data, drawn],
  );
  const width = DEVICES.find((d) => d.key === device)?.width ?? "100%";

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">Preview</h2>
        <div role="group" aria-label="Preview width" className="flex gap-1 rounded-md bg-muted p-0.5">
          {DEVICES.map((d) => (
            <button
              key={d.key}
              type="button"
              aria-pressed={device === d.key}
              onClick={() => setDevice(d.key)}
              className={`h-7 rounded px-2.5 text-[13px] ${
                device === d.key ? "bg-card font-medium text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {d.label}
            </button>
          ))}
        </div>
      </div>
      <div className="overflow-x-auto rounded-lg border border-border bg-muted/40 p-3">
        <div
          ref={frame}
          data-testid="site-preview"
          aria-label="Preview of the site"
          className="mx-auto max-w-full overflow-hidden rounded-md border border-border shadow-sm"
          style={{ width }}
          onClick={(event) => {
            if ((event.target as Element).closest?.("a")) event.preventDefault();
          }}
        >
          <SiteFrame site={drawn}>
            <SiteHeader site={drawn} assetBase={API_BASE} />
            <BlockList blocks={blocks} ctx={ctx} />
            <SiteFooter site={drawn} />
          </SiteFrame>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Sample content with your own menu and footer. Nothing changes on the site until you save.
      </p>
    </div>
  );
}

function AppearanceFields({ site }: { site: Site }) {
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState<Values>(() => valuesFrom(site));
  const [values, setValues] = useState<Values>(() => valuesFrom(site));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const { data: preview, error: previewError } = useQuery({
    queryKey: queryKeys.website.preview(),
    queryFn: fetchPreview,
  });

  const theme = values.theme;
  const changes = appearanceChanges(saved, values);
  const dirty = Object.keys(changes).length > 0;

  const mutation = useMutation({
    mutationFn: (body: SiteUpdate) => updateSite(body),
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      setSaved(valuesFrom(next));
      setValues(valuesFrom(next));
      invalidateSite(queryClient);
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setFormError(formErrorFrom(err, "Couldn't save the appearance."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const setTheme = (patch: Partial<Theme>) => {
    setValues((prev) => ({ ...prev, theme: { ...prev.theme, ...patch } }));
    setErrors((prev) => {
      let next = prev;
      for (const key of Object.keys(patch)) next = clearField(next, `theme.${key}`);
      // The contrast message sits under the text colour but either colour fixes it.
      if ("background" in patch) next = clearField(next, "theme.text");
      return clearField(next, "theme");
    });
    setFormError(null);
  };

  const bothValid = isHexColour(theme.text.trim()) && isHexColour(theme.background.trim());
  const ratio = bothValid ? contrastRatio(theme.text.trim(), theme.background.trim()) : null;
  const tooLow = ratio !== null && ratio < MIN_CONTRAST;
  const linkRatio =
    isHexColour(theme.primary.trim()) && isHexColour(theme.background.trim())
      ? contrastRatio(theme.primary.trim(), theme.background.trim())
      : null;

  const validate = (): boolean => {
    const next: FieldErrors = {};
    for (const { key, label } of COLOURS) {
      if (!isHexColour(theme[key].trim())) {
        next[`theme.${key}`] = `${label} must be a six-digit hex value such as #1d4ed8.`;
      }
    }
    if (!next["theme.text"] && !next["theme.background"] && tooLow) next["theme.text"] = LOW_CONTRAST_MESSAGE;
    setErrors(next);
    setFormError(null);
    return Object.keys(next).length === 0;
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!dirty || !validate()) return;
    mutation.mutate(changes);
  };

  const reset = () =>
    guard(() => {
      setValues(saved);
      setErrors({});
      setFormError(null);
    });

  // What the preview draws: a colour still being typed keeps its saved value.
  const drawnTheme = useMemo<Theme>(() => {
    const next = { ...theme };
    for (const { key } of COLOURS) {
      const value = theme[key].trim().toLowerCase();
      next[key] = isHexColour(value) ? value : saved.theme[key];
    }
    return next;
  }, [theme, saved.theme]);

  const companyLogo = resolveUploadUrl(site.company_logo_url);
  const themeError = errors.theme;

  return (
    <form onSubmit={submit} noValidate className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title="Appearance"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={reset} disabled={!dirty} title={!dirty ? "Nothing has changed yet" : undefined}>
              Reset
            </GhostButton>
            <PrimaryButton
              type="submit"
              disabled={mutation.isPending || !dirty}
              title={!dirty ? "Nothing has changed yet" : undefined}
            >
              {mutation.isPending ? "Saving…" : "Save changes"}
            </PrimaryButton>
          </div>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {(formError || themeError) && <Banner>{formError ?? themeError}</Banner>}
        <div className="grid xl:grid-cols-[minmax(0,30rem)_minmax(0,1fr)]">
          <div className="min-w-0 xl:border-r xl:border-border">
            <FormSection heading="Colours" columns={1} gutter={false}>
              <div>
                <p className="mb-2 text-[13px] text-muted-foreground">Start from a ready-made set, then adjust.</p>
                <div className="flex flex-wrap gap-2">
                  {PALETTES.map((p) => (
                    <button
                      key={p.name}
                      type="button"
                      onClick={() => setTheme(p.colours)}
                      className="flex items-center gap-2 rounded-md border border-border px-2.5 py-1.5 text-[13px] hover:bg-muted/50"
                    >
                      <span className="flex overflow-hidden rounded border border-border" aria-hidden="true">
                        {COLOURS.map(({ key }) => (
                          <span key={key} className="block size-4" style={{ background: p.colours[key] }} />
                        ))}
                      </span>
                      {p.name}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
                {COLOURS.map(({ key, label, help }) => {
                  const value = theme[key];
                  const valid = isHexColour(value.trim());
                  const error = errors[`theme.${key}`];
                  return (
                    <Field key={key} label={label} help={help}>
                      <div className="flex items-center gap-2">
                        <input
                          type="color"
                          aria-label={`Pick the ${label.toLowerCase()}`}
                          value={valid ? value.trim().toLowerCase() : saved.theme[key]}
                          onChange={(e) => setTheme({ [key]: e.target.value })}
                          className="h-9 w-11 shrink-0 cursor-pointer rounded-md border border-border bg-card p-0.5"
                        />
                        <ErpInput
                          value={value}
                          maxLength={7}
                          spellCheck={false}
                          autoComplete="off"
                          placeholder="#1d4ed8"
                          aria-invalid={error ? true : undefined}
                          className="font-mono"
                          onChange={(e) => setTheme({ [key]: e.target.value })}
                        />
                      </div>
                      <FieldError message={error} />
                    </Field>
                  );
                })}
              </div>

              <div
                className={`rounded-md border px-3 py-2.5 text-[13px] ${
                  tooLow ? "border-destructive/30 bg-destructive/5" : "border-border bg-muted/40"
                }`}
              >
                <p className="font-medium">
                  Text on background:{" "}
                  {ratio === null ? "enter both colours to check" : `contrast ${ratio.toFixed(1)} to 1`}
                  {ratio !== null && (tooLow ? `, needs at least ${MIN_CONTRAST}` : ", easy to read")}
                </p>
                {tooLow && !errors["theme.text"] && <p className="mt-1 text-destructive">{LOW_CONTRAST_MESSAGE}</p>}
                {linkRatio !== null && linkRatio < MIN_CONTRAST && (
                  <p className="mt-1 text-amber-700 dark:text-amber-400">
                    Links use the primary colour, which may be hard to read on this background (contrast{" "}
                    {linkRatio.toFixed(1)} to 1). You can still save.
                  </p>
                )}
              </div>
            </FormSection>

            <FormSection heading="Fonts" columns={1} gutter={false}>
              <fieldset>
                <legend className="sr-only">Font pair</legend>
                <div className="grid gap-2 sm:grid-cols-2">
                  {(Object.keys(FONT_PAIR_LABELS) as FontPair[]).map((pair) => (
                    <Choice key={pair} name="fonts" value={pair} current={theme.fonts} onChange={(fonts) => setTheme({ fonts })}>
                      <span className="block text-base font-bold leading-tight" style={{ fontFamily: FONT_FAMILIES[pair].heading }}>
                        {FONT_PAIR_LABELS[pair]}
                      </span>
                      <span className="block text-muted-foreground" style={{ fontFamily: FONT_FAMILIES[pair].body }}>
                        Paragraphs look like this.
                      </span>
                    </Choice>
                  ))}
                </div>
              </fieldset>
              <FieldError message={errors["theme.fonts"]} />
            </FormSection>

            <FormSection heading="Buttons" columns={1} gutter={false}>
              <fieldset>
                <legend className="sr-only">Button shape</legend>
                <div className="grid gap-2 sm:grid-cols-3">
                  {(Object.keys(BUTTON_STYLE_LABELS) as ButtonStyle[]).map((shape) => (
                    <Choice key={shape} name="buttons" value={shape} current={theme.buttons} onChange={(buttons) => setTheme({ buttons })}>
                      <span className="block font-medium">{BUTTON_STYLE_LABELS[shape]}</span>
                      <span
                        aria-hidden="true"
                        className="mt-1.5 inline-block px-3 py-1 text-xs font-semibold"
                        style={{
                          borderRadius: BUTTON_RADIUS[shape],
                          background: drawnTheme.primary,
                          color: readableOn(drawnTheme.primary),
                        }}
                      >
                        Button
                      </span>
                    </Choice>
                  ))}
                </div>
              </fieldset>
              <FieldError message={errors["theme.buttons"]} />
            </FormSection>

            <FormSection heading="Header" columns={1} gutter={false}>
              <fieldset>
                <legend className="sr-only">Header style</legend>
                <div className="grid gap-2">
                  {(Object.keys(HEADER_STYLE_LABELS) as HeaderStyle[]).map((style) => (
                    <Choice key={style} name="header" value={style} current={theme.header} onChange={(header) => setTheme({ header })}>
                      <span className="font-medium">{HEADER_STYLE_LABELS[style]}</span>
                    </Choice>
                  ))}
                </div>
              </fieldset>
              <FieldError message={errors["theme.header"]} />
            </FormSection>

            <FormSection heading="Logo and icon" columns={1} gutter={false}>
              <Field label="Logo" help="Shown in the header of every page.">
                <MediaField
                  file={values.logo}
                  kind="image"
                  missingNote={
                    companyLogo
                      ? "No logo chosen: your company's own logo is used."
                      : "No logo chosen, and your company has no logo: the site shows its name only."
                  }
                  onChange={(logo) => {
                    setValues((prev) => ({ ...prev, logo }));
                    setErrors((prev) => clearField(prev, "logo_media_id"));
                  }}
                />
                {!values.logo && companyLogo && (
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    {/* eslint-disable-next-line @next/next/no-img-element -- stored file */}
                    <img src={companyLogo} alt="Your company's logo" className="h-8 w-auto max-w-32 rounded border border-border bg-card object-contain p-0.5" />
                    Your company&apos;s logo
                  </div>
                )}
                <FieldError message={errors.logo_media_id} />
              </Field>
              <Field label="Browser-tab icon" help="The small picture beside the page title in a browser tab. A square picture works best.">
                <MediaField
                  file={values.favicon}
                  kind="image"
                  missingNote={
                    companyLogo ? "No icon chosen: your company's own logo is used." : "No icon chosen."
                  }
                  onChange={(favicon) => {
                    setValues((prev) => ({ ...prev, favicon }));
                    setErrors((prev) => clearField(prev, "favicon_media_id"));
                  }}
                />
                <FieldError message={errors.favicon_media_id} />
              </Field>
            </FormSection>
          </div>

          <div className="min-w-0 p-6">
            {preview ? (
              <Preview
                data={preview}
                site={site}
                theme={drawnTheme}
                logo={values.logo}
                companyLogoUrl={site.company_logo_url}
              />
            ) : (
              <p className="text-sm text-muted-foreground">
                {previewError ? formErrorFrom(previewError, "Couldn't load the preview.") : "Loading the preview…"}
              </p>
            )}
          </div>
        </div>
      </div>
      {dialog}
    </form>
  );
}

export function AppearanceForm() {
  return <WebsiteGate action="configure">{(site) => <AppearanceFields site={site} />}</WebsiteGate>;
}
