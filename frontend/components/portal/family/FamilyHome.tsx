"use client";

/**
 * The portal's home: one card per child (a student sees only themselves),
 * then the latest announcements.
 */

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Pin } from "lucide-react";

import { useSettings } from "@/context/settings-context";
import { fetchMyAnnouncements, type Child } from "@/lib/portal";
import { PRODUCT_NAME } from "@/lib/product";
import { queryKeys } from "@/lib/query-keys";
import { RichTextView } from "@/components/shared/RichTextView";

import { usePortalMe } from "./PortalShell";
import { StudentPhoto } from "@/components/school/StudentPhoto";

function ChildCard({ child }: { child: Child }) {
  const detail = [child.class_name, child.academic_year].filter(Boolean).join(" · ");
  return (
    <Link
      href={`/portal/students/${child.id}`}
      className="flex items-center gap-3 rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40 hover:bg-primary/5"
    >
      {child.photo_version ? (
        <StudentPhoto
          studentId={child.id}
          name={child.name}
          version={child.photo_version}
          source="portal"
          className="size-10"
        />
      ) : (
        <span
          aria-hidden="true"
          className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary/10 text-sm font-semibold text-primary"
        >
          {child.first_name.slice(0, 1).toUpperCase()}
        </span>
      )}
      <span className="min-w-0 flex-1">
        <span className="block truncate font-medium text-foreground" title={child.name}>
          {child.name}
        </span>
        <span className="block truncate text-[13px] text-muted-foreground">
          {detail || "Not in a class this year"} · {child.student_number}
        </span>
      </span>
      <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
    </Link>
  );
}

export function LatestAnnouncements({ size = 3 }: { size?: number }) {
  const { formatDate } = useSettings();
  const params = { page: 1, size };
  const { data } = useQuery({
    queryKey: queryKeys.portal.family.announcements(params),
    queryFn: () => fetchMyAnnouncements(params),
  });
  const rows = data?.items ?? [];

  return (
    <section aria-labelledby="latest-news" className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h2 id="latest-news" className="text-[15px] font-semibold text-foreground">
          Announcements
        </h2>
        {(data?.total ?? 0) > rows.length && (
          <Link href="/portal/announcements" className="text-[13px] text-primary hover:underline">
            See all
          </Link>
        )}
      </div>
      {data === undefined ? (
        <p className="text-sm text-muted-foreground">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No announcements from the school yet.</p>
      ) : (
        <ul className="space-y-2">
          {rows.map((a) => (
            <li key={a.id}>
              <Link
                href={`/portal/announcements/${a.id}`}
                className="block rounded-xl border border-border bg-card p-4 hover:border-primary/40"
              >
                <span className="flex items-center gap-1.5">
                  {a.pinned && <Pin className="size-3.5 shrink-0 text-primary" aria-label="Pinned" />}
                  <span className="truncate font-medium text-foreground">{a.title}</span>
                </span>
                {a.published_at && (
                  <span className="mt-0.5 block text-xs text-muted-foreground">{formatDate(a.published_at)}</span>
                )}
                <RichTextView html={a.body} className="mt-2 line-clamp-3 text-[13px] text-muted-foreground" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function FamilyHome() {
  const { data: me } = usePortalMe();
  if (!me) return null;

  const greeting = me.name ? `Hello, ${me.name.split(" ")[0]}` : "Hello";

  if (me.children.length === 0) {
    return (
      <div className="space-y-3">
        <h1 className="text-xl font-semibold text-foreground">{greeting}</h1>
        <p className="text-sm text-muted-foreground">
          {me.kind === "staff"
            ? `No children at ${me.school} are linked to your sign-in. The school office can link you as a guardian.`
            : "No student is linked to this account at the moment. Please contact the school office."}
        </p>
        {me.kind === "staff" && (
          <Link href="/apps" className="text-sm text-primary hover:underline">
            Back to {PRODUCT_NAME}
          </Link>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-foreground">{greeting}</h1>
        <p className="text-sm text-muted-foreground">
          {me.kind === "student" ? "Your school record at a glance." : "Choose a child to see their school record."}
        </p>
      </div>
      <section aria-label={me.kind === "student" ? "You" : "Your children"} className="grid gap-2 sm:grid-cols-2">
        {me.children.map((child) => (
          <ChildCard key={child.id} child={child} />
        ))}
      </section>
      <LatestAnnouncements />
    </div>
  );
}
