// Scratch flow: verify Synapse online/offline presence indicators end-to-end
// with two real logged-in browser sessions (A and B).
import { QARun, launch, loadConfig, login, navSidebar } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("synapse-presence");

const browser = await launch();
try {
  const ctxA = await browser.newContext();
  const ctxB = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();
  run.track("A", pageA);
  run.track("B", pageB);

  await run.step("A logs in and opens Direct Messages", async () => {
    await login(pageA, cfg.users.a, cfg.baseUrl);
    await pageA.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await pageA.waitForTimeout(1500);
    await navSidebar(pageA, "Direct Messages");
    await pageA.waitForTimeout(1000);
  });

  await run.step("A opens New DM picker and finds B offline", async () => {
    await pageA.getByRole("button", { name: "New", exact: true }).first().click();
    await pageA.waitForTimeout(800);
    await pageA
      .getByPlaceholder("Search people…")
      .fill(cfg.users.b.email.split("@")[0]);
    await pageA.waitForTimeout(1500);
    await run.shot(pageA, "picker-B-offline");
    // B has not logged in yet, so B's dot (if present at all) must be gray, not green.
    const hasGreenDot = await pageA
      .locator(".bg-emerald-500")
      .count();
    if (hasGreenDot !== 0) {
      throw new Error(
        `expected no green (online) dot before B logs in, found ${hasGreenDot}`,
      );
    }
    // close the picker so it isn't a stale snapshot for the next check
    await pageA.keyboard.press("Escape").catch(() => {});
  });

  await run.step("B logs in (goes online)", async () => {
    await login(pageB, cfg.users.b, cfg.baseUrl);
    await pageB.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await pageB.waitForTimeout(2000);
  });

  await run.step("A sees B come online live via SSE (no reload)", async () => {
    await pageA.getByRole("button", { name: "New", exact: true }).first().click();
    await pageA.waitForTimeout(800);
    await pageA
      .getByPlaceholder("Search people…")
      .fill(cfg.users.b.email.split("@")[0]);
    await pageA.waitForTimeout(2500);
    await run.shot(pageA, "picker-B-online");
    const greenDot = pageA.locator(".bg-emerald-500");
    if ((await greenDot.count()) === 0) {
      throw new Error("B did not show as online after logging in");
    }
    await pageA.keyboard.press("Escape").catch(() => {});
  });

  await run.step("B logs out (goes offline); A sees it flip live", async () => {
    // Use the logout affordance in the top-right of the header.
    await pageB.locator('button[aria-label="Log out"], button:has-text("Log out")').first().click().catch(async () => {
      // Fallback: some layouts expose logout via an icon-only button near the avatar.
      await pageB.locator("header button").last().click();
    });
    await pageB.waitForTimeout(2000);

    await pageA.getByRole("button", { name: "New", exact: true }).first().click();
    await pageA.waitForTimeout(800);
    await pageA
      .getByPlaceholder("Search people…")
      .fill(cfg.users.b.email.split("@")[0]);
    await pageA.waitForTimeout(2500);
    await run.shot(pageA, "picker-B-offline-again");
    const greenDot = pageA.locator(".bg-emerald-500");
    if ((await greenDot.count()) !== 0) {
      throw new Error("B still shows online after logging out");
    }
  });
} finally {
  run.finish();
  await browser.close();
}
