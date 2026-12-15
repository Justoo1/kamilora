/*
 * The app's service worker: opens the offline pages with no connection.
 *
 * What it keeps (Cache Storage, never anything personal):
 * - the offline pages' HTML and the files they load, cached when a device
 *   downloads for offline use (the page posts "cache-pages");
 * - files under /_next/static/ as they are fetched (they never change once
 *   built, so a cached copy is always right).
 * It never caches the API: registers, scores and School data live only in
 * the device's encrypted store (lib/offline).
 *
 * Pages: network first; with no connection, the cached copy of the same
 * page (any query string), else the offline home, else a plain notice.
 * Registered with ?dev=1 in development, where static files change under
 * the same names: then they are fetched from the network first too.
 */

const PAGES = "kamilora-offline-pages-v1";
const STATIC = "kamilora-offline-static-v1";
const DEV = new URL(self.location.href).searchParams.get("dev") === "1";

self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(
          names
            .filter((n) => n.startsWith("kamilora-offline-") && n !== PAGES && n !== STATIC)
            .map((n) => caches.delete(n)),
        ),
      )
      .then(() => self.clients.claim()),
  );
});

const ASSET = /\/_next\/static\/[^"'\s)\\<>]+/g;

function assetsIn(text) {
  const found = new Set();
  for (const match of text.matchAll(ASSET)) {
    // Flight data escapes slashes and quotes; keep the plain path only.
    found.add(match[0].replace(/\\u002F/g, "/"));
  }
  return [...found];
}

async function cacheAsset(cache, url, seen) {
  if (seen.has(url)) return;
  seen.add(url);
  try {
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) return;
    await cache.put(url, res.clone());
    if (url.endsWith(".css")) {
      // Fonts and images a stylesheet loads.
      for (const inner of assetsIn(await res.text())) await cacheAsset(cache, inner, seen);
    }
  } catch {
    /* Best effort: one missing file shouldn't stop the rest. */
  }
}

async function cachePages(urls) {
  // Start clean: files of an earlier build are no longer referenced.
  await caches.delete(PAGES);
  await caches.delete(STATIC);
  const pages = await caches.open(PAGES);
  const statics = await caches.open(STATIC);
  const seen = new Set();
  for (const url of urls) {
    try {
      const res = await fetch(url, {
        credentials: "same-origin",
        headers: { Accept: "text/html" },
      });
      // A redirect (to sign-in) or an error is not a page to keep.
      if (!res.ok || res.redirected) continue;
      const type = res.headers.get("content-type") || "";
      if (!type.includes("text/html")) continue;
      await pages.put(url, res.clone());
      for (const asset of assetsIn(await res.text())) await cacheAsset(statics, asset, seen);
    } catch {
      /* Offline already, or the page failed: try the next one. */
    }
  }
  for (const extra of ["/app.webmanifest", "/icons/icon-192.png", "/icons/icon-512.png", "/favicon.ico"]) {
    await cacheAsset(statics, extra, seen);
  }
}

self.addEventListener("message", (event) => {
  const data = event.data || {};
  if (data.type === "cache-pages" && Array.isArray(data.urls)) {
    event.waitUntil(cachePages(data.urls.filter((u) => typeof u === "string" && u.startsWith("/"))));
  }
});

const FALLBACK_HTML =
  '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">' +
  "<title>No connection</title>" +
  '<body style="font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem">' +
  "<h1 style=\"font-size:1.1rem\">No connection</h1>" +
  "<p>This page isn't kept on this device. Connect and try again, or set this device up " +
  "for offline use from the Offline page while you're connected.</p></body>";

async function navigate(request) {
  try {
    return await fetch(request);
  } catch {
    const url = new URL(request.url);
    const cache = await caches.open(PAGES);
    const same = await cache.match(url.pathname, { ignoreSearch: true });
    if (same) return same;
    const home = await cache.match("/offline");
    if (home) return home;
    return new Response(FALLBACK_HTML, {
      status: 503,
      headers: { "Content-Type": "text/html; charset=utf-8" },
    });
  }
}

async function staticFile(request) {
  const cache = await caches.open(STATIC);
  if (!DEV) {
    const hit = await cache.match(request);
    if (hit) return hit;
  }
  try {
    const res = await fetch(request);
    if (res.ok) await cache.put(request, res.clone());
    return res;
  } catch (err) {
    const hit = await cache.match(request);
    if (hit) return hit;
    throw err;
  }
}

async function shellFile(request) {
  try {
    return await fetch(request);
  } catch (err) {
    const hit = await (await caches.open(STATIC)).match(request, { ignoreSearch: true });
    if (hit) return hit;
    throw err;
  }
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // The API (and the stored files it serves) is never cached here.
  if (url.pathname.startsWith("/api/")) return;

  if (request.mode === "navigate") {
    event.respondWith(navigate(request));
    return;
  }
  if (url.pathname.startsWith("/_next/static/")) {
    event.respondWith(staticFile(request));
    return;
  }
  if (
    url.pathname === "/app.webmanifest" ||
    url.pathname === "/favicon.ico" ||
    url.pathname.startsWith("/icons/")
  ) {
    event.respondWith(shellFile(request));
  }
  // Everything else (page data for in-app navigation included) goes to the
  // network as usual; with no connection it fails, and the app then loads
  // the page itself, which `navigate` answers from the cache.
});
