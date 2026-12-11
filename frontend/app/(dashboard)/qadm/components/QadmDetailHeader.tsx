"use client";

import Link from "next/link";
import { Fragment, type ReactNode } from "react";

export interface QadmCrumb {
  label: string;
  href?: string;
}

/**
 * The header every QADM record page shares.
 *
 * The old headers were one `justify-between` row, so at 375 px the action
 * buttons pushed the record number off-screen (QADM-BUG-19, CB-11/CB-30).
 * Here the title truncates (full text in its tooltip) and the actions wrap
 * onto their own line. The breadcrumb names the parent record, not just the
 * module (QADM-BUG-23): QADM / Audits / AUD-00012 / Finding F3.
 *
 * `pager` (a RecordPager) sits last, pinned to the right edge, so stepping to
 * a record with different action buttons never moves the arrows.
 */
export function QadmDetailHeader({
  crumbs,
  title,
  badges,
  actions,
  pager,
}: {
  crumbs: QadmCrumb[];
  title: string;
  badges?: ReactNode;
  actions?: ReactNode;
  pager?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-3.5 border-b border-border bg-card/50 shrink-0">
      <div className="min-w-0 flex-1 basis-60">
        <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1 text-[11px] text-muted-foreground">
          {crumbs.map((c, i) => (
            <Fragment key={`${c.label}-${i}`}>
              {i > 0 && <span aria-hidden="true">/</span>}
              {c.href ? (
                <Link href={c.href} className="truncate hover:underline" title={c.label}>
                  {c.label}
                </Link>
              ) : (
                <span className="truncate" title={c.label}>
                  {c.label}
                </span>
              )}
            </Fragment>
          ))}
        </nav>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <h1
            className="min-w-0 max-w-full truncate text-base font-semibold text-foreground leading-tight"
            title={title}
          >
            {title}
          </h1>
          {badges}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      {/* RecordPager renders nothing unless opened from a list; empty:hidden drops its gap. */}
      {pager && <div className="ml-auto shrink-0 empty:hidden">{pager}</div>}
    </div>
  );
}
