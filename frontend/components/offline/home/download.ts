/** Download the bundles and say what happened, for the Offline home. */

import { formErrorFrom } from "@/lib/api-errors";
import { downloadBundles, isConnectionError } from "@/lib/offline/sync";
import { appendLog } from "@/lib/offline/store";
import type { OfflineScope } from "@/lib/offline/types";
import { downloadText, SCOPE_LABELS, type HomeReport } from "./format";

const FALLBACK = "Couldn't download. Please try again.";

/** Why a download failed, in words. */
export function downloadErrorText(err: unknown): string {
  if (isConnectionError(err)) return "Couldn't reach the server. Check the connection and try again.";
  return formErrorFrom(err, FALLBACK) ?? FALLBACK;
}

/** Download `scope`, note it in the sync log, and report it. Throws on failure. */
export async function downloadAndReport(scope: OfflineScope): Promise<HomeReport> {
  const result = await downloadBundles(scope);
  const { text, details } = downloadText(result);
  // The log is a record for the person; a failure to write it loses nothing.
  await appendLog([
    { at: new Date().toISOString(), kind: "download", title: `Download: ${SCOPE_LABELS[scope]}`, text, details },
  ]).catch(() => {});
  return { tone: details.length ? "warning" : "success", text, details };
}
