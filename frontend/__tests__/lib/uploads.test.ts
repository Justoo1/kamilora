/**
 * Resolving a stored file reference to something an `<img>` can load.
 *
 * `core.storage` answers in one of two shapes. With Cloudflare R2 configured it
 * returns an absolute `https://…` URL; without it — every dev machine, and any
 * deployment that has not set the R2 credentials — it returns a path relative
 * to the API, `/uploads/products/<company>/<uuid>.png`.
 *
 * Dropped straight into `src`, that relative path resolves against the page's
 * own origin, so the frontend asks itself for `/uploads/…` and renders its 404
 * as a broken image. Verified against the running stack: the API answers that
 * exact path with `200 image/png` while the frontend answers `404`.
 */

import { resolveUploadUrl } from "@/lib/uploads";
import { API_BASE } from "@/lib/api-client";

it("points a stored path at the API, not at whoever is rendering it", () => {
  const stored = "/uploads/products/c0/de.png";

  /* The whole bug in one line: without the prefix the browser asks the
     frontend for a file only the API has. */
  expect(resolveUploadUrl(stored)).toBe(`${API_BASE}${stored}`);
});

it("leaves an absolute URL alone", () => {
  /* What R2 returns. Prefixing it would produce
     "http://localhost:8000https://cdn…" and break the case that worked. */
  const r2 = "https://cdn.example.com/products/c0/de.png";

  expect(resolveUploadUrl(r2)).toBe(r2);
});

it("leaves inline bytes alone", () => {
  /* Initials-fallback avatars are built as data URIs, and a blob: URL is what
     a just-picked file previews as before it has been uploaded at all. */
  const data = "data:image/svg+xml;utf8,<svg/>";
  const blob = "blob:http://localhost:3000/9f2c";

  expect(resolveUploadUrl(data)).toBe(data);
  expect(resolveUploadUrl(blob)).toBe(blob);
});

it("answers null for nothing at all, so callers can fall back", () => {
  /* Not an empty string: `<img src="">` re-requests the current page in some
     browsers. Callers decide what "no image" looks like. */
  expect(resolveUploadUrl(null)).toBeNull();
  expect(resolveUploadUrl(undefined)).toBeNull();
  expect(resolveUploadUrl("")).toBeNull();
  expect(resolveUploadUrl("   ")).toBeNull();
});

it("does not double the separator on a path missing its slash", () => {
  expect(resolveUploadUrl("uploads/x.png")).toBe(`${API_BASE}/uploads/x.png`);
  expect(resolveUploadUrl("/uploads/x.png")).toBe(`${API_BASE}/uploads/x.png`);
});
