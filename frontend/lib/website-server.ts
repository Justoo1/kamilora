/**
 * How the public site's pages read their data: on the server, straight from
 * the backend, saying which hostname the visitor asked for. Nothing here is
 * cached between requests, so a page published a moment ago is what the next
 * visitor sees; `cache()` only shares one read between a page and its
 * metadata within a request.
 */

import { cache } from "react";
import { headers } from "next/headers";

import type {
  PublicEvent,
  PublicEventList,
  PublicPost,
  PublicPostPage,
  PublicResolve,
  PublicSite,
} from "@/lib/website";

const BACKEND = (process.env.BACKEND_URL ?? "http://backend:8000").replace(/\/$/, "");

/** Where stored files are from a page of a public site. */
export const SITE_ASSET_BASE = "/api";

export interface Answer<T> {
  status: number;
  data: T | null;
}

async function read<T>(host: string, path: string): Promise<Answer<T>> {
  try {
    const res = await fetch(`${BACKEND}/website/public${path}`, {
      headers: { "X-Site-Host": host, Accept: "application/json" },
      cache: "no-store",
    });
    if (!res.ok) return { status: res.status, data: null };
    return { status: res.status, data: (await res.json()) as T };
  } catch {
    return { status: 502, data: null };
  }
}

/** A hostname from the address, safe to send on: lowercase letters, digits, dots, hyphens. */
export function cleanHost(raw: string): string | null {
  const host = decodeURIComponent(raw).trim().toLowerCase();
  return /^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$/.test(host) ? host : null;
}

export const readSite = cache((host: string) => read<PublicSite>(host, "/site"));

export const readPath = cache((host: string, path: string) =>
  read<PublicResolve>(host, `/resolve?path=${encodeURIComponent(path)}`),
);

export const readPosts = cache((host: string, page: number) =>
  read<PublicPostPage>(host, `/posts?page=${page}`),
);

export const readPost = cache((host: string, slug: string) =>
  read<PublicPost>(host, `/posts/${encodeURIComponent(slug)}`),
);

export const readEvents = cache((host: string) => read<PublicEventList>(host, "/events"));

export const readEvent = cache((host: string, slug: string) =>
  read<PublicEvent>(host, `/events/${encodeURIComponent(slug)}`),
);

export function readSitemap(host: string) {
  return read<{ primary_host: string | null; entries: { path: string; updated_at: string }[] }>(host, "/sitemap");
}

/**
 * The origin a site is read on ("https://www.school.example"), for links
 * that must be whole: the sitemap, canonical addresses, the redirect to the
 * primary hostname. In development the port the visitor used is kept.
 */
export async function siteOrigin(host: string): Promise<string> {
  const h = await headers();
  const proto = h.get("x-forwarded-proto")?.split(",")[0].trim() || (process.env.NODE_ENV === "production" ? "https" : "http");
  const port = h.get("x-site-port");
  const withPort = port && !["80", "443", ""].includes(port) && process.env.NODE_ENV !== "production" ? `${host}:${port}` : host;
  return `${proto}://${withPort}`;
}
