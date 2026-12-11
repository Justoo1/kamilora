import Link from "next/link";
import { Fragment } from "react";

export interface Crumb {
  label: string;
  href?: string;
}

/**
 * Page header matching the design's `.page-head`: small breadcrumb, large bold
 * title, optional subtitle, and right-aligned actions. Title can be a string or
 * rich node (e.g. a monospace account code + name).
 */
export function AccountingPageHeader({
  crumb,
  title,
  subtitle,
  actions,
}: {
  crumb?: Crumb[];
  title: React.ReactNode;
  subtitle?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-5">
      <div className="min-w-0">
        {crumb && crumb.length > 0 && (
          <nav className="mb-1.5 flex min-w-0 items-center gap-2 text-xs text-muted-foreground">
            {crumb.map((c, i) => (
              <Fragment key={i}>
                {i > 0 && <span className="shrink-0 opacity-40">/</span>}
                {c.href && i < crumb.length - 1 ? (
                  <Link href={c.href} className="shrink-0 hover:text-primary transition-colors">
                    {c.label}
                  </Link>
                ) : i === crumb.length - 1 ? (
                  // The record's own name: truncates rather than pushing into the actions (CB-30).
                  <span className="truncate text-foreground/70" title={c.label}>{c.label}</span>
                ) : (
                  <span className="shrink-0">{c.label}</span>
                )}
              </Fragment>
            ))}
          </nav>
        )}
        <h1 className="text-2xl font-bold tracking-tight text-foreground">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted-foreground">{subtitle}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}
