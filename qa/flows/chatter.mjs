// Chatter E2E — record discussion thread + automatic field tracking on the
// Employee detail page (the reference embed). Verifies the widget renders, a
// comment posts, the @mention picker opens, and the field-tracking timeline shows.
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("chatter");
const EMP = cfg.fixtures?.employeeId;
if (!EMP || EMP.startsWith("REPLACE")) {
  console.error("set fixtures.employeeId in qa/config.local.json");
  process.exit(1);
}

const wait = Number(process.env.WAIT || 0);
if (wait) {
  console.log(`waiting ${wait}s for rate-limit window…`);
  await new Promise((r) => setTimeout(r, wait * 1000));
}

const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  run.track("A", page);

  await run.step("Admin logs in", async () => {
    await login(page, cfg.users.a, cfg.baseUrl);
  });

  await run.step("Open Employee detail → Chatter widget renders", async () => {
    await page.goto(`${cfg.baseUrl}/hr/employees/${EMP}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(4000);
    await run.shot(page, "employee-detail");
    if (/\/login/.test(page.url())) throw new Error("bounced to /login (rate-limited?)");
    const body = await page.locator("body").innerText();
    if (!(/Activity/.test(body) && /Follow/.test(body)))
      throw new Error("Chatter widget not visible on employee page");
  });

  await run.step("Post a Chatter comment", async () => {
    await page.getByPlaceholder(/Write a comment/).fill("QA: Chatter verified on Employee.");
    await page.getByRole("button", { name: "Send" }).last().click();
    await page.waitForTimeout(1800);
    await run.shot(page, "chatter-comment");
    if (!(await page.locator("body").innerText()).includes("QA: Chatter verified"))
      throw new Error("comment did not appear in thread");
  });

  await run.step("@mention picker opens", async () => {
    const btn = page.getByRole("button", { name: /Mention/ });
    if (await btn.count()) {
      await btn.click();
      await page.waitForTimeout(1000);
      await run.shot(page, "mention-picker");
    } else {
      throw new Error("mention button not found");
    }
  });

  await run.step("Field-tracking timeline is present (if record has history)", async () => {
    // tracking entries render as "Field: old → new"; informational, not a hard fail
    const body = await page.locator("body").innerText();
    await run.shot(page, "chatter-thread");
    if (/updated (a field|fields)/i.test(body)) {
      console.log("  (tracking entries visible)");
    } else {
      console.log("  (no tracking history yet on this record — change a tracked field to generate one)");
    }
  });
} finally {
  run.finish();
  await browser.close();
}
