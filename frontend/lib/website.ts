/**
 * Website data layer: the site and its look, pages, media, news, events,
 * forms and the messages they collect. Mirrors
 * `backend/app/api/v1/website/schemas.py`; the blocks a page is made of are
 * in `lib/website-blocks.ts`.
 *
 * One label map per enum (CB-17): lists, badges and messages use these,
 * never the raw value.
 */

import { apiClient } from "@/lib/api-client";
import type { BulkDeleteResult, Page, Ref } from "@/lib/school";
import type { MediaFile } from "@/lib/website-blocks";
import type { SocialNetwork } from "@/lib/website-site";

export type { BulkDeleteFailure, BulkDeleteResult, Page, Ref } from "@/lib/school";
export type { MediaFile } from "@/lib/website-blocks";

const BASE = "/website";

/** Query string from an object, dropping empty values. */
function qs(params: object): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

/** Chatter models (audit trails). */
export const PAGE_RES_MODEL = "web_pages";
/** The site's own history: settings, addresses, menus, redirects, files, deletions. */
export const SITE_RES_MODEL = "web_sites";
export const POST_RES_MODEL = "web_posts";
export const EVENT_RES_MODEL = "web_events";
export const FORM_RES_MODEL = "web_forms";

/** Column lengths and bounds, for `maxLength`/`max` on inputs (CB-07, CB-10). */
export const WEB_LIMITS = {
  search: 200,
  name: 120,
  title: 200,
  slug: 120,
  path: 300,
  url: 500,
  host: 253,
  tagline: 200,
  seoTitle: 70,
  seoDescription: 200,
  alt: 300,
  fileName: 255,
  footer: 500,
  address: 400,
  phone: 40,
  email: 254,
  hours: 300,
  verification: 200,
  announcement: 300,
  maintenance: 500,
  retentionDays: 3650,
  excerpt: 400,
  location: 200,
  summary: 400,
  reason: 500,
  navLabel: 60,
  navItems: 60,
  navChildren: 12,
  fieldLabel: 120,
  fieldKey: 40,
  helpText: 200,
  placeholder: 100,
  option: 100,
  options: 30,
  formFields: 30,
  submitLabel: 40,
  successMessage: 500,
  notifyEmails: 10,
  notes: 4000,
  imageBytes: 10 * 1024 * 1024,
  documentBytes: 20 * 1024 * 1024,
} as const;

/** Addresses the site itself answers on; a page or post can't take them. */
export const RESERVED_SLUGS = [
  "news", "events", "apply", "api", "site", "sitemap.xml", "robots.txt",
  "favicon.ico", "_next", "uploads", "admin", "login",
]; // prettier-ignore

/** "Our Staff & Board" → "our-staff-board" (the server's `slugify`). */
export function slugify(text: string): string {
  return text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, WEB_LIMITS.slug)
    .replace(/-+$/g, "");
}

/** Why an address can't be used, or null. The server's `clean_slug`. */
export function slugProblem(value: string, label = "Address"): string | null {
  const v = value.trim().toLowerCase().replace(/^\/+|\/+$/g, "");
  if (!v) return null;
  if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(v)) {
    return `${label} can only have lowercase letters, digits and hyphens.`;
  }
  if (RESERVED_SLUGS.includes(v)) return `${label} '${v}' is used by the site itself.`;
  return null;
}

// ── Vocabulary ────────────────────────────────────────────────────────────────

export type PageStatus = "draft" | "published";
export const PAGE_STATUS_LABELS: Record<PageStatus, string> = {
  draft: "Draft",
  published: "Published",
};

export type PostKind = "news" | "announcement";
export const POST_KIND_LABELS: Record<PostKind, string> = {
  news: "News",
  announcement: "Announcement",
};

export type PostStatus = "draft" | "scheduled" | "published";
export const POST_STATUS_LABELS: Record<PostStatus, string> = {
  draft: "Draft",
  scheduled: "Scheduled",
  published: "Published",
};

export type MediaKind = "image" | "document";
export const MEDIA_KIND_LABELS: Record<MediaKind, string> = {
  image: "Image",
  document: "Document",
};

export type DomainKind = "subdomain" | "custom";
export const DOMAIN_KIND_LABELS: Record<DomainKind, string> = {
  subdomain: "Free address",
  custom: "Own domain",
};

export type SubmissionStatus = "new" | "read" | "replied" | "spam" | "archived";
export const SUBMISSION_STATUSES: SubmissionStatus[] = ["new", "read", "replied", "spam", "archived"];
export const SUBMISSION_STATUS_LABELS: Record<SubmissionStatus, string> = {
  new: "New",
  read: "Read",
  replied: "Replied",
  spam: "Spam",
  archived: "Archived",
};
export const SUBMISSION_STATUS_TONE: Record<SubmissionStatus, "good" | "warn" | "info" | "neutral"> = {
  new: "info",
  read: "neutral",
  replied: "good",
  spam: "warn",
  archived: "neutral",
};

export type FieldType =
  | "text" | "long_text" | "email" | "phone" | "number" | "date" | "choice"
  | "checkbox" | "consent"; // prettier-ignore
export const FIELD_TYPES: FieldType[] = [
  "text", "long_text", "email", "phone", "number", "date", "choice", "checkbox", "consent",
]; // prettier-ignore
export const FIELD_TYPE_LABELS: Record<FieldType, string> = {
  text: "Short text",
  long_text: "Long text",
  email: "Email",
  phone: "Phone",
  number: "Number",
  date: "Date",
  choice: "Choice from a list",
  checkbox: "Tick box",
  consent: "Consent (must be ticked)",
};

export type FontPair = "modern" | "classic" | "friendly" | "elegant";
export const FONT_PAIR_LABELS: Record<FontPair, string> = {
  modern: "Modern",
  classic: "Classic",
  friendly: "Friendly",
  elegant: "Elegant",
};
export type ButtonStyle = "rounded" | "pill" | "square";
export const BUTTON_STYLE_LABELS: Record<ButtonStyle, string> = {
  rounded: "Rounded",
  pill: "Pill",
  square: "Square",
};
export type HeaderStyle = "standard" | "centred" | "minimal";
export const HEADER_STYLE_LABELS: Record<HeaderStyle, string> = {
  standard: "Logo left, menu right",
  centred: "Logo above the menu",
  minimal: "Logo and a menu button",
};

export { SOCIAL_LABELS, SOCIAL_NETWORKS, type SocialNetwork } from "@/lib/website-site";

// ── Theme ─────────────────────────────────────────────────────────────────────

export interface Theme {
  primary: string;
  accent: string;
  background: string;
  text: string;
  fonts: FontPair;
  buttons: ButtonStyle;
  header: HeaderStyle;
}

export const DEFAULT_THEME: Theme = {
  primary: "#1d4ed8",
  accent: "#f59e0b",
  background: "#ffffff",
  text: "#111827",
  fonts: "modern",
  buttons: "rounded",
  header: "standard",
};

function luminance(hex: string): number {
  const channel = (value: number) => {
    const c = value / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

export function isHexColour(value: string): boolean {
  return /^#[0-9a-fA-F]{6}$/.test(value);
}

/** WCAG contrast between two hex colours (1 = none, 21 = black on white). */
export function contrastRatio(a: string, b: string): number {
  if (!isHexColour(a) || !isHexColour(b)) return 1;
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** Black or white, whichever reads better on `hex`. */
export function readableOn(hex: string): string {
  return contrastRatio("#ffffff", hex) >= contrastRatio("#000000", hex) ? "#ffffff" : "#000000";
}

// ── Site ──────────────────────────────────────────────────────────────────────

export interface Contact {
  address: string | null;
  phone: string | null;
  email: string | null;
  hours: string | null;
}

export interface Site {
  id: string;
  name: string;
  tagline: string | null;
  is_published: boolean;
  published_at: string | null;
  theme: Theme;
  logo: MediaFile | null;
  favicon: MediaFile | null;
  company_logo_url: string | null;
  contact: Contact;
  company_contact: Contact;
  social: Partial<Record<SocialNetwork, string>>;
  footer_text: string | null;
  seo_title: string | null;
  seo_description: string | null;
  share_image: MediaFile | null;
  verification_tag: string | null;
  announcement_active: boolean;
  announcement_text: string | null;
  announcement_link: string | null;
  maintenance_mode: boolean;
  maintenance_message: string | null;
  submission_retention_days: number | null;
  primary_url: string | null;
  publish_problems: string[];
}

export interface SiteState {
  exists: boolean;
  site: Site | null;
  suggested_name: string;
  base_domain: string | null;
}

export interface SiteUpdate {
  name?: string;
  tagline?: string | null;
  theme?: Theme;
  logo_media_id?: string | null;
  favicon_media_id?: string | null;
  contact?: Contact;
  social?: Partial<Record<SocialNetwork, string | null>>;
  footer_text?: string | null;
  seo_title?: string | null;
  seo_description?: string | null;
  share_media_id?: string | null;
  verification_tag?: string | null;
  announcement_active?: boolean;
  announcement_text?: string | null;
  announcement_link?: string | null;
  maintenance_mode?: boolean;
  maintenance_message?: string | null;
  submission_retention_days?: number | null;
}

export const fetchSiteState = () => apiClient.get<SiteState>(`${BASE}/site`);
export const createSite = (body: { name?: string | null; with_starter_pages: boolean }) =>
  apiClient.post<Site>(`${BASE}/site`, body);
export const updateSite = (body: SiteUpdate) => apiClient.patch<Site>(`${BASE}/site`, body);
export const publishSite = (is_published: boolean) =>
  apiClient.post<Site>(`${BASE}/site/publish`, { is_published });

// ── Dashboard ─────────────────────────────────────────────────────────────────

export interface Dashboard {
  exists: boolean;
  is_published: boolean;
  maintenance_mode: boolean;
  primary_url: string | null;
  pages: number;
  published_pages: number;
  unpublished_changes: number;
  posts: number;
  scheduled_posts: number;
  upcoming_events: number;
  new_submissions: number;
  /** The last 30 days, oldest first. */
  views: { day: string; views: number }[];
  views_30_days: number;
  views_previous_30_days: number;
  top_pages: { path: string; title: string | null; views: number }[];
  recent_submissions: SubmissionListItem[];
  to_do: string[];
}

export const fetchDashboard = () => apiClient.get<Dashboard>(`${BASE}/dashboard`);

// ── Domains ───────────────────────────────────────────────────────────────────

export interface Domain {
  id: string;
  hostname: string;
  kind: DomainKind;
  is_primary: boolean;
  verified_at: string | null;
  last_checked_at: string | null;
  last_check_error: string | null;
  url: string;
}

export const listDomains = () => apiClient.get<Domain[]>(`${BASE}/domains`);
export const addDomain = (body: { kind: DomainKind; value: string }) =>
  apiClient.post<Domain>(`${BASE}/domains`, body);
/** Answers with every address, since making one the main one changes another. */
export const makeDomainPrimary = (id: string) =>
  apiClient.post<Domain[]>(`${BASE}/domains/${id}/primary`, {});
export const checkDomain = (id: string) => apiClient.post<Domain>(`${BASE}/domains/${id}/check`, {});
/** Answers with the addresses left (another may have become the main one). */
export const deleteDomain = (id: string) => apiClient.delete<Domain[]>(`${BASE}/domains/${id}`);

// ── Navigation ────────────────────────────────────────────────────────────────

export type NavLocation = "header" | "footer";

export interface NavItem {
  id: string;
  label: string;
  page_id: string | null;
  page_title: string | null;
  /** False when the page it points at is not public: visitors don't see it. */
  page_is_public: boolean;
  url: string | null;
  href: string;
  open_in_new_tab: boolean;
  children: NavItem[];
}

export interface NavItemIn {
  label: string;
  page_id: string | null;
  url: string | null;
  open_in_new_tab: boolean;
  children: NavItemIn[];
}

export interface Nav {
  header: NavItem[];
  footer: NavItem[];
}

export const fetchNav = () => apiClient.get<Nav>(`${BASE}/nav`);
export const saveNav = (location: NavLocation, items: NavItemIn[]) =>
  apiClient.put<Nav>(`${BASE}/nav/${location}`, { items });

// ── Redirects ─────────────────────────────────────────────────────────────────

export interface Redirect {
  id: string;
  from_path: string;
  to_path: string;
  is_automatic: boolean;
  created_at: string;
}

export interface ListParams {
  q?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export const listRedirects = (params: ListParams) =>
  apiClient.get<Page<Redirect>>(`${BASE}/redirects${qs(params)}`);
export const createRedirect = (body: { from_path: string; to_path: string }) =>
  apiClient.post<Redirect>(`${BASE}/redirects`, body);
export const updateRedirect = (id: string, body: { from_path: string; to_path: string }) =>
  apiClient.put<Redirect>(`${BASE}/redirects/${id}`, body);
export const deleteRedirect = (id: string) => apiClient.delete<void>(`${BASE}/redirects/${id}`);
export const bulkDeleteRedirects = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/redirects/bulk-delete`, { ids });

// ── Media ─────────────────────────────────────────────────────────────────────

export interface MediaItem extends MediaFile {
  uploaded_by: Ref | null;
  created_at: string;
  /** Where it is used ("Page: Home"); a file in use can't be deleted. */
  used_in: string[];
}

export const MEDIA_ACCEPT = "image/jpeg,image/png,application/pdf";
export const IMAGE_ACCEPT = "image/jpeg,image/png";

/** Why a file can't be uploaded, or null. The server checks again. */
export function uploadProblem(file: File, kind?: MediaKind): string | null {
  const isImage = file.type === "image/jpeg" || file.type === "image/png";
  const isPdf = file.type === "application/pdf";
  if (kind === "image" && !isImage) return `${file.name}: choose a JPEG or PNG picture.`;
  if (kind === "document" && !isPdf) return `${file.name}: choose a PDF.`;
  if (!isImage && !isPdf) return `${file.name}: only JPEG, PNG and PDF files can be uploaded.`;
  if (isImage && file.size > WEB_LIMITS.imageBytes) return `${file.name}: pictures must be 10 MB or smaller.`;
  if (isPdf && file.size > WEB_LIMITS.documentBytes) return `${file.name}: documents must be 20 MB or smaller.`;
  if (file.size === 0) return `${file.name} is empty.`;
  return null;
}

/** `missing_alt`: only pictures with no description. */
export const listMedia = (params: ListParams & { kind?: MediaKind; missing_alt?: boolean }) =>
  apiClient.get<Page<MediaItem>>(`${BASE}/media${qs(params)}`);
export const fetchMedia = (id: string) => apiClient.get<MediaItem>(`${BASE}/media/${id}`);
export function uploadMedia(file: File, altText?: string) {
  const form = new FormData();
  form.append("file", file);
  if (altText?.trim()) form.append("alt_text", altText.trim());
  return apiClient.postForm<MediaItem>(`${BASE}/media`, form);
}
export const updateMedia = (id: string, body: { alt_text?: string | null; file_name?: string }) =>
  apiClient.patch<MediaItem>(`${BASE}/media/${id}`, body);
export const deleteMedia = (id: string) => apiClient.delete<void>(`${BASE}/media/${id}`);
export const bulkDeleteMedia = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/media/bulk-delete`, { ids });

// ── Pages ─────────────────────────────────────────────────────────────────────

export interface PageListItem {
  id: string;
  title: string;
  slug: string;
  path: string;
  is_home: boolean;
  status: PageStatus;
  has_unpublished_changes: boolean;
  block_count: number;
  published_at: string | null;
  updated_at: string;
  updated_by: Ref | null;
}

export interface WebPage extends PageListItem {
  draft_content: Record<string, unknown>[];
  /** Files the draft points at, by id. */
  media: Record<string, MediaFile>;
  seo_title: string | null;
  seo_description: string | null;
  share_image: MediaFile | null;
  no_index: boolean;
  published_by: Ref | null;
  version_count: number;
  public_url: string | null;
}

export interface PageVersionItem {
  id: string;
  number: number;
  title: string;
  block_count: number;
  published_by: Ref | null;
  created_at: string;
}

export interface PageVersion extends PageVersionItem {
  content: Record<string, unknown>[];
  media: Record<string, MediaFile>;
}

export interface PageTemplate {
  key: string;
  name: string;
  description: string;
}

export interface PageOption {
  id: string;
  title: string;
  path: string;
  is_public: boolean;
}

export interface PageUpdate {
  title?: string;
  slug?: string;
  is_home?: boolean;
  seo_title?: string | null;
  seo_description?: string | null;
  share_media_id?: string | null;
  no_index?: boolean;
}

/** `status`: draft, published, or `changed` (published with newer edits). */
export const listPages = (params: ListParams & { status?: string }) =>
  apiClient.get<Page<PageListItem>>(`${BASE}/pages${qs(params)}`);
export const fetchPageOptions = () => apiClient.get<PageOption[]>(`${BASE}/pages/options`);
export const fetchPageTemplates = () => apiClient.get<PageTemplate[]>(`${BASE}/pages/templates`);
export const createPage = (body: { title: string; slug?: string | null; template?: string | null; copy_of?: string | null }) =>
  apiClient.post<WebPage>(`${BASE}/pages`, body);
export const fetchPage = (id: string) => apiClient.get<WebPage>(`${BASE}/pages/${id}`);
export const updatePage = (id: string, body: PageUpdate) =>
  apiClient.patch<WebPage>(`${BASE}/pages/${id}`, body);
/** Saves the whole draft. 409 when someone else saved since `base_updated_at`. */
export const savePageContent = (id: string, content: unknown[], base_updated_at: string | null) =>
  apiClient.put<WebPage>(`${BASE}/pages/${id}/content`, { content, base_updated_at });
export const publishPage = (id: string) => apiClient.post<WebPage>(`${BASE}/pages/${id}/publish`, {});
export const unpublishPage = (id: string, reason: string) =>
  apiClient.post<WebPage>(`${BASE}/pages/${id}/unpublish`, { reason });
export const discardPageDraft = (id: string) => apiClient.post<WebPage>(`${BASE}/pages/${id}/discard`, {});
export const listPageVersions = (id: string) =>
  apiClient.get<PageVersionItem[]>(`${BASE}/pages/${id}/versions`);
export const fetchPageVersion = (id: string, versionId: string) =>
  apiClient.get<PageVersion>(`${BASE}/pages/${id}/versions/${versionId}`);
export const restorePageVersion = (id: string, versionId: string) =>
  apiClient.post<WebPage>(`${BASE}/pages/${id}/versions/${versionId}/restore`, {});
export const deletePage = (id: string) => apiClient.delete<void>(`${BASE}/pages/${id}`);
export const bulkDeletePages = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/pages/bulk-delete`, { ids });

// ── Posts ─────────────────────────────────────────────────────────────────────

export interface PostListItem {
  id: string;
  title: string;
  slug: string;
  path: string;
  kind: PostKind;
  excerpt: string | null;
  is_pinned: boolean;
  status: PostStatus;
  publish_at: string | null;
  published_at: string | null;
  author: Ref | null;
  cover: MediaFile | null;
  updated_at: string;
}

export interface Post extends PostListItem {
  body: string;
  seo_description: string | null;
  public_url: string | null;
}

export interface PostIn {
  title: string;
  slug?: string | null;
  kind: PostKind;
  excerpt: string | null;
  body: string;
  cover_media_id: string | null;
  is_pinned: boolean;
  seo_description: string | null;
}

export const listPosts = (params: ListParams & { status?: PostStatus; kind?: PostKind }) =>
  apiClient.get<Page<PostListItem>>(`${BASE}/posts${qs(params)}`);
export const fetchPost = (id: string) => apiClient.get<Post>(`${BASE}/posts/${id}`);
export const createPost = (body: PostIn) => apiClient.post<Post>(`${BASE}/posts`, body);
export const updatePost = (id: string, body: Partial<PostIn>) =>
  apiClient.patch<Post>(`${BASE}/posts/${id}`, body);
/** Publish now (no time) or at `publish_at` (ISO, with a time zone, still to come). */
export const publishPost = (id: string, publish_at?: string | null) =>
  apiClient.post<Post>(`${BASE}/posts/${id}/publish`, { publish_at: publish_at ?? null });
export const unpublishPost = (id: string, reason: string) =>
  apiClient.post<Post>(`${BASE}/posts/${id}/unpublish`, { reason });
export const deletePost = (id: string) => apiClient.delete<void>(`${BASE}/posts/${id}`);
export const bulkDeletePosts = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/posts/bulk-delete`, { ids });

// ── Events ────────────────────────────────────────────────────────────────────

export interface EventListItem {
  id: string;
  title: string;
  slug: string;
  path: string;
  is_all_day: boolean;
  start_date: string;
  end_date: string | null;
  /** "HH:MM" in the company's time. */
  start_time: string | null;
  end_time: string | null;
  location: string | null;
  summary: string | null;
  is_published: boolean;
  is_past: boolean;
  cover: MediaFile | null;
  updated_at: string;
}

export interface WebEvent extends EventListItem {
  description: string;
  public_url: string | null;
}

export interface EventIn {
  title: string;
  slug?: string | null;
  is_all_day: boolean;
  start_date: string;
  end_date: string | null;
  start_time: string | null;
  end_time: string | null;
  location: string | null;
  summary: string | null;
  description: string;
  cover_media_id: string | null;
  is_published: boolean;
}

/** `when`: upcoming or past. */
export const listEvents = (params: ListParams & { when?: string; published?: boolean }) =>
  apiClient.get<Page<EventListItem>>(`${BASE}/events${qs(params)}`);
export const fetchEvent = (id: string) => apiClient.get<WebEvent>(`${BASE}/events/${id}`);
export const createEvent = (body: EventIn) => apiClient.post<WebEvent>(`${BASE}/events`, body);
export const updateEvent = (id: string, body: Partial<EventIn>) =>
  apiClient.patch<WebEvent>(`${BASE}/events/${id}`, body);
export const deleteEvent = (id: string) => apiClient.delete<void>(`${BASE}/events/${id}`);
export const bulkDeleteEvents = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/events/bulk-delete`, { ids });

// ── Forms ─────────────────────────────────────────────────────────────────────

export interface FormField {
  /** What the answer is stored under; the server makes it from the label when blank. */
  key: string | null;
  label: string;
  type: FieldType;
  required: boolean;
  help_text: string | null;
  placeholder: string | null;
  options: string[];
}

export interface FormListItem {
  id: string;
  name: string;
  is_active: boolean;
  field_count: number;
  submission_count: number;
  new_count: number;
  /** Pages whose draft or public copy shows this form. */
  used_on: string[];
  updated_at: string;
}

export interface WebForm extends FormListItem {
  fields: FormField[];
  submit_label: string;
  success_message: string;
  notify_emails: string[];
}

export interface FormIn {
  name: string;
  fields: FormField[];
  submit_label: string;
  success_message: string;
  notify_emails: string[];
  is_active: boolean;
}

export interface FormOption {
  id: string;
  name: string;
  is_active: boolean;
}

export interface FormExport {
  form: string;
  /** Messages the form has (spam left out); more than `rows` when cut short. */
  total: number;
  truncated: boolean;
  columns: { key: string; label: string }[];
  rows: { received: string; status: string; answers: Record<string, string> }[];
}

export const listForms = (params: ListParams & { active?: boolean }) =>
  apiClient.get<Page<FormListItem>>(`${BASE}/forms${qs(params)}`);
export const fetchFormOptions = () => apiClient.get<FormOption[]>(`${BASE}/forms/options`);
export const fetchForm = (id: string) => apiClient.get<WebForm>(`${BASE}/forms/${id}`);
export const createForm = (body: FormIn) => apiClient.post<WebForm>(`${BASE}/forms`, body);
export const updateForm = (id: string, body: Partial<FormIn>) =>
  apiClient.patch<WebForm>(`${BASE}/forms/${id}`, body);
export const deleteForm = (id: string) => apiClient.delete<void>(`${BASE}/forms/${id}`);
export const bulkDeleteForms = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/forms/bulk-delete`, { ids });
export const exportForm = (id: string) => apiClient.get<FormExport>(`${BASE}/forms/${id}/export`);

// ── Messages (form submissions) ───────────────────────────────────────────────

export interface Answer {
  key: string;
  label: string;
  type: string;
  value: string | boolean | null;
}

export interface SubmissionListItem {
  id: string;
  form: Ref;
  submitter_name: string | null;
  submitter_email: string | null;
  preview: string;
  status: SubmissionStatus;
  spam_reason: string | null;
  created_at: string;
}

export interface Submission extends SubmissionListItem {
  answers: Answer[];
  notes: string | null;
  page_path: string | null;
  handled_by: Ref | null;
  updated_at: string;
}

/** `box`: empty = the inbox (not spam, not archived); `spam`, `archived`, `all`. */
export const listSubmissions = (
  params: ListParams & { form_id?: string; status?: SubmissionStatus; box?: string },
) => apiClient.get<Page<SubmissionListItem>>(`${BASE}/submissions${qs(params)}`);
/** Opening a new message marks it read for someone who may update. */
export const fetchSubmission = (id: string) => apiClient.get<Submission>(`${BASE}/submissions/${id}`);
export const updateSubmission = (id: string, body: { status?: SubmissionStatus; notes?: string | null }) =>
  apiClient.patch<Submission>(`${BASE}/submissions/${id}`, body);
export const deleteSubmission = (id: string) => apiClient.delete<void>(`${BASE}/submissions/${id}`);
export const bulkStatusSubmissions = (ids: string[], status: SubmissionStatus) =>
  apiClient.post<{ updated: number }>(`${BASE}/submissions/bulk-status`, { ids, status });
export const bulkDeleteSubmissions = (ids: string[]) =>
  apiClient.post<BulkDeleteResult>(`${BASE}/submissions/bulk-delete`, { ids });

// ── What the public site is drawn from (also the editor's preview) ────────────

export interface PublicNavItem {
  label: string;
  href: string;
  open_in_new_tab: boolean;
  children: PublicNavItem[];
}

export interface PublicSite {
  name: string;
  tagline: string | null;
  primary_host: string | null;
  theme: Theme;
  on_primary: string;
  on_accent: string;
  logo: MediaFile | null;
  logo_url: string | null;
  favicon_url: string | null;
  contact: Contact;
  social: Partial<Record<SocialNetwork, string>>;
  footer_text: string | null;
  seo_title: string | null;
  seo_description: string | null;
  share_image_url: string | null;
  verification_tag: string | null;
  announcement_text: string | null;
  announcement_link: string | null;
  maintenance: boolean;
  maintenance_message: string | null;
  header_nav: PublicNavItem[];
  footer_nav: PublicNavItem[];
  has_news: boolean;
  has_events: boolean;
  time_zone: string;
  turnstile_site_key: string | null;
}

export interface PublicPostCard {
  title: string;
  path: string;
  kind: PostKind;
  excerpt: string | null;
  is_pinned: boolean;
  published_at: string;
  cover: MediaFile | null;
}

export interface PublicPost extends PublicPostCard {
  body: string;
  seo_description: string | null;
  author: string | null;
}

export interface PublicEventCard {
  title: string;
  path: string;
  is_all_day: boolean;
  start_date: string;
  end_date: string | null;
  start_time: string | null;
  end_time: string | null;
  location: string | null;
  summary: string | null;
  cover: MediaFile | null;
}

export interface PublicEvent extends PublicEventCard {
  description: string;
}

export interface PublicForm {
  id: string;
  fields: FormField[];
  submit_label: string;
  /** Sent back with the answers: proves the form was opened, and when. */
  token: string;
}

export interface PublicPage {
  title: string;
  path: string;
  is_home: boolean;
  content: Record<string, unknown>[];
  media: Record<string, MediaFile>;
  /** Live content the page's blocks ask for, by block id. */
  forms: Record<string, PublicForm>;
  news: Record<string, PublicPostCard[]>;
  events: Record<string, PublicEventCard[]>;
  sources: Record<string, Record<string, unknown>>;
  seo_title: string | null;
  seo_description: string | null;
  share_image_url: string | null;
  no_index: boolean;
  updated_at: string;
}

export interface PublicResolve {
  kind: "page" | "redirect" | "not_found";
  page: PublicPage | null;
  location: string | null;
}

export interface PublicPostPage {
  items: PublicPostCard[];
  total: number;
  page: number;
  pages: number;
}

export interface PublicEventList {
  upcoming: PublicEventCard[];
  past: PublicEventCard[];
}

/** What the editor's preview draws blocks from. Unlike a public page, the
 *  live content is keyed by what it is (form id, source key), not by block. */
export interface PreviewData {
  site: PublicSite;
  news: PublicPostCard[];
  events: PublicEventCard[];
  forms: Record<string, PublicForm>;
  sources: Record<string, Record<string, unknown>>;
}

export interface BlockSourceOption {
  key: string;
  label: string;
  description: string;
}

export const fetchPreview = () => apiClient.get<PreviewData>(`${BASE}/preview`);
export const fetchSources = () => apiClient.get<BlockSourceOption[]>(`${BASE}/sources`);
