/**
 * The Print button opened a tab stuck on about:blank.
 *
 * `window.open(url, target, "noopener")` returns **null** in browsers —
 * severing the opener relationship is the whole point of the feature, and the
 * return value goes with it. The handler pre-opens a tab synchronously (so the
 * pop-up blocker sees a user gesture) and navigates it once the PDF blob
 * arrives, which needs that handle. With "noopener" the tab opened, the handle
 * was null, nothing ever navigated it, and the post-await fallback was itself
 * pop-up-blocked.
 *
 * This asserts on the source rather than the runtime. jsdom does not model
 * window.open faithfully — it returns `undefined` for the noopener form and
 * hands back a stub for the plain one — so exercising it here would test jsdom
 * rather than the browser behaviour that actually broke. The single argument
 * IS the bug, so guarding the argument is the honest check.
 */

import { readFileSync } from "fs";
import { join } from "path";

const SOURCE = join(
  process.cwd(),
  "app/(dashboard)/environmental/components/MonitoringContent.tsx",
);

describe("MonitoringContent print handler", () => {
  const src = readFileSync(SOURCE, "utf8");

  it("pre-opens the tab WITHOUT noopener, so it gets a usable handle", () => {
    const preOpen = src.match(/const tab = window\.open\([^)]*\)/);
    expect(preOpen).not.toBeNull();
    expect(preOpen![0]).not.toContain("noopener");
  });

  it("actually navigates that handle once the blob arrives", () => {
    // Obtaining the handle is useless on its own — the original bug left a tab
    // open on about:blank precisely because nothing navigated it.
    expect(src).toContain("tab.location.href");
  });

  it("opens the tab before the await, not after", () => {
    // A window.open that happens after an await is no longer attributable to
    // the click, and pop-up blockers swallow it.
    const openIndex = src.indexOf("const tab = window.open");
    const awaitIndex = src.indexOf("await fetchReadingsPdf");
    expect(openIndex).toBeGreaterThan(-1);
    expect(awaitIndex).toBeGreaterThan(-1);
    expect(openIndex).toBeLessThan(awaitIndex);
  });

  it("falls back to a download when the pop-up is blocked outright", () => {
    // Otherwise a blocked pop-up means the click produces nothing at all.
    expect(src).toContain("downloadBlob(blob");
  });
});
