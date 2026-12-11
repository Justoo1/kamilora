// TEMPLATE — copy to qa/flows/<your-app>.mjs and adapt.
//
// A flow drives the live app as a real user and asserts observable behaviour.
// Think like a user, not like a unit test: log in, click through the real
// screens, and assert what a person would see. Capture a screenshot at every
// meaningful state — those are your "proofs" for the findings report.
//
// Run with:  qa/run.sh <your-app>      (WAIT=30 qa/run.sh <your-app> to cool down)
import { QARun, launch, loadConfig, login, navSidebar } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("YOUR_APP"); // ← name; report → qa/reports/run-YOUR_APP.md

const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  run.track("user", page); // captures pageerror + console.error → report

  await run.step("logs in", async () => {
    await login(page, cfg.users.a, cfg.baseUrl);
    await page.goto(`${cfg.baseUrl}/YOUR_APP`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    await run.shot(page, "landing");
  });

  await run.step("does the core thing and it works", async () => {
    // await navSidebar(page, "Some Section");
    // await page.getByRole("button", { name: "Create" }).click();
    // ...assert what the user should now see...
    await run.shot(page, "after-action");
    const body = await page.locator("body").innerText();
    if (!body.includes("EXPECTED TEXT")) throw new Error("expected outcome not visible");
  });

  // Adversarial steps a QA would try (negatives are bugs-in-waiting):
  //  - empty/invalid input is rejected with a clear message (not a 500/blank page)
  //  - a non-owner / wrong-role user is blocked (403), not silently allowed
  //  - another tenant's record is unreachable (404), never leaked
  //  - delete/edit of someone else's item is refused
  //  - the empty state renders (no items) instead of a crash
} finally {
  run.finish();
  await browser.close();
}
