// Resilience regression — a transient 429 on /auth/refresh-token must NOT log the
// user out. Reproduces BUG-3 from the 2026-06-04 report and proves the fix.
// Run:  WAIT=30 qa/run.sh _authretry
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("authretry");

const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));

const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  run.track("A", page);

  await run.step("real login (sets a valid refresh cookie)", async () => {
    await login(page, cfg.users.a, cfg.baseUrl);
    await page.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
  });

  await run.step("transient 429 on refresh does NOT log out", async () => {
    let hits = 0;
    await ctx.route("**/auth/refresh-token", async (route) => {
      hits++;
      if (hits === 1)
        return route.fulfill({
          status: 429,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Too Many Requests" }),
        });
      return route.continue();
    });
    await page.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(6000); // allow retry+backoff
    await run.shot(page, "after-429-reload");
    if (/\/login/.test(page.url()))
      throw new Error("regression: transient 429 logged the user out");
    if (!/Inbox|Direct Messages|Channels/.test(await page.locator("body").innerText()))
      throw new Error("synapse did not render after retry");
  });
} finally {
  run.finish();
  await browser.close();
}
