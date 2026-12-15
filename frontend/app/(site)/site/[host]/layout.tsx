/**
 * A company's public website. `proxy.ts` sends every request on a website's
 * hostname here (`/site/<host>/…`); on the app's own hostname this address
 * does not answer. The root layout leaves the app's providers out for these
 * pages, so nothing here can use sign-in, app settings or React Query.
 */

import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SiteFooter, SiteFrame, SiteHeader } from "@/components/website/blocks/SiteChrome";
import { mediaUrl } from "@/lib/website-blocks";
import { SITE_ASSET_BASE, cleanHost, readSite, siteOrigin } from "@/lib/website-server";

export const dynamic = "force-dynamic";

type Params = Promise<{ host: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const host = cleanHost((await params).host);
  if (!host) return {};
  const { data: site } = await readSite(host);
  if (!site) return { title: "Page not found", robots: { index: false } };

  const origin = await siteOrigin(site.primary_host ?? host);
  const icon = mediaUrl(site.favicon_url ?? site.logo_url, SITE_ASSET_BASE);
  const share = mediaUrl(site.share_image_url, SITE_ASSET_BASE);
  const title = site.seo_title ?? site.name;
  return {
    metadataBase: new URL(origin),
    title: { default: title, template: `%s | ${site.name}` },
    description: site.seo_description ?? site.tagline ?? undefined,
    icons: icon ? { icon } : undefined,
    openGraph: {
      siteName: site.name,
      type: "website",
      images: share ? [share] : undefined,
    },
    verification: site.verification_tag ? { google: site.verification_tag } : undefined,
    robots: site.maintenance ? { index: false, follow: false } : undefined,
  };
}

export default async function SiteLayout({ children, params }: { children: React.ReactNode; params: Params }) {
  const host = cleanHost((await params).host);
  if (!host) notFound();
  const { data: site } = await readSite(host);
  // No site on this hostname, or one that is not switched on.
  if (!site) notFound();

  if (site.maintenance) {
    return (
      <SiteFrame site={site}>
        <main className="ws-section" data-bg="none" data-width="narrow" data-spacing="large" style={{ minHeight: "100vh", textAlign: "center" }}>
          <div className="ws-inner">
            <h1 className="ws-h1">{site.name}</h1>
            <p className="ws-lead" style={{ marginTop: "1rem", whiteSpace: "pre-line" }}>
              {site.maintenance_message ?? "This site is being updated. Please come back soon."}
            </p>
          </div>
        </main>
      </SiteFrame>
    );
  }

  return (
    <SiteFrame site={site} style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <a href="#content" className="ws-skip">
        Skip to the content
      </a>
      <SiteHeader site={site} assetBase={SITE_ASSET_BASE} />
      <main id="content" style={{ flex: 1 }}>
        {children}
      </main>
      <SiteFooter site={site} />
    </SiteFrame>
  );
}
