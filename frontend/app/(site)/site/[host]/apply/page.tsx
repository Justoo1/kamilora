/**
 * /apply on a school's public site: the application form, or why
 * applications are not being taken. Read fresh on every visit, since whether
 * the form is open must be what is true now.
 */

import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { ApplyForm } from "@/components/admissions/public/ApplyForm";
import { readApplyInfo } from "@/lib/admissions-server";
import { cleanHost, readSite, siteOrigin } from "@/lib/website-server";

export const dynamic = "force-dynamic";

type Params = Promise<{ host: string }>;

export const metadata: Metadata = {
  title: "Apply",
  alternates: { canonical: "/apply" },
};

/** Today on the school's own calendar, as YYYY-MM-DD. */
function todayIn(timeZone: string): string {
  const format = (zone: string) =>
    new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
  try {
    return format(timeZone);
  } catch {
    return format("UTC");
  }
}

export default async function ApplyPage({ params }: { params: Params }) {
  const host = cleanHost((await params).host);
  if (!host) notFound();
  const { data: site } = await readSite(host);
  // The layout has already answered for a missing site or one being updated.
  if (!site || site.maintenance) return null;

  // One address per site: any other hostname goes to the primary one.
  if (site.primary_host && site.primary_host !== host) {
    redirect(`${await siteOrigin(site.primary_host)}/apply`);
  }

  const { data: info } = await readApplyInfo(host);
  if (!info) notFound();

  return (
    <>
      <div className="ws-page-head">
        <div className="ws-inner" style={{ maxWidth: "44rem", margin: "0 auto" }}>
          <h1 className="ws-h1">Apply to {info.school}</h1>
          {info.intake && (
            <p className="ws-lead" style={{ marginTop: "0.75rem" }}>
              {info.intake}
            </p>
          )}
        </div>
      </div>
      <section className="ws-section" data-bg="none" data-width="narrow" data-spacing="normal">
        <div className="ws-inner">
          <ApplyForm info={info} today={todayIn(site.time_zone)} />
        </div>
      </section>
    </>
  );
}
