/**
 * What surrounds every page of a site: the frame that carries its theme, the
 * announcement bar, the header with its menu and the footer. No hooks: the
 * menus open with <details>, so they work before (and without) scripts.
 */

import type { CSSProperties, ReactNode } from "react";

import type { PublicNavItem, PublicSite } from "@/lib/website";
import { mediaUrl } from "@/lib/website-blocks";
import { SOCIAL_LABELS, SOCIAL_NETWORKS } from "@/lib/website-site";

import { SiteLink } from "./Blocks";
import "./site.css";

/** The element the site's styles hang off, with the theme as CSS variables. */
export function SiteFrame({
  site,
  children,
  className,
  style,
}: {
  site: Pick<PublicSite, "theme" | "on_primary" | "on_accent">;
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
}) {
  const t = site.theme;
  const vars = {
    "--ws-primary": t.primary,
    "--ws-on-primary": site.on_primary,
    "--ws-accent": t.accent,
    "--ws-on-accent": site.on_accent,
    "--ws-bg": t.background,
    "--ws-text": t.text,
    ...style,
  } as CSSProperties;
  return (
    <div className={className ? `ws-site ${className}` : "ws-site"} data-fonts={t.fonts} data-buttons={t.buttons} style={vars}>
      {children}
    </div>
  );
}

function NavLink({ item, className }: { item: PublicNavItem; className?: string }) {
  return (
    <SiteLink href={item.href} newTab={item.open_in_new_tab} className={className}>
      {item.label}
    </SiteLink>
  );
}

export function SiteHeader({ site, assetBase }: { site: PublicSite; assetBase: string }) {
  const logo = mediaUrl(site.logo?.url ?? site.logo_url, assetBase);
  const items = site.header_nav;
  return (
    <>
      {site.announcement_text && (
        <div className="ws-announce" role="region" aria-label="Announcement">
          {site.announcement_link ? (
            <SiteLink href={site.announcement_link}>{site.announcement_text}</SiteLink>
          ) : (
            site.announcement_text
          )}
        </div>
      )}
      <header className="ws-header" data-style={site.theme.header}>
        <div className="ws-header-inner">
          {/* A plain link: "/" here is the site's home, which the proxy maps; next/link would go to the app's. */}
          {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
          <a href="/" className="ws-brand" aria-label={`${site.name}, home`}>
            {/* eslint-disable-next-line @next/next/no-img-element -- stored file */}
            {logo && <img src={logo} alt="" />}
            <span>{site.name}</span>
          </a>

          {items.length > 0 && (
            <>
              <nav className="ws-nav" aria-label="Main">
                {items.map((item, i) =>
                  item.children.length > 0 ? (
                    <details key={i}>
                      <summary>{item.label}</summary>
                      <div>
                        {item.href && item.href !== "#" && <NavLink item={item} />}
                        {item.children.map((child, j) => (
                          <NavLink key={j} item={child} />
                        ))}
                      </div>
                    </details>
                  ) : (
                    <NavLink key={i} item={item} />
                  ),
                )}
              </nav>

              {/* Small screens, and the "minimal" header on any screen. */}
              <details className="ws-menu">
                <summary>Menu</summary>
                <nav className="ws-menu-panel" aria-label="Main">
                  {items.map((item, i) => (
                    <div key={i}>
                      <NavLink item={item} />
                      {item.children.map((child, j) => (
                        <NavLink key={j} item={child} className="ws-menu-child" />
                      ))}
                    </div>
                  ))}
                </nav>
              </details>
            </>
          )}
        </div>
      </header>
    </>
  );
}

export function SiteFooter({ site }: { site: PublicSite }) {
  const c = site.contact;
  const social = SOCIAL_NETWORKS.filter((n) => site.social[n]);
  const year = new Intl.DateTimeFormat("en-GB", { year: "numeric", timeZone: site.time_zone || "UTC" }).format(new Date());
  return (
    <footer className="ws-footer">
      <div className="ws-footer-inner">
        <div>
          <p style={{ fontFamily: "var(--ws-font-heading)", fontWeight: 700, fontSize: "1.125rem" }}>{site.name}</p>
          {site.tagline && <p className="ws-muted">{site.tagline}</p>}
          {site.footer_text && <p style={{ marginTop: "0.75rem", whiteSpace: "pre-line" }}>{site.footer_text}</p>}
        </div>

        {site.footer_nav.length > 0 && (
          <nav aria-label="Footer">
            <h2>Links</h2>
            <ul>
              {site.footer_nav.map((item, i) => (
                <li key={i}>
                  <NavLink item={item} />
                </li>
              ))}
            </ul>
          </nav>
        )}

        {(c.address || c.phone || c.email || social.length > 0) && (
          <div>
            <h2>Contact</h2>
            <ul>
              {c.address && <li style={{ whiteSpace: "pre-line" }}>{c.address}</li>}
              {c.phone && (
                <li>
                  <a href={`tel:${c.phone.replace(/[^\d+]/g, "")}`}>{c.phone}</a>
                </li>
              )}
              {c.email && (
                <li>
                  <a href={`mailto:${c.email}`}>{c.email}</a>
                </li>
              )}
              {social.length > 0 && (
                <li className="ws-social" style={{ marginTop: "0.375rem" }}>
                  {social.map((n) => (
                    <a key={n} href={site.social[n]} target="_blank" rel="noopener noreferrer">
                      {SOCIAL_LABELS[n]}
                    </a>
                  ))}
                </li>
              )}
            </ul>
          </div>
        )}
      </div>
      <div className="ws-footer-base">
        © {year} {site.name}
      </div>
    </footer>
  );
}
