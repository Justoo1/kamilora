import { NextRequest, NextResponse } from "next/server";

import { loginPathFor } from "@/lib/login-redirect";

// proxy.ts — Next.js 16 replacement for middleware.ts
// Runs on Node.js runtime (not Edge). Handles: auth checks, API proxying,
// and per-request CSP nonce injection.

const PUBLIC_PATHS = [
  "/login",
  "/sso-callback",
  "/activate",
  "/forgot-password",
  "/reset-password",
  // A room's tablet: no Kamilora login; it is enrolled with a one-time code and
  // its device key reads only that room's tasks (facility room_screens.py).
  "/room-screen",
  // A family accepting a portal invitation: authorised by the emailed token.
  "/portal/welcome",
  // A bill's "Pay online" link (signed token) and the development sandbox's
  // payment page. The trailing slash keeps /payroll out.
  "/pay/",
  // Start your school (Phase 15c): the sign-up form and its emailed code.
  "/start",
];

// Build the Content-Security-Policy for Next.js HTML pages.
// - script-src: nonce + strict-dynamic covers Next.js RSC payload scripts and
//   all lazily-loaded page chunks without needing 'unsafe-inline'.
// - style-src: 'unsafe-inline' is required for JSX style={} props and
//   chart.tsx's dynamic CSS-variable injection via dangerouslySetInnerHTML.
// - connect-src / img-src: include the API origin when it differs from the
//   frontend origin (e.g. http://localhost:8000 in dev vs same-origin in
//   production). Uploaded images and API calls both come from the backend.
// - connect-src also allows blob: — paged.js (lib/pagedjs-print.ts, the SOP
//   document print/PDF flow) fetches its stylesheet from a blob: URL.
// - img-src also allowlists the R2 public bucket origin when configured —
//   company logos/favicons and other uploads resolve to full R2 URLs
//   (https://pub-xxxx.r2.dev/...) once Cloudflare R2 storage is set up,
//   a completely different origin from both the frontend and the API.
// - frame-src allows blob: — an in-page PDF preview (e.g. the Send by Email
//   panel's attached-PDF preview) embeds a blob: URL in an <iframe>; without
//   this it silently falls back to default-src 'self', which blocks it (a
//   top-level `window.open` of the same blob: URL, as the Print button does,
//   is unaffected — frame-src only governs embedding within the page).
// - frame-src and form-action also allow the live editor's origin when one
//   is set up (COLLABORA_URL, read when the server runs like R2_PUBLIC_URL,
//   so it needs no rebuild): Synapse shows Word and Excel attachments in its
//   frame and hands it the file's pass with a form post. Behind nginx the
//   editor is on the site's own address (/editor/), which 'self' covers.
// What a page of a website may frame: the two video sites a video block can
// name, OpenStreetMap for a map block, and Cloudflare's visitor check on
// forms. The app allows the first three too, for the page editor's preview.
const SITE_FRAMES =
  "https://www.youtube-nocookie.com https://player.vimeo.com https://www.openstreetmap.org";
const VISITOR_CHECK = "https://challenges.cloudflare.com";

/**
 * The hostname of a public website this request is for, or null when it is
 * for the app itself.
 *
 * - `APP_HOSTS` (comma-separated hostnames the app answers on) set: every
 *   other hostname is a website. Needed for a school's own domain.
 * - else `SITE_BASE_DOMAIN` set: hostnames under it are websites.
 * - else, in development only: `<anything>.localhost`.
 *
 * So a deployment that sets nothing never turns the app into a website.
 */
function siteHostOf(request: NextRequest): string | null {
  // The Host header only: nginx passes the visitor's own, and a forwarded-host
  // header is something a visitor could write themselves.
  const raw = (request.headers.get("host") ?? "").trim().toLowerCase();
  const host = raw.replace(/:\d+$/, "").replace(/\.$/, "");
  if (!host || !/^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$/.test(host)) return null;

  const appHosts = (process.env.APP_HOSTS ?? "")
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter(Boolean);
  if (appHosts.length > 0) return appHosts.includes(host) ? null : host;

  const base = (process.env.SITE_BASE_DOMAIN ?? "").trim().toLowerCase();
  if (base) return host.endsWith(`.${base}`) ? host : null;

  if (process.env.NODE_ENV === "development" && host.endsWith(".localhost")) return host;
  return null;
}

function buildSiteCsp(nonce: string, imgOrigins: (string | null)[]): string {
  const isDev = process.env.NODE_ENV === "development";
  const scriptSrc = isDev
    ? `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'unsafe-eval' 'sha256-c5Gm1Iytmxlbm7sLzBSUu/dpFv9EWweQTfDc8mG3PME='`
    : `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'sha256-c5Gm1Iytmxlbm7sLzBSUu/dpFv9EWweQTfDc8mG3PME=' 'sha256-osMMQj3FsFuFoINhDY6u/ERO7gP52tI8DTruJmDXHD8='`;
  const img = ["img-src 'self' data:", ...imgOrigins.filter(Boolean)].join(" ");
  return [
    "default-src 'self'",
    scriptSrc,
    "style-src 'self' 'unsafe-inline'",
    img,
    "font-src 'self' data:",
    `frame-src ${SITE_FRAMES} ${VISITOR_CHECK}`,
    `connect-src 'self' ${VISITOR_CHECK}`,
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
  ].join("; ");
}

/** A request on a website's hostname: its pages are drawn from
 *  `/site/<host>/…`, and only the public parts of the API answer. */
function siteResponse(request: NextRequest, host: string): NextResponse {
  const { pathname, search } = request.nextUrl;
  const backendUrl = process.env.BACKEND_URL ?? "http://backend:8000";

  if (pathname.startsWith("/api/")) {
    const open =
      pathname.startsWith("/api/website/public/") ||
      pathname.startsWith("/api/admissions/public/") ||
      pathname.startsWith("/api/uploads/");
    if (!open) return new NextResponse("Not found", { status: 404 });
    // The backend has no /api prefix (nginx strips it in production too).
    const url = new URL(pathname.slice(4), backendUrl);
    url.search = search;
    const headers = new Headers(request.headers);
    headers.set("x-site-host", host);
    return NextResponse.rewrite(url, { request: { headers } });
  }
  if (pathname.startsWith("/_next/")) return NextResponse.next();

  let r2Origin: string | null = null;
  try {
    if (process.env.R2_PUBLIC_URL) r2Origin = new URL(process.env.R2_PUBLIC_URL).origin;
  } catch { /* malformed URL — skip */ }

  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const csp = buildSiteCsp(nonce, [r2Origin]);
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", csp);
  // Tells the root layout to leave out the app's own providers, and the
  // site's pages which hostname and port they are being read on.
  headers.set("x-site-host", host);
  headers.set("x-site-port", request.nextUrl.port ?? "");

  const url = request.nextUrl.clone();
  url.pathname = `/site/${host}${pathname === "/" ? "" : pathname}`;
  const response = NextResponse.rewrite(url, { request: { headers } });
  response.headers.set("Content-Security-Policy", csp);
  response.headers.set("X-Content-Type-Options", "nosniff");
  response.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  return response;
}

function buildCsp(
  nonce: string,
  extraApiOrigin: string | null,
  r2Origin: string | null,
  editorOrigin: string | null,
  visitorCheck = false,
): string {
  const isDev = process.env.NODE_ENV === "development";

  // Cloudflare's visitor check, only on the app's one form strangers fill in.
  const check = visitorCheck ? ` ${VISITOR_CHECK}` : "";
  const connectSrc = extraApiOrigin
    ? `connect-src 'self' blob: ${extraApiOrigin}${check}`
    : `connect-src 'self' blob:${check}`;
  const imgSrcExtras = [extraApiOrigin, r2Origin].filter(Boolean).join(" ");
  const imgSrc = imgSrcExtras
    ? `img-src 'self' data: blob: ${imgSrcExtras}`
    : `img-src 'self' data: blob:`;

  // React (dev) and Turbopack both require eval() for call-stack reconstruction
  // and HMR. Never allow it in production.
  //
  // Two static hashes are allowlisted alongside the per-request nonce:
  //   sha256-c5Gm1I...  — dev-only Turbopack bootstrap script (fixed content in dev)
  //   sha256-osMMQj3... — a production runtime bootstrap script Next.js's
  //     standalone output emits inline with fixed content on every page. It's
  //     NOT the RSC/hydration payload (that genuinely varies per request and
  //     is what the request-header nonce propagation above actually covers) —
  //     this is a separate, constant script, confirmed by its hash being
  //     identical across every page and every session. A static hash is the
  //     correct, intended way to allowlist exactly this kind of fixed content.
  const scriptSrc = isDev
    ? `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'unsafe-eval' 'sha256-c5Gm1Iytmxlbm7sLzBSUu/dpFv9EWweQTfDc8mG3PME='`
    : `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' 'sha256-c5Gm1Iytmxlbm7sLzBSUu/dpFv9EWweQTfDc8mG3PME=' 'sha256-osMMQj3FsFuFoINhDY6u/ERO7gP52tI8DTruJmDXHD8='`;

  return [
    "default-src 'self'",
    scriptSrc,
    "style-src 'self' 'unsafe-inline'",
    imgSrc,
    "font-src 'self' data:",
    editorOrigin
      ? `frame-src 'self' blob: ${SITE_FRAMES} ${editorOrigin}${check}`
      : `frame-src 'self' blob: ${SITE_FRAMES}${check}`,
    connectSrc,
    // The service worker (public/sw.js) and the app manifest. Without
    // worker-src the worker falls back to script-src, where 'strict-dynamic'
    // ignores 'self' and blocks it.
    "worker-src 'self'",
    "manifest-src 'self'",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    editorOrigin
      ? `form-action 'self' https://export.dhtmlx.com ${editorOrigin}`
      : "form-action 'self' https://export.dhtmlx.com",
  ].join("; ");
}

export default function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // ── Public websites: a hostname that is not the app's own ─────────────────
  const siteHost = siteHostOf(request);
  if (siteHost) return siteResponse(request, siteHost);
  // On the app's own hostname these three are matched only so a website can
  // have them; here they go on as they always did.
  if (pathname === "/sitemap.xml" || pathname === "/robots.txt" || pathname.startsWith("/api/uploads/")) {
    return NextResponse.next();
  }
  // Where websites are drawn from is not an address of the app.
  if (pathname === "/site" || pathname.startsWith("/site/")) {
    return new NextResponse("Not found", { status: 404 });
  }

  // ── API proxy: forward /api/* to FastAPI backend ──────────────────────────
  // The backend sets its own CSP on these responses; don't override it.
  if (pathname.startsWith("/api/")) {
    const backendUrl = process.env.BACKEND_URL ?? "http://backend:8000";
    const url = new URL(pathname, backendUrl);
    url.search = request.nextUrl.search;

    return NextResponse.rewrite(url, {
      request: { headers: request.headers },
    });
  }

  // ── Auth guard: protect all non-public routes ─────────────────────────────
  // kamilora_session is a non-sensitive presence cookie set by AuthProvider on login.
  // It contains no secret value — it's a flag so the proxy can redirect
  // unauthenticated users server-side without reading the JWT from localStorage.
  const isPublic = PUBLIC_PATHS.some((p) => pathname.startsWith(p));
  if (!isPublic) {
    const session = request.cookies.get("kamilora_session");
    if (!session) {
      // Remember the page so signing in continues there. `_rsc` is Next's
      // client-navigation marker, not part of the page's own URL.
      const params = new URLSearchParams(request.nextUrl.search);
      params.delete("_rsc");
      const query = params.toString();
      const target = loginPathFor(pathname + (query ? `?${query}` : ""));
      return NextResponse.redirect(new URL(target, request.url));
    }
  }

  // ── CSP nonce: generate per-request nonce for Next.js HTML pages ──────────
  // The nonce is forwarded on the request as x-nonce so Next.js server-side
  // rendering automatically adds it to all inline <script> tags it generates
  // (RSC payload, hydration scripts, etc.).  The same nonce is echoed in the
  // Content-Security-Policy response header so the browser can verify them.
  // Derive the API origin so connect-src covers direct backend calls.
  // In development NEXT_PUBLIC_API_URL is typically http://localhost:8000
  // (different port = different origin). In production it's same-origin via nginx.
  let extraApiOrigin: string | null = null;
  try {
    const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    const apiOrigin = new URL(apiUrl).origin;
    if (apiOrigin !== new URL(request.url).origin) {
      extraApiOrigin = apiOrigin;
    }
  } catch { /* malformed URL — skip */ }

  let r2Origin: string | null = null;
  try {
    if (process.env.R2_PUBLIC_URL) {
      r2Origin = new URL(process.env.R2_PUBLIC_URL).origin;
    }
  } catch { /* malformed URL — skip */ }

  let editorOrigin: string | null = null;
  try {
    if (process.env.COLLABORA_URL) {
      const origin = new URL(process.env.COLLABORA_URL).origin;
      if (origin !== new URL(request.url).origin) editorOrigin = origin;
    }
  } catch { /* malformed URL — skip */ }

  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const csp = buildCsp(nonce, extraApiOrigin, r2Origin, editorOrigin, pathname === "/start");

  // Next.js's own nonce-injection for framework-generated inline scripts (RSC
  // payload, hydration scripts) works by reading Content-Security-Policy off
  // the REQUEST headers, not the response — the response header alone (which
  // is all the browser actually needs to enforce the policy) doesn't reach
  // Next's renderer. Without this, every Next-injected inline script ships
  // with no nonce and gets blocked, since each RSC payload's content — and
  // thus its hash — differs per request/page, so no static hash can cover it.
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);
  // Only the website branch above may say a page is a website's.
  requestHeaders.delete("x-site-host");
  requestHeaders.delete("x-site-port");

  const response = NextResponse.next({
    request: { headers: requestHeaders },
  });
  response.headers.set("Content-Security-Policy", csp);

  return response;
}

export const config = {
  // Match all routes except Next.js internals and static assets
  // …plus three addresses with a dot in them that a public website needs:
  // its sitemap, its robots file and its stored pictures and documents.
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|.*\\..*).*)",
    "/sitemap.xml",
    "/robots.txt",
    "/api/uploads/:path*",
  ],
};
