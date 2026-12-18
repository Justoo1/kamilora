/**
 * /apply/status?ref=…&token=… on a school's public site: where one
 * application stands, for whoever holds the link the school emailed. The
 * address carries a secret, so the page is kept out of search engines and
 * sends no referrer to anywhere it links.
 */

import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { StatusNotFound, StatusView } from "@/components/admissions/public/StatusView";
import { readApplicationStatus } from "@/lib/admissions-server";
import { cleanHost, readSite, siteOrigin } from "@/lib/website-server";

export const dynamic = "force-dynamic";

type Params = Promise<{ host: string }>;
type Search = Promise<Record<string, string | string[] | undefined>>;

export const metadata: Metadata = {
  title: "Your application",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

const one = (value: string | string[] | undefined): string => ((Array.isArray(value) ? value[0] : value) ?? "").trim();

export default async function ApplicationStatusPage({ params, searchParams }: { params: Params; searchParams: Search }) {
  const host = cleanHost((await params).host);
  if (!host) notFound();
  const { data: site } = await readSite(host);
  // The layout has already answered for a missing site or one being updated.
  if (!site || site.maintenance) return null;

  const search = await searchParams;
  const reference = one(search.ref);
  const token = one(search.token);
  const payment = one(search.payment).slice(0, 40);

  // One address per site: any other hostname goes to the primary one, link and all.
  if (site.primary_host && site.primary_host !== host) {
    const query = new URLSearchParams();
    if (reference) query.set("ref", reference);
    if (token) query.set("token", token);
    if (payment) query.set("payment", payment);
    const tail = query.toString();
    redirect(`${await siteOrigin(site.primary_host)}/apply/status${tail ? `?${tail}` : ""}`);
  }

  if (!reference || !token) return <StatusNotFound />;
  const { status: code, data: status } = await readApplicationStatus(host, reference, token, payment || undefined);
  // A wrong reference and a wrong secret get the same answer (the backend's 404
  // is the same for both); anything else is the backend not answering.
  if (!status) return <StatusNotFound unavailable={code !== 404 && code !== 422} />;
  return <StatusView status={status} token={token} />;
}
