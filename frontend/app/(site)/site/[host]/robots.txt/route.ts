/** A site's robots file. A site that is off or being updated asks not to be read. */

import { cleanHost, readSite, siteOrigin } from "@/lib/website-server";

export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: Promise<{ host: string }> }) {
  const host = cleanHost((await params).host);
  const { data: site } = host ? await readSite(host) : { data: null };
  const headers = { "Content-Type": "text/plain; charset=utf-8" };
  if (!host || !site || site.maintenance) {
    return new Response("User-agent: *\nDisallow: /\n", { headers });
  }
  const origin = await siteOrigin(site.primary_host ?? host);
  return new Response(`User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: ${origin}/sitemap.xml\n`, { headers });
}
