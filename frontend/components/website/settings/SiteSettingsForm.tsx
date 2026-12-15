"use client";

/**
 * Site settings, one form in sections: name and tagline, contact details
 * (a blank one falls back to the company's own), social links, footer text,
 * what search engines see, the announcement bar, maintenance mode and how
 * long messages are kept. Only what changed is sent.
 */

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { Chatter } from "@/components/shared/Chatter/Chatter";
import { MediaField } from "@/components/website/MediaPicker";
import { WebsiteGate } from "@/components/website/WebsiteGate";
import {
  CheckField,
  ErpInput,
  ErpTextarea,
  Field,
  FormSection,
  GhostButton,
  PageHeader,
  PrimaryButton,
} from "@/components/erp";
import { clearField, fieldErrorsFrom, formErrorFrom, type FieldErrors } from "@/lib/api-errors";
import { refreshChatter } from "@/lib/school";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/lib/use-unsaved-changes";
import {
  SITE_RES_MODEL,
  SOCIAL_LABELS,
  SOCIAL_NETWORKS,
  WEB_LIMITS,
  updateSite,
  type Contact,
  type MediaFile,
  type Site,
  type SiteUpdate,
  type SocialNetwork,
} from "@/lib/website";
import { hrefProblem } from "@/lib/website-blocks";

import { Banner, CRUMBS, FieldError, invalidateSite } from "./shared";

type ContactKey = keyof Contact;
const CONTACT_FIELDS: { key: ContactKey; label: string; max: number; long?: boolean }[] = [
  { key: "address", label: "Address", max: WEB_LIMITS.address, long: true },
  { key: "phone", label: "Phone", max: WEB_LIMITS.phone },
  { key: "email", label: "Email", max: WEB_LIMITS.email },
  { key: "hours", label: "Opening hours", max: WEB_LIMITS.hours, long: true },
];

interface Values {
  name: string;
  tagline: string;
  contact: Record<ContactKey, string>;
  social: Record<SocialNetwork, string>;
  footer_text: string;
  seo_title: string;
  seo_description: string;
  share: MediaFile | null;
  verification_tag: string;
  announcement_active: boolean;
  announcement_text: string;
  announcement_link: string;
  maintenance_mode: boolean;
  maintenance_message: string;
  retention: string;
}

function valuesFrom(site: Site): Values {
  return {
    name: site.name,
    tagline: site.tagline ?? "",
    contact: {
      address: site.contact.address ?? "",
      phone: site.contact.phone ?? "",
      email: site.contact.email ?? "",
      hours: site.contact.hours ?? "",
    },
    social: Object.fromEntries(SOCIAL_NETWORKS.map((n) => [n, site.social[n] ?? ""])) as Record<SocialNetwork, string>,
    footer_text: site.footer_text ?? "",
    seo_title: site.seo_title ?? "",
    seo_description: site.seo_description ?? "",
    share: site.share_image,
    verification_tag: site.verification_tag ?? "",
    announcement_active: site.announcement_active,
    announcement_text: site.announcement_text ?? "",
    announcement_link: site.announcement_link ?? "",
    maintenance_mode: site.maintenance_mode,
    maintenance_message: site.maintenance_message ?? "",
    retention: site.submission_retention_days === null ? "" : String(site.submission_retention_days),
  };
}

const blank = (value: string): string | null => value.trim() || null;

/** What changed since `saved`, as the API wants it; empty when nothing did. */
export function settingsChanges(saved: Values, values: Values): SiteUpdate {
  const body: SiteUpdate = {};
  if (values.name.trim() !== saved.name.trim()) body.name = values.name.trim();

  const texts = [
    "tagline", "footer_text", "seo_title", "seo_description", "verification_tag",
    "announcement_text", "announcement_link", "maintenance_message",
  ] as const; // prettier-ignore
  for (const key of texts) {
    if (blank(values[key]) !== blank(saved[key])) body[key] = blank(values[key]);
  }

  // Contact and social links are each stored whole, so each is sent whole.
  if (CONTACT_FIELDS.some(({ key }) => blank(values.contact[key]) !== blank(saved.contact[key]))) {
    body.contact = {
      address: blank(values.contact.address),
      phone: blank(values.contact.phone),
      email: blank(values.contact.email),
      hours: blank(values.contact.hours),
    };
  }
  if (SOCIAL_NETWORKS.some((n) => blank(values.social[n]) !== blank(saved.social[n]))) {
    body.social = Object.fromEntries(
      SOCIAL_NETWORKS.filter((n) => blank(values.social[n])).map((n) => [n, values.social[n].trim()]),
    );
  }

  if ((values.share?.id ?? null) !== (saved.share?.id ?? null)) body.share_media_id = values.share?.id ?? null;
  if (values.announcement_active !== saved.announcement_active) body.announcement_active = values.announcement_active;
  if (values.maintenance_mode !== saved.maintenance_mode) body.maintenance_mode = values.maintenance_mode;
  if (values.retention.trim() !== saved.retention.trim()) {
    body.submission_retention_days = values.retention.trim() ? Number(values.retention.trim()) : null;
  }
  return body;
}

/** Every problem the server would refuse, keyed as the server keys them. */
export function settingsProblems(values: Values): FieldErrors {
  const errors: FieldErrors = {};
  if (!values.name.trim()) errors.name = "Site name is required.";

  const email = values.contact.email.trim();
  if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    errors["contact.email"] = "Email must be a valid email address, such as office@example.org.";
  }

  for (const network of SOCIAL_NETWORKS) {
    const url = values.social[network].trim();
    if (url && !/^https?:\/\/\S+$/i.test(url)) {
      errors[`social.${network}`] = `${SOCIAL_LABELS[network]} link must start with http:// or https://.`;
    }
  }

  const tag = values.verification_tag.trim();
  if (tag && !/^[A-Za-z0-9_\-=.]+$/.test(tag)) {
    errors.verification_tag = "Verification code can only have letters, digits and - _ = .";
  }

  if (values.announcement_active && !values.announcement_text.trim()) {
    errors.announcement_text = "Announcement text is required while the bar is on.";
  }
  const link = hrefProblem(values.announcement_link, "Announcement link");
  if (link) errors.announcement_link = link;

  const days = values.retention.trim();
  if (days) {
    const n = Number(days);
    if (!/^\d+$/.test(days) || n < 1 || n > WEB_LIMITS.retentionDays) {
      errors.submission_retention_days = `Days to keep messages must be a whole number from 1 to ${WEB_LIMITS.retentionDays}.`;
    }
  }
  return errors;
}

function Counter({ value, max }: { value: string; max: number }) {
  return (
    <span className="text-xs tabular-nums text-muted-foreground" aria-label={`${value.length} of ${max} characters used`}>
      {value.length} / {max}
    </span>
  );
}

function SettingsFields({ site }: { site: Site }) {
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState<Values>(() => valuesFrom(site));
  const [values, setValues] = useState<Values>(() => valuesFrom(site));
  const [primaryUrl, setPrimaryUrl] = useState(site.primary_url);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  /** True after a refused Save, so the list of problems shows above the form. */
  const [listed, setListed] = useState(false);

  const changes = settingsChanges(saved, values);
  const dirty = Object.keys(changes).length > 0;

  const mutation = useMutation({
    mutationFn: (body: SiteUpdate) => updateSite(body),
    onSuccess: (next) => {
      setErrors({});
      setFormError(null);
      setListed(false);
      setSaved(valuesFrom(next));
      setValues(valuesFrom(next));
      setPrimaryUrl(next.primary_url);
      invalidateSite(queryClient);
      refreshChatter(SITE_RES_MODEL, next.id);
      toast("Saved");
    },
    onError: (err) => {
      setErrors(fieldErrorsFrom(err));
      setListed(false);
      setFormError(formErrorFrom(err, "Couldn't save the settings."));
    },
  });

  const { guard, dialog } = useUnsavedChanges(dirty && !mutation.isPending);

  const clear = (...fields: string[]) => {
    setErrors((prev) => fields.reduce((next, field) => clearField(next, field), prev));
    setFormError(null);
  };
  const set = <K extends keyof Values>(field: K, value: Values[K], ...also: string[]) => {
    setValues((prev) => ({ ...prev, [field]: value }));
    clear(field, ...also);
  };
  const setContact = (key: ContactKey, value: string) => {
    setValues((prev) => ({ ...prev, contact: { ...prev.contact, [key]: value } }));
    clear(`contact.${key}`, "contact");
  };
  const setSocial = (network: SocialNetwork, value: string) => {
    setValues((prev) => ({ ...prev, social: { ...prev.social, [network]: value } }));
    clear(`social.${network}`, "social");
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!dirty) return;
    const problems = settingsProblems(values);
    setErrors(problems);
    setFormError(null);
    setListed(Object.keys(problems).length > 0);
    if (Object.keys(problems).length > 0) return;
    mutation.mutate(changes);
  };

  const discard = () =>
    guard(() => {
      setValues(saved);
      setErrors({});
      setFormError(null);
      setListed(false);
    });

  const company = site.company_contact;
  const problemList = listed ? Object.values(errors) : [];
  // Errors the server filed under a key no input here carries.
  const orphan = ["contact", "social", "share_media_id"].map((key) => errors[key]).filter(Boolean);

  const searchTitle = values.seo_title.trim() || values.name.trim() || "Your site name";
  const searchDescription =
    values.seo_description.trim() ||
    values.tagline.trim() ||
    "Add a description so people know what the site is about before they open it.";

  return (
    <form onSubmit={submit} noValidate className="flex h-full min-h-0 flex-col">
      <PageHeader
        crumbs={CRUMBS}
        title="Site settings"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <GhostButton onClick={discard} disabled={!dirty} title={!dirty ? "Nothing has changed yet" : undefined}>
              Discard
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
        {formError && <Banner>{formError}</Banner>}
        {!listed && orphan.length > 0 && <Banner>{orphan.join(" ")}</Banner>}
        {problemList.length > 0 && (
          <Banner>
            <p className="font-medium">Fix {problemList.length === 1 ? "this" : "these"} before saving:</p>
            <ul className="mt-1 list-disc pl-5">
              {problemList.map((message) => (
                <li key={message}>{message}</li>
              ))}
            </ul>
          </Banner>
        )}

        <FormSection heading="Your site" columns={2}>
          <Field label="Site name" required help="Shown in the header, the footer and the browser tab.">
            <ErpInput
              value={values.name}
              maxLength={WEB_LIMITS.name}
              aria-invalid={errors.name ? true : undefined}
              onChange={(e) => set("name", e.target.value)}
            />
            <FieldError message={errors.name} />
          </Field>
          <Field label="Tagline" help="A few words about who you are. Optional.">
            <ErpInput value={values.tagline} maxLength={WEB_LIMITS.tagline} onChange={(e) => set("tagline", e.target.value)} />
            <FieldError message={errors.tagline} />
          </Field>
        </FormSection>

        <FormSection heading="Contact details" columns={2}>
          <p className="text-[13px] text-muted-foreground md:col-span-2">
            Shown in the footer and on contact blocks. Blank uses your company details.
          </p>
          {CONTACT_FIELDS.map(({ key, label, max, long }) => {
            const error = errors[`contact.${key}`];
            const fallback = company[key] ?? "";
            const common = {
              value: values.contact[key],
              maxLength: max,
              placeholder: fallback,
              "aria-invalid": error ? (true as const) : undefined,
            };
            return (
              <Field
                key={key}
                label={label}
                help={
                  values.contact[key].trim()
                    ? undefined
                    : fallback
                      ? "Blank uses your company details."
                      : "Blank, and your company details have none: nothing is shown."
                }
              >
                {long ? (
                  <ErpTextarea {...common} rows={2} onChange={(e) => setContact(key, e.target.value)} />
                ) : (
                  <ErpInput
                    {...common}
                    type={key === "email" ? "email" : key === "phone" ? "tel" : "text"}
                    onChange={(e) => setContact(key, e.target.value)}
                  />
                )}
                <FieldError message={error} />
              </Field>
            );
          })}
        </FormSection>

        <FormSection heading="Social links" columns={2}>
          <p className="text-[13px] text-muted-foreground md:col-span-2">
            The full address of each page, starting with https://. Blank ones are left off the site.
          </p>
          {SOCIAL_NETWORKS.map((network) => {
            const error = errors[`social.${network}`];
            return (
              <Field key={network} label={SOCIAL_LABELS[network]}>
                <ErpInput
                  type="url"
                  inputMode="url"
                  value={values.social[network]}
                  maxLength={WEB_LIMITS.url}
                  placeholder="https://"
                  aria-invalid={error ? true : undefined}
                  onChange={(e) => setSocial(network, e.target.value)}
                />
                <FieldError message={error} />
              </Field>
            );
          })}
        </FormSection>

        <FormSection heading="Footer" columns={1}>
          <Field label="Footer text" help="A short note at the bottom of every page, such as a registration number. Optional.">
            <ErpTextarea
              rows={3}
              value={values.footer_text}
              maxLength={WEB_LIMITS.footer}
              onChange={(e) => set("footer_text", e.target.value)}
            />
            <FieldError message={errors.footer_text} />
          </Field>
        </FormSection>

        <FormSection heading="Search engines" columns={2}>
          <div className="space-y-5">
            <Field label="Title in search results" help="Blank uses the site name.">
              <ErpInput
                value={values.seo_title}
                maxLength={WEB_LIMITS.seoTitle}
                placeholder={values.name}
                onChange={(e) => set("seo_title", e.target.value)}
              />
              <div className="flex justify-between gap-2">
                <FieldError message={errors.seo_title} />
                <span className="ml-auto">
                  <Counter value={values.seo_title} max={WEB_LIMITS.seoTitle} />
                </span>
              </div>
            </Field>
            <Field label="Description in search results" help="One or two sentences about the site.">
              <ErpTextarea
                rows={3}
                value={values.seo_description}
                maxLength={WEB_LIMITS.seoDescription}
                onChange={(e) => set("seo_description", e.target.value)}
              />
              <div className="flex justify-between gap-2">
                <FieldError message={errors.seo_description} />
                <span className="ml-auto">
                  <Counter value={values.seo_description} max={WEB_LIMITS.seoDescription} />
                </span>
              </div>
            </Field>
          </div>
          <div className="space-y-5">
            <div>
              <p className="mb-1.5 text-[13px]">How it could look in search results</p>
              <div className="rounded-lg border border-border bg-card p-4" data-testid="search-preview">
                <p className="truncate text-xs text-muted-foreground" title={primaryUrl ?? undefined}>
                  {primaryUrl ?? "The site has no address yet"}
                </p>
                <p className="truncate text-base text-blue-700 dark:text-blue-400" title={searchTitle}>
                  {searchTitle}
                </p>
                <p className="line-clamp-2 break-words text-[13px] text-muted-foreground">{searchDescription}</p>
              </div>
            </div>
            <Field label="Share picture" help="Shown when someone shares a link to the site. Optional.">
              <MediaField
                file={values.share}
                kind="image"
                missingNote="No picture chosen."
                onChange={(share) => set("share", share, "share_media_id")}
              />
              <FieldError message={errors.share_media_id} />
            </Field>
          </div>
          <Field
            label="Search console verification code"
            help="The code a search engine gives you to prove the site is yours. Paste only the code, not the whole tag."
          >
            <ErpInput
              value={values.verification_tag}
              maxLength={WEB_LIMITS.verification}
              spellCheck={false}
              autoComplete="off"
              className="font-mono"
              aria-invalid={errors.verification_tag ? true : undefined}
              onChange={(e) => set("verification_tag", e.target.value)}
            />
            <FieldError message={errors.verification_tag} />
          </Field>
        </FormSection>

        <FormSection heading="Announcement bar" columns={2}>
          <CheckField
            className="md:col-span-2"
            label="Show an announcement bar"
            help="A line across the top of every page, for news that can't wait."
            checked={values.announcement_active}
            onChange={(v) => set("announcement_active", v, "announcement_text")}
          />
          <Field label="Announcement text" required={values.announcement_active}>
            <ErpInput
              value={values.announcement_text}
              maxLength={WEB_LIMITS.announcement}
              aria-invalid={errors.announcement_text ? true : undefined}
              onChange={(e) => set("announcement_text", e.target.value)}
            />
            <FieldError message={errors.announcement_text} />
          </Field>
          <Field label="Announcement link" help="Where the bar leads when clicked: a page such as /news, or a full address. Optional.">
            <ErpInput
              value={values.announcement_link}
              maxLength={WEB_LIMITS.url}
              placeholder="/news"
              aria-invalid={errors.announcement_link ? true : undefined}
              onChange={(e) => set("announcement_link", e.target.value)}
            />
            <FieldError message={errors.announcement_link} />
          </Field>
        </FormSection>

        <FormSection heading="Maintenance mode" columns={1}>
          <CheckField
            label="Put the site in maintenance mode"
            help="For when the site is being reworked."
            checked={values.maintenance_mode}
            onChange={(v) => set("maintenance_mode", v)}
          />
          {values.maintenance_mode && (
            <p
              role="status"
              className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2.5 text-[13px] text-amber-800 dark:text-amber-300"
            >
              While this is on, visitors see only the message below. No page, news post, event or form can be
              opened until you switch it off.
            </p>
          )}
          <Field label="Message for visitors" help="Blank shows: This site is being updated. Please come back soon.">
            <ErpTextarea
              rows={3}
              value={values.maintenance_message}
              maxLength={WEB_LIMITS.maintenance}
              onChange={(e) => set("maintenance_message", e.target.value)}
            />
            <FieldError message={errors.maintenance_message} />
          </Field>
        </FormSection>

        <FormSection heading="Messages from forms" columns={2}>
          <Field
            label="Days to keep messages"
            help="Messages older than this are deleted. Blank keeps them until someone deletes them. Spam is always removed after 30 days."
          >
            <ErpInput
              inputMode="numeric"
              className="w-32"
              value={values.retention}
              maxLength={4}
              placeholder="Kept"
              aria-invalid={errors.submission_retention_days ? true : undefined}
              onChange={(e) => set("retention", e.target.value, "submission_retention_days")}
            />
            <FieldError message={errors.submission_retention_days} />
          </Field>
        </FormSection>
      </div>
      {dialog}
    </form>
  );
}

export function SiteSettingsForm() {
  return (
    <WebsiteGate action="configure">
      {(site) => (
        <>
          <SettingsFields site={site} />
          {/* Outside the form: settings, addresses, menus, redirects, files and deletions. */}
          <div className="px-6 pb-10">
            <Chatter resModel={SITE_RES_MODEL} resId={site.id} title="Site history" />
          </div>
        </>
      )}
    </WebsiteGate>
  );
}
