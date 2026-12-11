import DOMPurify from "dompurify";

/**
 * Allow-list for sanitizing stored rich-text HTML before it is rendered.
 * Matches what {@link RichTextEditor} (TipTap StarterKit + tables) can produce.
 */
const SANITIZE_CONFIG = {
  ALLOWED_TAGS: [
    "p", "br", "strong", "b", "em", "i", "u", "s", "code", "pre",
    "h1", "h2", "h3", "ul", "ol", "li", "blockquote", "a",
    "table", "thead", "tbody", "tr", "th", "td",
  ],
  ALLOWED_ATTR: ["href", "target", "rel", "colspan", "rowspan", "colwidth"],
  ALLOW_DATA_ATTR: false,
};

/**
 * Sanitize stored HTML for safe rendering. DOMPurify needs a real DOM, so
 * this is a deliberate no-op (empty string) during SSR rather than a crash —
 * callers that render unconditionally (not gated behind a client-only
 * interaction) don't each need to remember their own mount guard; the ones
 * that already do (e.g. `RichTextView.tsx`'s `isClient` check) just never
 * hit this branch. The brief "empty until client hydration fills it in" gap
 * this trades for is a non-issue for every current caller (either hidden
 * print targets or already memoized behind their own client check).
 */
export function sanitizeRichText(html: string): string {
  if (!html) return "";
  if (typeof window === "undefined") return "";
  return DOMPurify.sanitize(html, SANITIZE_CONFIG);
}

/**
 * Allow-list for the backend-generated version-diff markup (`DiffView.tsx`)
 * — a structural wrapper (div/span carrying `sop-diff-*` classes, see
 * `DIFF_VIEW_CLASSES`) built around the *already* TipTap-schema-constrained
 * text it's diffing. Needs `div`/`span` + the `class` attribute (a class
 * name is not itself an injection vector — only `style`/`on*`/a
 * `javascript:` URL are) that {@link sanitizeRichText}'s narrower config
 * deliberately excludes, so it gets its own config rather than widening the
 * editor's own allow-list.
 */
const SANITIZE_DIFF_CONFIG = {
  ALLOWED_TAGS: [...SANITIZE_CONFIG.ALLOWED_TAGS, "div", "span"],
  ALLOWED_ATTR: [...SANITIZE_CONFIG.ALLOWED_ATTR, "class"],
  ALLOW_DATA_ATTR: false,
};

/** Sanitize backend-generated diff HTML — see {@link SANITIZE_DIFF_CONFIG}.
 *  Same SSR no-op as {@link sanitizeRichText} — see its comment for why. */
export function sanitizeDiffHtml(html: string): string {
  if (!html) return "";
  if (typeof window === "undefined") return "";
  return DOMPurify.sanitize(html, SANITIZE_DIFF_CONFIG);
}

/**
 * Strip tags/entities and collapse whitespace — SSR-safe (no DOM).
 * Used for table-cell previews and list views.
 */
export function richTextToPlain(html: string | null | undefined): string {
  if (!html) return "";
  return html
    .replace(/<\/(p|div|li|tr|h[1-3]|blockquote)>/gi, " ")
    .replace(/<br\s*\/?>/gi, " ")
    .replace(/<[^>]*>/g, "")
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * True when the HTML has no visible content (e.g. an empty TipTap doc like
 * `<p></p>`). SSR-safe — used for form validation.
 */
export function isRichTextEmpty(html: string | null | undefined): boolean {
  if (!html) return true;
  if (/<(img|table|hr)\b/i.test(html)) return false;
  return richTextToPlain(html).length === 0;
}

/**
 * A field that used to be plain text (and imports, which still are) shown in
 * {@link RichTextEditor}: one paragraph per line, so its line breaks survive.
 * It becomes HTML the next time someone saves it. Text that already holds
 * HTML tags passes through unchanged.
 */
export function plainTextToRichText(text: string | null | undefined): string {
  if (!text) return "";
  if (/<\/?[a-z][^>]*>/i.test(text)) return text;
  const escape = (s: string) =>
    s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return text
    .split(/\r?\n/)
    .map((line) => `<p>${escape(line)}</p>`)
    .join("");
}
