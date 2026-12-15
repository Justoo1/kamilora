/**
 * The components that draw a page's blocks. One set, used by the public site
 * (on the server) and by the editor's preview, so what is edited is what is
 * published. No hooks here: the one interactive block, the form, is its own
 * client component.
 *
 * Rich text (`html`, `*_html`) was cleaned by the server when it was saved
 * (`website/sanitize.py`), which is why it is printed as it is.
 */

import type { ReactNode } from "react";

import {
  formatBytes,
  isExternalHref,
  mapEmbedUrl,
  mapLinkUrl,
  mediaSrcSet,
  mediaUrl,
  videoEmbedUrl,
  type Block,
  type BlockLink,
  type MediaFile,
} from "@/lib/website-blocks";
import type { PublicEventCard, PublicPostCard } from "@/lib/website";
import { SOCIAL_LABELS, SOCIAL_NETWORKS, eventWhen, siteDate, siteDateOf, siteDayMonth } from "@/lib/website-site";

import type { BlockContext } from "./context";
import { SiteForm } from "./SiteForm";

// ── Small parts ───────────────────────────────────────────────────────────────

export function SiteImage({
  file,
  ctx,
  sizes,
  className,
  alt,
  eager = false,
}: {
  file: MediaFile | null | undefined;
  ctx: Pick<BlockContext, "assetBase">;
  sizes: string;
  className?: string;
  /** Overrides the file's own description (empty = decorative). */
  alt?: string;
  eager?: boolean;
}) {
  const src = mediaUrl(file?.url, ctx.assetBase);
  if (!file || !src) return null;
  return (
    // eslint-disable-next-line @next/next/no-img-element -- stored files, own renditions
    <img
      src={src}
      srcSet={mediaSrcSet(file, ctx.assetBase)}
      sizes={sizes}
      width={file.width ?? undefined}
      height={file.height ?? undefined}
      alt={alt ?? file.alt_text ?? ""}
      loading={eager ? "eager" : "lazy"}
      decoding="async"
      className={className}
    />
  );
}

export function SiteLink({
  href,
  className,
  children,
  newTab,
}: {
  href: string;
  className?: string;
  children: ReactNode;
  newTab?: boolean;
}) {
  const external = isExternalHref(href);
  return (
    <a
      href={href}
      className={className}
      {...(external || newTab ? { target: "_blank", rel: "noopener noreferrer" } : {})}
    >
      {children}
    </a>
  );
}

function Buttons({ primary, secondary }: { primary: BlockLink | null; secondary: BlockLink | null }) {
  if (!primary && !secondary) return null;
  return (
    <div className="ws-btn-row">
      {primary && (
        <SiteLink href={primary.href} className="ws-btn">
          {primary.label}
        </SiteLink>
      )}
      {secondary && (
        <SiteLink href={secondary.href} className="ws-btn ws-btn-outline">
          {secondary.label}
        </SiteLink>
      )}
    </div>
  );
}

function Head({ heading, text, centre = false }: { heading: string | null; text?: string | null; centre?: boolean }) {
  if (!heading && !text) return null;
  return (
    <div className="ws-block-head" data-centre={centre}>
      {heading && <h2 className="ws-h2">{heading}</h2>}
      {text && <p className="ws-lead" style={{ marginTop: heading ? "0.625rem" : 0 }}>{text}</p>}
    </div>
  );
}

export function Prose({ html, className }: { html: string; className?: string }) {
  if (!html) return null;
  return <div className={className ? `ws-prose ${className}` : "ws-prose"} dangerouslySetInnerHTML={{ __html: html }} />;
}

/** Shown only in the editor, where a block has nothing to draw yet. */
function Empty({ ctx, children }: { ctx: BlockContext; children: ReactNode }) {
  if (!ctx.preview) return null;
  return <div className="ws-empty">{children}</div>;
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

function Portrait({ file, name, ctx, small = false }: { file: MediaFile | undefined; name: string; ctx: BlockContext; small?: boolean }) {
  const cls = small ? "ws-avatar ws-avatar-sm" : "ws-avatar";
  if (file) return <SiteImage file={file} ctx={ctx} sizes={small ? "48px" : "96px"} className={cls} alt="" />;
  return (
    <span className={`${cls} ws-initials`} aria-hidden="true" style={small ? { fontSize: "1rem" } : undefined}>
      {initials(name)}
    </span>
  );
}

export function PostCard({ post, ctx }: { post: PublicPostCard; ctx: Pick<BlockContext, "assetBase" | "site"> }) {
  return (
    <a href={post.path} className="ws-card">
      {post.cover && <SiteImage file={post.cover} ctx={ctx} sizes="(min-width: 960px) 33vw, 100vw" className="ws-cover" alt="" />}
      <div className="ws-card-body">
        <p className="ws-muted" style={{ fontSize: "0.8125rem" }}>
          {post.kind === "announcement" ? "Announcement · " : ""}
          {siteDateOf(post.published_at, ctx.site.time_zone)}
        </p>
        <h3 className="ws-h3" style={{ marginTop: "0.25rem" }}>{post.title}</h3>
        {post.excerpt && <p className="ws-muted" style={{ marginTop: "0.5rem" }}>{post.excerpt}</p>}
      </div>
    </a>
  );
}

export function EventRow({ event }: { event: PublicEventCard }) {
  const badge = siteDayMonth(event.start_date);
  return (
    <a href={event.path} className="ws-event">
      <span className="ws-event-date" aria-hidden="true">
        <b>{badge.day}</b>
        <span>{badge.month}</span>
      </span>
      <span style={{ minWidth: 0 }}>
        <span className="ws-h3" style={{ display: "block" }}>{event.title}</span>
        <span className="ws-muted" style={{ display: "block", fontSize: "0.9375rem" }}>
          {eventWhen(event)}
          {event.location ? ` · ${event.location}` : ""}
        </span>
        {event.summary && <span style={{ display: "block", marginTop: "0.25rem" }}>{event.summary}</span>}
      </span>
    </a>
  );
}

// ── Content another app supplies ──────────────────────────────────────────────

interface DateRow {
  name: string;
  start_date: string;
  end_date: string | null;
}

function dateRows(value: unknown): DateRow[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (r): r is DateRow => Boolean(r) && typeof r === "object" && typeof r.name === "string" && typeof r.start_date === "string",
  );
}

function DateTable({ caption, first, rows }: { caption: string; first: string; rows: DateRow[] }) {
  if (rows.length === 0) return null;
  return (
    <div className="ws-scroll-x">
      <table className="ws-table">
        <caption className="ws-h3" style={{ textAlign: "left", paddingBottom: "0.5rem" }}>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">{first}</th>
            <th scope="col">From</th>
            <th scope="col">To</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td>{r.name}</td>
              <td>{siteDate(r.start_date)}</td>
              <td>{siteDate(r.end_date ?? r.start_date)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SourceContent({ source, data, ctx }: { source: string; data: Record<string, unknown> | undefined; ctx: BlockContext }) {
  if (!data) {
    return <Empty ctx={ctx}>{source ? "This content is not available at the moment." : "Choose what to show here."}</Empty>;
  }
  if (source === "school.term_dates") {
    const terms = dateRows(data.terms);
    const closures = dateRows(data.closures);
    if (terms.length === 0 && closures.length === 0) {
      return <Empty ctx={ctx}>No term dates have been set in School yet.</Empty>;
    }
    const year = typeof data.year === "string" ? data.year : null;
    return (
      <div style={{ display: "grid", gap: "2rem" }}>
        <DateTable caption={year ? `Terms, ${year}` : "Terms"} first="Term" rows={terms} />
        <DateTable caption="Holidays and breaks" first="Closure" rows={closures} />
      </div>
    );
  }
  if (source === "admissions.apply") {
    const open = data.open === true;
    const intake = typeof data.intake === "string" ? data.intake : null;
    const closes = typeof data.closes_on === "string" ? data.closes_on : null;
    const opens = typeof data.opens_on === "string" ? data.opens_on : null;
    const instructions = typeof data.instructions === "string" ? data.instructions : null;
    const applyPath = typeof data.apply_path === "string" ? data.apply_path : "/apply";
    return (
      <div className="ws-notice">
        <p className="ws-h3">
          {open ? `Applications are open${intake ? ` for ${intake}` : ""}.` : "Applications are closed at the moment."}
        </p>
        {open && closes && <p className="ws-muted">Apply by {siteDate(closes)}.</p>}
        {!open && opens && <p className="ws-muted">Applications open on {siteDate(opens)}.</p>}
        {instructions && <p style={{ marginTop: "0.5rem", whiteSpace: "pre-line" }}>{instructions}</p>}
        {open && (
          <div className="ws-btn-row" style={{ marginTop: "1rem" }}>
            <a href={applyPath} className="ws-btn">Apply now</a>
          </div>
        )}
      </div>
    );
  }
  return <Empty ctx={ctx}>This content can&apos;t be shown.</Empty>;
}

// ── The blocks ────────────────────────────────────────────────────────────────

function BlockBody({ block, ctx, first }: { block: Block; ctx: BlockContext; first: boolean }) {
  const media = (id: string | null | undefined) => (id ? ctx.media[id] : undefined);
  const site = ctx.site;

  switch (block.type) {
    case "hero": {
      const HeadingTag = first ? "h1" : "h2";
      const text = (
        <div className="ws-hero-text">
          {block.eyebrow && <p className="ws-eyebrow">{block.eyebrow}</p>}
          <HeadingTag className="ws-h1" style={{ marginTop: block.eyebrow ? "0.5rem" : 0 }}>{block.heading}</HeadingTag>
          {block.text && <p className="ws-lead" style={{ marginTop: "1rem" }}>{block.text}</p>}
          <Buttons primary={block.primary} secondary={block.secondary} />
        </div>
      );
      const picture = media(block.media_id);
      if (block.layout === "split") {
        return (
          <div className="ws-hero ws-hero-split" data-layout="split">
            {text}
            {picture ? (
              <SiteImage file={picture} ctx={ctx} sizes="(min-width: 900px) 50vw, 100vw" eager={first} />
            ) : (
              <Empty ctx={ctx}>Choose a picture to sit beside the text.</Empty>
            )}
          </div>
        );
      }
      return <div className="ws-hero" data-layout={block.layout}>{text}</div>;
    }

    case "rich_text":
      return block.html ? <Prose html={block.html} /> : <Empty ctx={ctx}>Write some text.</Empty>;

    case "image": {
      const picture = media(block.media_id);
      if (!picture) return <Empty ctx={ctx}>Choose a picture.</Empty>;
      const img = <SiteImage file={picture} ctx={ctx} sizes={block.size === "medium" ? "(min-width: 640px) 576px, 100vw" : "100vw"} />;
      return (
        <figure className="ws-figure" data-size={block.size}>
          {block.href ? <SiteLink href={block.href}>{img}</SiteLink> : img}
          {block.caption && <figcaption>{block.caption}</figcaption>}
        </figure>
      );
    }

    case "image_text": {
      const picture = media(block.media_id);
      return (
        <div className="ws-split" data-side={block.image_side}>
          <div>
            {picture ? (
              <SiteImage file={picture} ctx={ctx} sizes="(min-width: 900px) 50vw, 100vw" />
            ) : (
              <Empty ctx={ctx}>Choose a picture.</Empty>
            )}
          </div>
          <div>
            {block.heading && <h2 className="ws-h2" style={{ marginBottom: "1rem" }}>{block.heading}</h2>}
            <Prose html={block.html} />
            {block.button && <Buttons primary={block.button} secondary={null} />}
          </div>
        </div>
      );
    }

    case "gallery": {
      const items = block.items.filter((item) => media(item.media_id));
      return (
        <>
          <Head heading={block.heading} />
          {items.length === 0 ? (
            <Empty ctx={ctx}>Add some photographs.</Empty>
          ) : (
            <div className="ws-grid ws-gallery" data-cols={block.columns}>
              {items.map((item, i) => (
                <figure key={i}>
                  <SiteImage file={media(item.media_id)} ctx={ctx} sizes="(min-width: 960px) 33vw, 50vw" />
                  {item.caption && <figcaption>{item.caption}</figcaption>}
                </figure>
              ))}
            </div>
          )}
        </>
      );
    }

    case "facts":
      return (
        <>
          <Head heading={block.heading} centre />
          {block.items.length === 0 ? (
            <Empty ctx={ctx}>Add a few facts.</Empty>
          ) : (
            <dl className="ws-facts">
              {block.items.map((item, i) => (
                <div key={i} style={{ display: "flex", flexDirection: "column-reverse" }}>
                  <dt className="ws-muted">{item.label}</dt>
                  <dd className="ws-fact-value" style={{ margin: 0 }}>{item.value}</dd>
                </div>
              ))}
            </dl>
          )}
        </>
      );

    case "cards":
      return (
        <>
          <Head heading={block.heading} text={block.text} />
          {block.items.length === 0 ? (
            <Empty ctx={ctx}>Add some cards.</Empty>
          ) : (
            <div className="ws-grid" data-cols={block.columns}>
              {block.items.map((item, i) => {
                const inner = (
                  <>
                    {media(item.media_id) && (
                      <SiteImage file={media(item.media_id)} ctx={ctx} sizes="(min-width: 960px) 33vw, 100vw" className="ws-cover" alt="" />
                    )}
                    <div className="ws-card-body">
                      <h3 className="ws-h3">{item.title}</h3>
                      {item.text && <p className="ws-muted" style={{ marginTop: "0.5rem" }}>{item.text}</p>}
                    </div>
                  </>
                );
                return item.href ? (
                  <SiteLink key={i} href={item.href} className="ws-card">{inner}</SiteLink>
                ) : (
                  <div key={i} className="ws-card">{inner}</div>
                );
              })}
            </div>
          )}
        </>
      );

    case "staff":
      return (
        <>
          <Head heading={block.heading} text={block.text} />
          {block.items.length === 0 ? (
            <Empty ctx={ctx}>Add your people.</Empty>
          ) : (
            <ul className="ws-grid" data-cols={3} style={{ listStyle: "none", padding: 0, margin: 0 }}>
              {block.items.map((item, i) => (
                <li key={i} style={{ display: "flex", gap: "1rem", alignItems: "flex-start" }}>
                  <Portrait file={media(item.media_id)} name={item.name} ctx={ctx} />
                  <div style={{ minWidth: 0 }}>
                    <p className="ws-h3">{item.name}</p>
                    {item.role && <p className="ws-muted">{item.role}</p>}
                    {item.bio && <p style={{ marginTop: "0.375rem", fontSize: "0.9375rem" }}>{item.bio}</p>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      );

    case "testimonials":
      return (
        <>
          <Head heading={block.heading} centre />
          {block.items.length === 0 ? (
            <Empty ctx={ctx}>Add what people say about you.</Empty>
          ) : (
            <div className="ws-grid" data-cols={block.items.length === 1 ? 1 : block.items.length === 2 ? 2 : 3}>
              {block.items.map((item, i) => (
                <figure key={i} className="ws-card" style={{ margin: 0 }}>
                  <div className="ws-card-body">
                    <blockquote className="ws-quote" style={{ margin: 0 }}>{item.quote}</blockquote>
                    <figcaption style={{ display: "flex", gap: "0.75rem", alignItems: "center", marginTop: "1rem" }}>
                      <Portrait file={media(item.media_id)} name={item.name} ctx={ctx} small />
                      <span>
                        <span style={{ display: "block", fontWeight: 600 }}>{item.name}</span>
                        {item.role && <span className="ws-muted" style={{ fontSize: "0.875rem" }}>{item.role}</span>}
                      </span>
                    </figcaption>
                  </div>
                </figure>
              ))}
            </div>
          )}
        </>
      );

    case "faq":
      return (
        <>
          <Head heading={block.heading} />
          {block.items.length === 0 ? (
            <Empty ctx={ctx}>Add a question.</Empty>
          ) : (
            <div className="ws-faq">
              {block.items.map((item, i) => (
                <details key={i}>
                  <summary>{item.question}</summary>
                  <Prose html={item.answer_html} />
                </details>
              ))}
            </div>
          )}
        </>
      );

    case "cta":
      return (
        <div className="ws-cta">
          <h2 className="ws-h2">{block.heading}</h2>
          {block.text && <p className="ws-lead" style={{ marginTop: "0.75rem" }}>{block.text}</p>}
          <Buttons primary={block.primary} secondary={block.secondary} />
        </div>
      );

    case "contact": {
      const c = site.contact;
      const social = SOCIAL_NETWORKS.filter((n) => site.social[n]);
      const rows: [string, ReactNode][] = [];
      if (block.show_address && c.address) rows.push(["Address", c.address]);
      if (block.show_phone && c.phone) rows.push(["Phone", <a key="p" href={`tel:${c.phone.replace(/[^\d+]/g, "")}`} className="ws-link">{c.phone}</a>]);
      if (block.show_email && c.email) rows.push(["Email", <a key="e" href={`mailto:${c.email}`} className="ws-link">{c.email}</a>]);
      if (block.show_hours && c.hours) rows.push(["Hours", c.hours]);
      if (block.show_social && social.length > 0) {
        rows.push([
          "Follow us",
          <span key="s" className="ws-social">
            {social.map((n) => (
              <a key={n} href={site.social[n]} className="ws-link" target="_blank" rel="noopener noreferrer">
                {SOCIAL_LABELS[n]}
              </a>
            ))}
          </span>,
        ]);
      }
      return (
        <>
          <Head heading={block.heading} text={block.text} />
          {rows.length === 0 ? (
            <Empty ctx={ctx}>Add your contact details in Website, Settings.</Empty>
          ) : (
            <dl className="ws-contact">
              {rows.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          )}
        </>
      );
    }

    case "map": {
      const title = block.label ?? `Map of ${site.name}`;
      return (
        <>
          <Head heading={block.heading} />
          <iframe
            className="ws-frame ws-frame-map"
            src={mapEmbedUrl(block.latitude, block.longitude, block.zoom)}
            title={title}
            loading="lazy"
            referrerPolicy="no-referrer"
          />
          <p className="ws-muted" style={{ marginTop: "0.5rem", fontSize: "0.875rem" }}>
            {block.label ? `${block.label} · ` : ""}
            <a href={mapLinkUrl(block.latitude, block.longitude, block.zoom)} className="ws-link" target="_blank" rel="noopener noreferrer">
              Open a larger map
            </a>
          </p>
        </>
      );
    }

    case "video": {
      const src = videoEmbedUrl(block);
      return (
        <>
          <Head heading={block.heading} />
          {src ? (
            <iframe
              className="ws-frame ws-frame-video"
              src={src}
              title={block.caption ?? block.heading ?? "Video"}
              loading="lazy"
              allow="accelerometer; encrypted-media; gyroscope; picture-in-picture; fullscreen"
              allowFullScreen
              referrerPolicy="strict-origin-when-cross-origin"
            />
          ) : (
            <Empty ctx={ctx}>Paste a YouTube or Vimeo link.</Empty>
          )}
          {block.caption && <p className="ws-muted" style={{ marginTop: "0.5rem", fontSize: "0.875rem", textAlign: "center" }}>{block.caption}</p>}
        </>
      );
    }

    case "downloads": {
      const items = block.items.filter((item) => media(item.media_id));
      return (
        <>
          <Head heading={block.heading} text={block.text} />
          {items.length === 0 ? (
            <Empty ctx={ctx}>Add documents to download.</Empty>
          ) : (
            <div className="ws-downloads">
              {items.map((item, i) => {
                const file = media(item.media_id)!;
                return (
                  <a key={i} href={mediaUrl(file.url, ctx.assetBase) ?? "#"} className="ws-download" download={file.file_name}>
                    <span style={{ minWidth: 0 }}>
                      <span style={{ display: "block", fontWeight: 600 }}>{item.title}</span>
                      {item.text && <span className="ws-muted" style={{ fontSize: "0.9375rem" }}>{item.text}</span>}
                    </span>
                    <span className="ws-muted" style={{ flex: "none", fontSize: "0.8125rem" }}>
                      {file.kind === "document" ? "PDF" : "Image"} · {formatBytes(file.size_bytes)}
                    </span>
                  </a>
                );
              })}
            </div>
          )}
        </>
      );
    }

    case "form": {
      const form = ctx.forms[block.id];
      return (
        <>
          <Head heading={block.heading} text={block.text} />
          {form ? (
            <SiteForm
              form={form}
              path={ctx.path}
              preview={ctx.preview}
              turnstileSiteKey={site.turnstile_site_key}
            />
          ) : (
            <Empty ctx={ctx}>{block.form_id ? "This form is switched off." : "Choose a form."}</Empty>
          )}
        </>
      );
    }

    case "news": {
      const posts = ctx.news[block.id] ?? [];
      if (posts.length === 0 && !ctx.preview) return null;
      return (
        <>
          <Head heading={block.heading} />
          {posts.length === 0 ? (
            <Empty ctx={ctx}>Published posts will show here.</Empty>
          ) : (
            <div className="ws-grid" data-cols={Math.min(3, Math.max(posts.length, 1))}>
              {posts.map((post) => <PostCard key={post.path} post={post} ctx={ctx} />)}
            </div>
          )}
          {block.show_all_link && posts.length > 0 && (
            <p style={{ marginTop: "1.5rem" }}><a href="/news" className="ws-link">All news</a></p>
          )}
        </>
      );
    }

    case "events": {
      const list = ctx.events[block.id] ?? [];
      if (list.length === 0 && !ctx.preview) return null;
      return (
        <>
          <Head heading={block.heading} />
          {list.length === 0 ? (
            <Empty ctx={ctx}>Published events still to come will show here.</Empty>
          ) : (
            <div className="ws-grid" data-cols={list.length > 1 ? 2 : 1}>
              {list.map((event) => <EventRow key={event.path} event={event} />)}
            </div>
          )}
          {block.show_all_link && list.length > 0 && (
            <p style={{ marginTop: "1.5rem" }}><a href="/events" className="ws-link">All events</a></p>
          )}
        </>
      );
    }

    case "source": {
      const data = ctx.sources[block.id];
      if (!data && !ctx.preview) return null;
      return (
        <>
          <Head heading={block.heading} text={block.text} />
          <SourceContent source={block.source} data={data} ctx={ctx} />
        </>
      );
    }

    case "spacer":
      return null;
  }
}

/** One block inside its section (background, width, spacing, anchor). */
export function BlockSection({ block, ctx, first = false }: { block: Block; ctx: BlockContext; first?: boolean }) {
  const s = block.section;
  if (s.hidden && !ctx.preview) return null;

  if (block.type === "spacer") {
    return (
      <div className="ws-spacer" data-size={block.size} id={s.anchor ?? undefined} style={s.hidden ? { opacity: 0.4 } : undefined}>
        {block.line && <hr />}
      </div>
    );
  }

  const body = <BlockBody block={block} ctx={ctx} first={first} />;
  // A block with nothing to show (no news yet, content switched off) leaves no
  // empty band on the public page.
  if (!ctx.preview && isNothing(block, ctx)) return null;

  const heroPicture = block.type === "hero" && block.layout !== "split" && block.media_id ? ctx.media[block.media_id] : undefined;
  const sectionPicture = s.background === "image" && s.background_media_id ? ctx.media[s.background_media_id] : undefined;
  const backdrop = heroPicture ?? sectionPicture;
  const bg = backdrop ? "image" : s.background === "image" ? "dark" : s.background;

  return (
    <section
      className="ws-section"
      id={s.anchor ?? undefined}
      data-bg={bg}
      data-width={s.width}
      data-spacing={block.type === "hero" && s.spacing === "normal" ? "large" : s.spacing}
      data-block={block.type}
      style={s.hidden ? { opacity: 0.4 } : undefined}
    >
      {backdrop && (
        <>
          <SiteImage file={backdrop} ctx={ctx} sizes="100vw" className="ws-section-bg" alt="" eager={first} />
          <div className="ws-section-shade" />
        </>
      )}
      <div className="ws-inner">{body}</div>
    </section>
  );
}

function isNothing(block: Block, ctx: BlockContext): boolean {
  switch (block.type) {
    case "news":
      return (ctx.news[block.id] ?? []).length === 0;
    case "events":
      return (ctx.events[block.id] ?? []).length === 0;
    case "source":
      return !ctx.sources[block.id];
    case "form":
      return !ctx.forms[block.id] && !block.heading && !block.text;
    case "rich_text":
      return !block.html;
    case "image":
      return !block.media_id || !ctx.media[block.media_id];
    case "gallery":
      return !block.heading && block.items.every((i) => !ctx.media[i.media_id]);
    case "facts":
    case "cards":
    case "staff":
    case "testimonials":
    case "faq":
    case "downloads":
      return !block.heading && block.items.length === 0;
    default:
      return false;
  }
}

/** A page's blocks, top to bottom. */
export function BlockList({ blocks, ctx }: { blocks: Block[]; ctx: BlockContext }) {
  const firstShown = blocks.findIndex((b) => !b.section.hidden);
  return (
    <>
      {blocks.map((block, i) => (
        <BlockSection key={block.id} block={block} ctx={ctx} first={i === firstShown} />
      ))}
    </>
  );
}
