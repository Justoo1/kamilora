/** A site's sitemap: its published pages, posts and events, on its primary hostname. */

import { cleanHost, readSitemap, siteOrigin } from "@/lib/website-server";

export const dynamic = "force-dynamic";

function escapeXml(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");
}

export async function GET(_request: Request, { params }: { params: Promise<{ host: string }> }) {
  const host = cleanHost((await params).host);
  const { data } = host ? await readSitemap(host) : { data: null };
  if (!host || !data) return new Response("Not found", { status: 404 });

  const origin = await siteOrigin(data.primary_host ?? host);
  const urls = data.entries
    .map((entry) => {
      const loc = escapeXml(`${origin}${entry.path === "/" ? "/" : entry.path}`);
      return `  <url><loc>${loc}</loc><lastmod>${escapeXml(entry.updated_at.slice(0, 10))}</lastmod></url>`;
    })
    .join("\n");
  const xml = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`;
  return new Response(xml, { headers: { "Content-Type": "application/xml; charset=utf-8" } });
}
