import { API_BASE } from "@/lib/api-client";

/**
 * Turn a stored file reference into something an `<img>` can actually load.
 *
 * The backend stores uploads through `core.storage`, which answers with one of
 * two shapes depending on where the bytes went. With Cloudflare R2 configured
 * it returns an absolute `https://…` URL. Without it — every dev machine, and
 * any deployment that has not set the R2 credentials — it returns a path
 * relative to the API: `/uploads/products/<company>/<uuid>.png`.
 *
 * That relative path is the trap. Dropped straight into `src` the browser
 * resolves it against the page's own origin, so the frontend asks itself for
 * `/uploads/…`, gets its 404 page, and renders a broken image. The bytes were
 * never the problem: the same path answers 200 on the API's origin.
 *
 * Two callers worked out that prefix privately and two never did, which is why
 * product images and every user avatar were broken while the company logo and
 * the org chart were fine. One resolver, so the next caller inherits the fix
 * instead of the bug.
 */
export function resolveUploadUrl(
  raw: string | null | undefined,
): string | null {
  const value = raw?.trim();
  if (!value) return null;

  // Already absolute, or the bytes are carried inline. R2 hands back the
  // first; initials-fallback avatars are built as the second.
  if (/^(https?:|data:|blob:)/i.test(value)) return value;

  // Local storage: relative to the API, not to whoever is rendering it.
  return `${API_BASE}${value.startsWith("/") ? "" : "/"}${value}`;
}
