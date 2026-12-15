/**
 * Every page of a public site. The path decides what is drawn:
 *
 *   /news, /news/<slug>       the posts list and one post
 *   /events, /events/<slug>   the events list and one event
 *   anything else             asked of the backend: a page, a redirect, or nothing
 *
 * Only published content ever comes back; a draft is not found.
 */

import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { BlockList, EventRow, PostCard, Prose, SiteImage } from "@/components/website/blocks/Blocks";
import type { BlockContext } from "@/components/website/blocks/context";
import { ViewPing } from "@/components/website/blocks/ViewPing";
import type { PublicSite } from "@/lib/website";
import { asBlocks, mediaUrl } from "@/lib/website-blocks";
import { eventWhen, siteDateOf } from "@/lib/website-site";
import {
  SITE_ASSET_BASE,
  cleanHost,
  readEvent,
  readEvents,
  readPath,
  readPost,
  readPosts,
  readSite,
  siteOrigin,
} from "@/lib/website-server";

export const dynamic = "force-dynamic";

type Params = Promise<{ host: string; slug?: string[] }>;
type Search = Promise<Record<string, string | string[] | undefined>>;

const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

type Target =
  | { kind: "news"; page: number }
  | { kind: "post"; slug: string }
  | { kind: "events" }
  | { kind: "event"; slug: string }
  | { kind: "path"; path: string };

function targetOf(slug: string[] | undefined, search: Record<string, string | string[] | undefined>): Target {
  const parts = (slug ?? []).map((p) => decodeURIComponent(p));
  if (parts[0] === "news" && parts.length === 1) {
    const raw = Array.isArray(search.page) ? search.page[0] : search.page;
    const page = Number.parseInt(raw ?? "1", 10);
    return { kind: "news", page: Number.isFinite(page) && page >= 1 && page <= 10_000 ? page : 1 };
  }
  if (parts[0] === "news" && parts.length === 2 && SLUG.test(parts[1])) return { kind: "post", slug: parts[1] };
  if (parts[0] === "events" && parts.length === 1) return { kind: "events" };
  if (parts[0] === "events" && parts.length === 2 && SLUG.test(parts[1])) return { kind: "event", slug: parts[1] };
  return { kind: "path", path: `/${parts.join("/")}` };
}

function pathOf(target: Target): string {
  switch (target.kind) {
    case "news":
      return "/news";
    case "post":
      return `/news/${target.slug}`;
    case "events":
      return "/events";
    case "event":
      return `/events/${target.slug}`;
    case "path":
      return target.path;
  }
}

export async function generateMetadata({ params, searchParams }: { params: Params; searchParams: Search }): Promise<Metadata> {
  const { host: rawHost, slug } = await params;
  const host = cleanHost(rawHost);
  if (!host) return {};
  const { data: site } = await readSite(host);
  if (!site || site.maintenance) return {};
  const target = targetOf(slug, await searchParams);
  const canonical = pathOf(target);
  const share = (url: string | null | undefined) => {
    const full = mediaUrl(url, SITE_ASSET_BASE);
    return full ? { images: [full] } : {};
  };

  switch (target.kind) {
    case "news":
      return { title: "News", alternates: { canonical } };
    case "events":
      return { title: "Events", alternates: { canonical } };
    case "post": {
      const { data: post } = await readPost(host, target.slug);
      if (!post) return { title: "Page not found", robots: { index: false } };
      const description = post.seo_description ?? post.excerpt ?? undefined;
      return {
        title: post.title,
        description,
        alternates: { canonical },
        openGraph: { type: "article", title: post.title, description, publishedTime: post.published_at, ...share(post.cover?.url) },
      };
    }
    case "event": {
      const { data: event } = await readEvent(host, target.slug);
      if (!event) return { title: "Page not found", robots: { index: false } };
      const description = event.summary ?? `${eventWhen(event)}${event.location ? `, ${event.location}` : ""}`;
      return { title: event.title, description, alternates: { canonical }, openGraph: { title: event.title, description, ...share(event.cover?.url) } };
    }
    case "path": {
      const { data } = await readPath(host, target.path);
      const page = data?.kind === "page" ? data.page : null;
      if (!page) return { title: "Page not found", robots: { index: false } };
      const description = page.seo_description ?? site.seo_description ?? site.tagline ?? undefined;
      // The home page takes the site's own title whole, not "Home | Site".
      const title = page.seo_title ?? (page.is_home ? { absolute: site.seo_title ?? site.name } : page.title);
      return {
        title,
        description,
        alternates: { canonical: page.path },
        robots: page.no_index ? { index: false, follow: true } : undefined,
        openGraph: { title: page.seo_title ?? page.title, description, ...share(page.share_image_url ?? site.share_image_url) },
      };
    }
  }
}

function PageHead({ title, crumb, children }: { title: string; crumb?: { label: string; href: string }; children?: React.ReactNode }) {
  return (
    <div className="ws-page-head">
      <div className="ws-inner" style={{ maxWidth: "68rem", margin: "0 auto" }}>
        {crumb && (
          <p className="ws-crumbs">
            <a href={crumb.href}>{crumb.label}</a>
          </p>
        )}
        <h1 className="ws-h1">{title}</h1>
        {children}
      </div>
    </div>
  );
}

function ctxOf(site: PublicSite, path: string): Pick<BlockContext, "site" | "assetBase" | "path"> {
  return { site, assetBase: SITE_ASSET_BASE, path };
}

export default async function SitePage({ params, searchParams }: { params: Params; searchParams: Search }) {
  const { host: rawHost, slug } = await params;
  const host = cleanHost(rawHost);
  if (!host) notFound();
  const { data: site } = await readSite(host);
  // The layout has already answered for a missing site or one being updated.
  if (!site || site.maintenance) return null;

  const target = targetOf(slug, await searchParams);
  const path = pathOf(target);

  // One address per site: any other hostname goes to the primary one.
  if (site.primary_host && site.primary_host !== host) {
    redirect(`${await siteOrigin(site.primary_host)}${path === "/" ? "" : path}`);
  }

  if (target.kind === "news") {
    const { data } = await readPosts(host, target.page);
    if (!data || (target.page > 1 && data.items.length === 0)) notFound();
    return (
      <>
        <PageHead title="News" />
        <section className="ws-section" data-bg="none" data-width="normal" data-spacing="normal">
          <div className="ws-inner">
            {data.items.length === 0 ? (
              <p className="ws-lead">There is no news yet.</p>
            ) : (
              <div className="ws-grid" data-cols={3}>
                {data.items.map((post) => (
                  <PostCard key={post.path} post={post} ctx={ctxOf(site, path)} />
                ))}
              </div>
            )}
            {data.pages > 1 && (
              <nav className="ws-pager" aria-label="Pages of news">
                {data.page > 1 ? (
                  <a className="ws-link" href={data.page === 2 ? "/news" : `/news?page=${data.page - 1}`} rel="prev">
                    Newer
                  </a>
                ) : (
                  <span />
                )}
                <span className="ws-muted">
                  Page {data.page} of {data.pages}
                </span>
                {data.page < data.pages ? (
                  <a className="ws-link" href={`/news?page=${data.page + 1}`} rel="next">
                    Older
                  </a>
                ) : (
                  <span />
                )}
              </nav>
            )}
          </div>
        </section>
        <ViewPing path={path} />
      </>
    );
  }

  if (target.kind === "post") {
    const { data: post } = await readPost(host, target.slug);
    if (!post) notFound();
    return (
      <article>
        <PageHead title={post.title} crumb={{ label: "News", href: "/news" }}>
          <p className="ws-muted" style={{ marginTop: "0.75rem" }}>
            {post.kind === "announcement" ? "Announcement · " : ""}
            <time dateTime={post.published_at}>{siteDateOf(post.published_at, site.time_zone)}</time>
            {post.author ? ` · ${post.author}` : ""}
          </p>
        </PageHead>
        <section className="ws-section" data-bg="none" data-width="narrow" data-spacing="normal">
          <div className="ws-inner">
            {post.cover && (
              <figure className="ws-figure" data-size="large" style={{ marginBottom: "2rem" }}>
                <SiteImage file={post.cover} ctx={ctxOf(site, path)} sizes="(min-width: 704px) 704px, 100vw" eager />
              </figure>
            )}
            {post.body ? <Prose html={post.body} /> : post.excerpt ? <p className="ws-lead">{post.excerpt}</p> : null}
          </div>
        </section>
        <ViewPing path={path} />
      </article>
    );
  }

  if (target.kind === "events") {
    const { data } = await readEvents(host);
    if (!data) notFound();
    return (
      <>
        <PageHead title="Events" />
        <section className="ws-section" data-bg="none" data-width="normal" data-spacing="normal">
          <div className="ws-inner" style={{ display: "grid", gap: "3rem" }}>
            <div>
              <h2 className="ws-h2" style={{ marginBottom: "1.25rem" }}>Coming up</h2>
              {data.upcoming.length === 0 ? (
                <p className="ws-lead">No events are planned at the moment.</p>
              ) : (
                <div className="ws-grid" data-cols={2}>
                  {data.upcoming.map((event) => (
                    <EventRow key={event.path} event={event} />
                  ))}
                </div>
              )}
            </div>
            {data.past.length > 0 && (
              <div>
                <h2 className="ws-h2" style={{ marginBottom: "1.25rem" }}>Past events</h2>
                <div className="ws-grid" data-cols={2}>
                  {data.past.map((event) => (
                    <EventRow key={event.path} event={event} />
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
        <ViewPing path={path} />
      </>
    );
  }

  if (target.kind === "event") {
    const { data: event } = await readEvent(host, target.slug);
    if (!event) notFound();
    return (
      <article>
        <PageHead title={event.title} crumb={{ label: "Events", href: "/events" }}>
          <p className="ws-lead" style={{ marginTop: "0.75rem" }}>
            {eventWhen(event)}
            {event.location ? ` · ${event.location}` : ""}
          </p>
        </PageHead>
        <section className="ws-section" data-bg="none" data-width="narrow" data-spacing="normal">
          <div className="ws-inner">
            {event.cover && (
              <figure className="ws-figure" data-size="large" style={{ marginBottom: "2rem" }}>
                <SiteImage file={event.cover} ctx={ctxOf(site, path)} sizes="(min-width: 704px) 704px, 100vw" eager />
              </figure>
            )}
            {event.description ? <Prose html={event.description} /> : event.summary ? <p className="ws-lead">{event.summary}</p> : null}
          </div>
        </section>
        <ViewPing path={path} />
      </article>
    );
  }

  const { data } = await readPath(host, target.path);
  if (data?.kind === "redirect" && data.location) redirect(data.location);
  const page = data?.kind === "page" ? data.page : null;
  if (!page) notFound();

  const ctx: BlockContext = {
    site,
    media: page.media,
    forms: page.forms,
    news: page.news,
    events: page.events,
    sources: page.sources,
    assetBase: SITE_ASSET_BASE,
    path: page.path,
    preview: false,
  };
  const blocks = asBlocks(page.content);
  // A page that does not open with a hero still needs one top heading.
  const opensWithHero = blocks.find((b) => !b.section.hidden)?.type === "hero";
  return (
    <>
      {!opensWithHero && !page.is_home && <PageHead title={page.title} />}
      {!opensWithHero && page.is_home && <h1 className="ws-trap">{site.name}</h1>}
      <BlockList blocks={blocks} ctx={ctx} />
      <ViewPing path={page.path} />
    </>
  );
}
