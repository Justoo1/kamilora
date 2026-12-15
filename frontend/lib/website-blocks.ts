/**
 * The blocks a website page is made of. Mirrors
 * `backend/app/api/v1/website/blocks.py`: a block added there needs its type,
 * label and starting values here, its component in
 * `components/website/blocks/` and its form in `components/website/editor/`.
 *
 * No browser or app imports: the public site renders these on the server.
 */

// ── Shared shapes ─────────────────────────────────────────────────────────────

export interface MediaFile {
  id: string;
  kind: "image" | "document";
  url: string;
  /** Width in pixels → address of that smaller copy (images). */
  sizes: Record<string, string>;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  alt_text: string | null;
}

export interface BlockLink {
  label: string;
  href: string;
}

export type SectionBackground = "none" | "tint" | "brand" | "dark" | "image";

export interface BlockSection {
  background: SectionBackground;
  background_media_id: string | null;
  width: "narrow" | "normal" | "wide";
  spacing: "small" | "normal" | "large";
  hidden: boolean;
  anchor: string | null;
}

export const DEFAULT_SECTION: BlockSection = {
  background: "none",
  background_media_id: null,
  width: "normal",
  spacing: "normal",
  hidden: false,
  anchor: null,
};

interface Base {
  id: string;
  section: BlockSection;
}

// ── The blocks ────────────────────────────────────────────────────────────────

export interface HeroBlock extends Base {
  type: "hero";
  eyebrow: string | null;
  heading: string;
  text: string | null;
  media_id: string | null;
  layout: "centre" | "left" | "split";
  primary: BlockLink | null;
  secondary: BlockLink | null;
}

export interface RichTextBlock extends Base {
  type: "rich_text";
  html: string;
}

export interface ImageBlock extends Base {
  type: "image";
  media_id: string | null;
  caption: string | null;
  href: string | null;
  size: "medium" | "large" | "full";
}

export interface ImageTextBlock extends Base {
  type: "image_text";
  media_id: string | null;
  image_side: "left" | "right";
  heading: string | null;
  html: string;
  button: BlockLink | null;
}

export interface GalleryItem {
  media_id: string;
  caption: string | null;
}

export interface GalleryBlock extends Base {
  type: "gallery";
  heading: string | null;
  columns: number;
  items: GalleryItem[];
}

export interface FactItem {
  value: string;
  label: string;
}

export interface FactsBlock extends Base {
  type: "facts";
  heading: string | null;
  items: FactItem[];
}

export interface CardItem {
  title: string;
  text: string | null;
  media_id: string | null;
  href: string | null;
}

export interface CardsBlock extends Base {
  type: "cards";
  heading: string | null;
  text: string | null;
  columns: number;
  items: CardItem[];
}

export interface StaffItem {
  name: string;
  role: string | null;
  bio: string | null;
  media_id: string | null;
}

export interface StaffBlock extends Base {
  type: "staff";
  heading: string | null;
  text: string | null;
  items: StaffItem[];
}

export interface TestimonialItem {
  quote: string;
  name: string;
  role: string | null;
  media_id: string | null;
}

export interface TestimonialsBlock extends Base {
  type: "testimonials";
  heading: string | null;
  items: TestimonialItem[];
}

export interface FaqItem {
  question: string;
  answer_html: string;
}

export interface FaqBlock extends Base {
  type: "faq";
  heading: string | null;
  items: FaqItem[];
}

export interface CtaBlock extends Base {
  type: "cta";
  heading: string;
  text: string | null;
  primary: BlockLink | null;
  secondary: BlockLink | null;
}

export interface ContactBlock extends Base {
  type: "contact";
  heading: string | null;
  text: string | null;
  show_address: boolean;
  show_phone: boolean;
  show_email: boolean;
  show_hours: boolean;
  show_social: boolean;
}

export interface MapBlock extends Base {
  type: "map";
  heading: string | null;
  label: string | null;
  latitude: number;
  longitude: number;
  zoom: number;
}

export interface VideoBlock extends Base {
  type: "video";
  heading: string | null;
  url: string;
  /** Worked out by the server from `url` on save. */
  provider: "youtube" | "vimeo" | null;
  video_id: string | null;
  caption: string | null;
}

export interface DownloadItem {
  media_id: string;
  title: string;
  text: string | null;
}

export interface DownloadsBlock extends Base {
  type: "downloads";
  heading: string | null;
  text: string | null;
  items: DownloadItem[];
}

export interface FormBlock extends Base {
  type: "form";
  heading: string | null;
  text: string | null;
  form_id: string | null;
}

export interface NewsBlock extends Base {
  type: "news";
  heading: string | null;
  kind: "all" | "news" | "announcement";
  count: number;
  show_all_link: boolean;
}

export interface EventsBlock extends Base {
  type: "events";
  heading: string | null;
  count: number;
  show_all_link: boolean;
}

export interface SourceBlock extends Base {
  type: "source";
  source: string;
  heading: string | null;
  text: string | null;
}

export interface SpacerBlock extends Base {
  type: "spacer";
  size: "small" | "medium" | "large";
  line: boolean;
}

export type Block =
  | HeroBlock
  | RichTextBlock
  | ImageBlock
  | ImageTextBlock
  | GalleryBlock
  | FactsBlock
  | CardsBlock
  | StaffBlock
  | TestimonialsBlock
  | FaqBlock
  | CtaBlock
  | ContactBlock
  | MapBlock
  | VideoBlock
  | DownloadsBlock
  | FormBlock
  | NewsBlock
  | EventsBlock
  | SourceBlock
  | SpacerBlock;

export type BlockType = Block["type"];

/** In the order the "Add a block" menu offers them. */
export const BLOCK_TYPES: BlockType[] = [
  "hero", "rich_text", "image", "image_text", "gallery", "facts", "cards",
  "staff", "testimonials", "faq", "cta", "contact", "map", "video",
  "downloads", "form", "news", "events", "source", "spacer",
]; // prettier-ignore

/** What each block is called (the same words the audit trail uses). */
export const BLOCK_LABELS: Record<BlockType, string> = {
  hero: "Hero",
  rich_text: "Text",
  image: "Image",
  image_text: "Image and text",
  gallery: "Gallery",
  facts: "Facts",
  cards: "Cards",
  staff: "Staff",
  testimonials: "Testimonials",
  faq: "Questions and answers",
  cta: "Call to action",
  contact: "Contact details",
  map: "Map",
  video: "Video",
  downloads: "Downloads",
  form: "Form",
  news: "Latest news",
  events: "Upcoming events",
  source: "Live content",
  spacer: "Spacer",
};

export const BLOCK_HINTS: Record<BlockType, string> = {
  hero: "A large heading with a picture and up to two buttons.",
  rich_text: "Paragraphs, headings, lists, links and tables.",
  image: "One picture with an optional caption.",
  image_text: "A picture beside some text.",
  gallery: "A grid of photographs.",
  facts: "A few numbers that say a lot.",
  cards: "Highlights side by side, each with a title and text.",
  staff: "People with their photos and roles.",
  testimonials: "What others say about you.",
  faq: "Questions that open to show their answers.",
  cta: "One message and a button.",
  contact: "Your address, phone, email and hours from Settings.",
  map: "A map centred on a place.",
  video: "A YouTube or Vimeo film.",
  downloads: "Documents visitors can download.",
  form: "One of your forms.",
  news: "Your most recent posts.",
  events: "The events coming up next.",
  source: "Content another app keeps up to date.",
  spacer: "Extra room, with or without a line.",
};

/** Limits, for `maxLength`/`max` on the editor's inputs (CB-07, CB-10). */
export const BLOCK_LIMITS = {
  blocks: 100,
  heading: 160,
  text: 600,
  eyebrow: 80,
  linkLabel: 60,
  href: 500,
  caption: 300,
  galleryCaption: 200,
  galleryItems: 60,
  factValue: 20,
  factLabel: 80,
  factItems: 8,
  cardTitle: 100,
  cardText: 400,
  cardItems: 12,
  personName: 120,
  bio: 600,
  staffItems: 60,
  quote: 600,
  testimonialItems: 20,
  question: 300,
  faqItems: 40,
  mapLabel: 200,
  downloadTitle: 150,
  downloadText: 300,
  downloadItems: 30,
  anchor: 60,
} as const;

// ── Making and checking blocks ────────────────────────────────────────────────

/** A new block id: unique within the page, letters and digits only. */
export function newBlockId(): string {
  const bytes = new Uint8Array(8);
  globalThis.crypto.getRandomValues(bytes);
  return "b" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** A new block of a kind, with the values the server would default to. */
export function newBlock(type: BlockType): Block {
  const base = { id: newBlockId(), section: { ...DEFAULT_SECTION } };
  switch (type) {
    case "hero":
      return { ...base, type, eyebrow: null, heading: "A heading for this page", text: null, media_id: null, layout: "centre", primary: null, secondary: null };
    case "rich_text":
      return { ...base, type, html: "" };
    case "image":
      return { ...base, type, media_id: null, caption: null, href: null, size: "large" };
    case "image_text":
      return { ...base, type, media_id: null, image_side: "left", heading: null, html: "", button: null };
    case "gallery":
      return { ...base, type, heading: null, columns: 3, items: [] };
    case "facts":
      return { ...base, type, heading: null, items: [] };
    case "cards":
      return { ...base, type, heading: null, text: null, columns: 3, items: [] };
    case "staff":
      return { ...base, type, heading: null, text: null, items: [] };
    case "testimonials":
      return { ...base, type, heading: null, items: [] };
    case "faq":
      return { ...base, type, heading: null, items: [] };
    case "cta":
      return { ...base, type, heading: "Ready to take the next step?", text: null, primary: null, secondary: null };
    case "contact":
      return { ...base, type, heading: "Contact us", text: null, show_address: true, show_phone: true, show_email: true, show_hours: true, show_social: false };
    case "map":
      return { ...base, type, heading: null, label: null, latitude: 5.6037, longitude: -0.187, zoom: 15 };
    case "video":
      return { ...base, type, heading: null, url: "", provider: null, video_id: null, caption: null };
    case "downloads":
      return { ...base, type, heading: null, text: null, items: [] };
    case "form":
      return { ...base, type, heading: null, text: null, form_id: null };
    case "news":
      return { ...base, type, heading: "Latest news", kind: "all", count: 3, show_all_link: true };
    case "events":
      return { ...base, type, heading: "Upcoming events", count: 4, show_all_link: true };
    case "source":
      return { ...base, type, source: "", heading: null, text: null };
    case "spacer":
      return { ...base, type, size: "medium", line: false };
  }
}

/** A copy of a block with its own id (Duplicate in the editor). */
export function duplicateBlock(block: Block): Block {
  return { ...structuredClone(block), id: newBlockId() };
}

/** Stored content as blocks, each with a whole `section` (older rows and
 *  starter pages may leave defaults out). */
export function asBlocks(content: unknown): Block[] {
  if (!Array.isArray(content)) return [];
  return content
    .filter((b): b is Record<string, unknown> => Boolean(b) && typeof b === "object" && "type" in b)
    .map((b) => ({ ...b, section: { ...DEFAULT_SECTION, ...((b.section as object) ?? {}) } }) as unknown as Block);
}

const HREF = /^(\/(?!\/)|#|https?:\/\/|mailto:|tel:)/i;

/** The same rule as the server's `check_href`; null when fine. */
export function hrefProblem(value: string | null | undefined, label = "Link"): string | null {
  const v = (value ?? "").trim();
  if (!v) return null;
  if (/\s/.test(v) || !HREF.test(v)) {
    return `${label} must start with /, #, http://, https://, mailto: or tel:.`;
  }
  return null;
}

/** Whether a link leaves the site (opens with rel="noopener"). */
export function isExternalHref(href: string): boolean {
  return /^https?:\/\//i.test(href);
}

/** The line that names a block in the editor's list: its heading, or what it holds. */
export function blockSummary(block: Block): string {
  const plain = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  switch (block.type) {
    case "rich_text":
      return plain(block.html).slice(0, 80);
    case "image":
      return block.caption ?? "";
    case "image_text":
      return block.heading ?? plain(block.html).slice(0, 80);
    case "video":
      return block.heading ?? block.url;
    case "spacer":
      return block.line ? "With a line" : "";
    case "source":
      return block.heading ?? block.source;
    default:
      return ("heading" in block ? block.heading : null) ?? "";
  }
}

/** Every media id a list of blocks points at (keys `media_id`, `*_media_id`). */
export function mediaIdsIn(value: unknown, found = new Set<string>(), key?: string): Set<string> {
  if (Array.isArray(value)) {
    for (const item of value) mediaIdsIn(item, found, key);
  } else if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) mediaIdsIn(v, found, k);
  } else if (typeof value === "string" && key && (key === "media_id" || key.endsWith("_media_id"))) {
    found.add(value);
  }
  return found;
}

// ── Files ─────────────────────────────────────────────────────────────────────

/**
 * A stored file's address for the browser. Local storage answers a path
 * relative to the API ("/uploads/…"); `base` is where the API is from the
 * page being drawn ("/api" on a public site, the API's origin in the app).
 */
export function mediaUrl(url: string | null | undefined, base: string): string | null {
  const value = url?.trim();
  if (!value) return null;
  if (/^(https?:|data:|blob:)/i.test(value)) return value;
  return `${base.replace(/\/$/, "")}${value.startsWith("/") ? "" : "/"}${value}`;
}

/** `srcset` of an image's smaller copies plus the original. */
export function mediaSrcSet(file: MediaFile, base: string): string | undefined {
  const entries = Object.entries(file.sizes ?? {})
    .map(([width, url]) => [Number(width), mediaUrl(url, base)] as const)
    .filter(([width, url]) => Number.isFinite(width) && url)
    .sort((a, b) => a[0] - b[0]);
  if (entries.length === 0) return undefined;
  const parts = entries.map(([width, url]) => `${url} ${width}w`);
  const full = mediaUrl(file.url, base);
  if (full && file.width && file.width > entries[entries.length - 1][0]) {
    parts.push(`${full} ${file.width}w`);
  }
  return parts.join(", ");
}

/** "1.2 MB", for the downloads block and the media library. */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// ── Video and map frames ──────────────────────────────────────────────────────

/** The only two addresses a video block can frame. */
export function videoEmbedUrl(block: Pick<VideoBlock, "provider" | "video_id">): string | null {
  if (!block.video_id || !/^[A-Za-z0-9_-]{6,20}$/.test(block.video_id)) return null;
  if (block.provider === "youtube") return `https://www.youtube-nocookie.com/embed/${block.video_id}`;
  if (block.provider === "vimeo") return `https://player.vimeo.com/video/${block.video_id}`;
  return null;
}

/** The same reading of a video address as the server's `parse_video_url`,
 *  so the editor can say at once that a link won't work. */
export function parseVideoUrl(raw: string): { provider: "youtube" | "vimeo"; video_id: string } | null {
  let url: URL;
  try {
    url = new URL(raw.trim());
  } catch {
    return null;
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return null;
  const host = url.hostname.toLowerCase().replace(/^(www\.|m\.)/, "");
  const parts = url.pathname.split("/").filter(Boolean);
  let provider: "youtube" | "vimeo" | null = null;
  let id: string | null = null;
  if (host === "youtu.be" && parts.length) {
    provider = "youtube";
    id = parts[0];
  } else if (host === "youtube.com" || host === "youtube-nocookie.com") {
    provider = "youtube";
    if (parts[0] === "watch") id = url.searchParams.get("v");
    else if (parts.length >= 2 && ["embed", "shorts", "live"].includes(parts[0])) id = parts[1];
  } else if (host === "vimeo.com" || host === "player.vimeo.com") {
    provider = "vimeo";
    id = parts.find((p) => /^\d+$/.test(p)) ?? null;
  }
  if (!provider || !id || !/^[A-Za-z0-9_-]{6,20}$/.test(id)) return null;
  return { provider, video_id: id };
}

/** An OpenStreetMap frame around a point: the box gets smaller as zoom grows. */
export function mapEmbedUrl(latitude: number, longitude: number, zoom: number): string {
  const span = 360 / 2 ** zoom;
  const clampLat = (v: number) => Math.max(-90, Math.min(90, v));
  const clampLon = (v: number) => Math.max(-180, Math.min(180, v));
  const box = [
    clampLon(longitude - span),
    clampLat(latitude - span / 2),
    clampLon(longitude + span),
    clampLat(latitude + span / 2),
  ]
    .map((v) => v.toFixed(5))
    .join(",");
  return `https://www.openstreetmap.org/export/embed.html?bbox=${encodeURIComponent(box)}&layer=mapnik&marker=${latitude.toFixed(5)},${longitude.toFixed(5)}`;
}

export function mapLinkUrl(latitude: number, longitude: number, zoom: number): string {
  return `https://www.openstreetmap.org/?mlat=${latitude.toFixed(5)}&mlon=${longitude.toFixed(5)}#map=${zoom}/${latitude.toFixed(5)}/${longitude.toFixed(5)}`;
}
