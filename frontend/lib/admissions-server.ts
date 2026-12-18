/**
 * How the public site's application pages read their data: on the server,
 * straight from the backend, saying which hostname the visitor asked for.
 * Never cached: whether applications are open, and where one stands, must be
 * what is true now.
 */

import type { PublicInfo, PublicStatus } from "@/lib/admissions";
import type { Answer } from "@/lib/website-server";

const BACKEND = (process.env.BACKEND_URL ?? "http://backend:8000").replace(/\/$/, "");

async function read<T>(host: string, path: string): Promise<Answer<T>> {
  try {
    const res = await fetch(`${BACKEND}/admissions/public${path}`, {
      headers: { "X-Site-Host": host, Accept: "application/json" },
      cache: "no-store",
    });
    if (!res.ok) return { status: res.status, data: null };
    return { status: res.status, data: (await res.json()) as T };
  } catch {
    return { status: 502, data: null };
  }
}

/** What the application form needs: open or not, the levels, the documents, the token. */
export function readApplyInfo(host: string) {
  return read<PublicInfo>(host, "/info");
}

/**
 * Where one application stands, for whoever holds its reference and secret.
 * `payment`: the online payment the family is coming back from, which the
 * backend checks with the gateway before answering.
 */
export function readApplicationStatus(host: string, reference: string, token: string, payment?: string) {
  const params = new URLSearchParams({ ref: reference, token });
  if (payment) params.set("payment", payment);
  const query = params.toString();
  return read<PublicStatus>(host, `/status?${query}`);
}
