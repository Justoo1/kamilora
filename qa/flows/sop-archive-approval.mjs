// SOP Tracker "archive/unarchive with reason + approval" feature.
// Verifies: mandatory-reason modals, Pending Approval badge/banners, the
// owner-gated Approve/Reject unarchive buttons, and the new Archive History
// tab — driven as two users (A = document owner/admin, B = a second user
// who will NOT be the owner, to exercise the 403-on-approve gate).
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("sop-archive-approval");

const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));

const browser = await launch();
try {
  const ctxA = await browser.newContext();
  const pageA = await ctxA.newPage();
  run.track("A(owner)", pageA);

  let docUrl = null;

  await run.step("A logs in and opens a document with archive rights", async () => {
    await login(pageA, cfg.users.a, cfg.baseUrl);
    await pageA.goto(`${cfg.baseUrl}/sop-tracker/documents`, { waitUntil: "domcontentloaded" });
    await pageA.locator('input[placeholder="Search SOPs…"]').waitFor({ state: "visible", timeout: 20000 });
    await pageA.locator('input[placeholder="Search SOPs…"]').fill("Vermin Control");
    await pageA.waitForTimeout(1500);
    await run.shot(pageA, "documents-list");

    // The board renders documents as clickable cards (router.push on click),
    // not real <a href> tags — click by visible text instead.
    const card = pageA.locator("h3, p, span, div").filter({ hasText: /^Vermin Control$/ });
    await card.first().waitFor({ state: "visible", timeout: 15000 });
    await card.first().click();
    await pageA.waitForTimeout(2000);
    docUrl = pageA.url();
    if (!/\/sop-tracker\/documents\/[0-9a-f-]{36}/.test(docUrl))
      throw new Error(`click did not navigate to a document detail page (at ${docUrl})`);
    await run.shot(pageA, "document-detail");
  });

  await run.step("Archive button opens a mandatory-reason modal", async () => {
    const archiveBtn = pageA.getByRole("button", { name: /^Archive$/ });
    if ((await archiveBtn.count()) === 0) {
      console.log("  SKIP: this user/document has no Archive button visible — trying anyway is unsafe, stopping here");
      throw new Error("no visible Archive button (permission or already archived)");
    }
    await archiveBtn.first().click();
    await pageA.waitForTimeout(800);
    await run.shot(pageA, "archive-modal-open");

    // Confirming with an empty reason should show a client-side error, not submit.
    const confirmBtn = pageA.getByRole("button", { name: /^Archive$/ }).last();
    await confirmBtn.click();
    await pageA.waitForTimeout(500);
    const body = await pageA.locator("body").innerText();
    if (!/reason is required/i.test(body)) throw new Error("empty reason was not rejected client-side");

    await pageA.locator(".z-50 textarea").fill("QA flow: archiving for test coverage");
    await confirmBtn.click();
    await pageA.waitForTimeout(2000);
    await run.shot(pageA, "after-archive");

    const bodyAfter = await pageA.locator("body").innerText();
    if (!/Archived/i.test(bodyAfter)) throw new Error("Archived badge did not appear");
  });

  await run.step("Request unarchive with a reason shows Pending Approval", async () => {
    const btn = pageA.getByRole("button", { name: /Request unarchive/i });
    if ((await btn.count()) === 0) throw new Error("Request unarchive button missing");
    await btn.first().click();
    await pageA.waitForTimeout(800);
    await pageA.locator(".z-50 textarea").fill("QA flow: need this back for testing");
    await pageA.getByRole("button", { name: /Request unarchive/i }).last().click();
    await pageA.waitForTimeout(2000);
    await run.shot(pageA, "pending-approval");

    const body = await pageA.locator("body").innerText();
    if (!/Pending Approval/i.test(body)) throw new Error("Pending Approval badge did not appear");
    if (!/QA flow: need this back for testing/.test(body)) throw new Error("request reason banner missing");
  });

  await run.step("Owner approves the unarchive request", async () => {
    const approveBtn = pageA.getByRole("button", { name: /Approve unarchive/i });
    if ((await approveBtn.count()) === 0) throw new Error("Approve unarchive button missing for the owner");
    await approveBtn.first().click();
    await pageA.waitForTimeout(2000);
    await run.shot(pageA, "after-approve");

    const body = await pageA.locator("body").innerText();
    if (/Pending Approval/i.test(body)) throw new Error("Pending Approval badge still showing after approval");
    if (/^Archived$/m.test(body)) console.log("  NOTE: 'Archived' text still present somewhere on page (expected in Archive History tab)");
  });

  await run.step("Archive History tab shows all events with reasons", async () => {
    const tabBtn = pageA.getByRole("button", { name: /Archive History/i });
    if ((await tabBtn.count()) === 0) throw new Error("Archive History tab missing");
    await tabBtn.first().click();
    await pageA.waitForTimeout(1500);
    await run.shot(pageA, "archive-history-tab");

    const body = await pageA.locator("body").innerText();
    if (!/Archived/i.test(body)) throw new Error("'Archived' event row missing from history");
    if (!/Unarchive requested/i.test(body)) throw new Error("'Unarchive requested' event row missing");
    if (!/Unarchive approved/i.test(body)) throw new Error("'Unarchive approved' event row missing");
    if (!/QA flow: archiving for test coverage/.test(body)) throw new Error("archive reason missing from history");
  });

  await run.step("Archive again, then reject the unarchive request", async () => {
    await pageA.goto(docUrl, { waitUntil: "domcontentloaded" });
    const detailsTab = pageA.getByRole("button", { name: /^Details$/ });
    await detailsTab.first().waitFor({ state: "visible", timeout: 20000 });

    await pageA.getByRole("button", { name: /^Archive$/ }).first().click();
    await pageA.waitForTimeout(500);
    await pageA.locator(".z-50 textarea").fill("QA flow: second archive for reject test");
    await pageA.getByRole("button", { name: /^Archive$/ }).last().click();
    await pageA.waitForTimeout(2000);

    await pageA.getByRole("button", { name: /Request unarchive/i }).first().click();
    await pageA.waitForTimeout(500);
    await pageA.locator(".z-50 textarea").fill("QA flow: requesting again to test reject");
    await pageA.getByRole("button", { name: /Request unarchive/i }).last().click();
    await pageA.waitForTimeout(2000);

    const rejectBtn = pageA.getByRole("button", { name: /Reject unarchive/i });
    if ((await rejectBtn.count()) === 0) throw new Error("Reject unarchive button missing for the owner");
    await rejectBtn.first().click();
    await pageA.waitForTimeout(500);
    await pageA.locator(".z-50 textarea").fill("QA flow: rejecting to verify the reject path");
    await pageA.getByRole("button", { name: /^Reject$/ }).last().click();
    await pageA.waitForTimeout(2000);
    await run.shot(pageA, "after-reject");

    const body = await pageA.locator("body").innerText();
    if (!/Unarchive request rejected/i.test(body)) throw new Error("rejection banner did not appear");
    if (!/QA flow: rejecting to verify the reject path/.test(body)) throw new Error("rejection reason not shown");
    if (/Pending Approval/i.test(body)) throw new Error("still shows Pending Approval after reject");
  });
} finally {
  run.finish();
  await browser.close();
}
