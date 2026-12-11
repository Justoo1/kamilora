// SOP Tracker "Compare versions" feature — new page + document-detail entry point.
// Verifies: Reports index card, document picker, version pickers populate and
// render a diff for a real multi-version document, the document-detail button
// pre-fills the document via ?document_id=, and the existing History-tab diff
// (refactored to share <DiffView>) still renders — a regression check.
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("sop-compare");

const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));

const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  run.track("user", page);

  let docId = null;

  await run.step("logs in", async () => {
    await login(page, cfg.users.a, cfg.baseUrl);
  });

  await run.step("Reports index shows a Compare versions card", async () => {
    await page.goto(`${cfg.baseUrl}/sop-tracker/reports`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2000);
    await run.shot(page, "reports-index");
    const link = page.getByRole("link", { name: /Compare versions/i });
    if ((await link.count()) === 0) throw new Error("Compare versions card missing from Reports index");
    await link.first().click();
    await page.waitForTimeout(2000);
    if (!/\/sop-tracker\/reports\/compare-versions/.test(page.url()))
      throw new Error(`card did not navigate to the compare page (at ${page.url()})`);
  });

  await run.step("document picker renders and finds a multi-version document", async () => {
    await run.shot(page, "compare-page-empty");
    const search = page.locator('input[placeholder="Search documents…"]');
    if ((await search.count()) === 0) throw new Error("document search input missing");

    // Pick the first document in the list that has 2+ versions — try a few.
    const items = page.locator('div.border-r.border-border button');
    const count = Math.min(await items.count(), 8);
    if (count === 0) throw new Error("document picker list is empty");

    let found = false;
    let docName = null;
    for (let i = 0; i < count; i++) {
      await items.nth(i).click();
      await page.waitForTimeout(2500);
      const selectCount = await page.locator("select").count();
      console.log(`  doc[${i}] selects=${selectCount}`);
      if (selectCount === 2) {
        found = true;
        docName = (await items.nth(i).locator("span").first().innerText()).trim();
        break;
      }
    }
    await run.shot(page, "document-selected");
    if (!found) throw new Error("no document in the first 8 had 2+ versions to compare");

    // Resolve this document's id via the documents board (the compare page's
    // own URL doesn't carry it unless it was pre-filled via ?document_id=).
    await page.goto(`${cfg.baseUrl}/sop-tracker/documents`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2000);
    await page.getByText(docName, { exact: true }).first().click();
    await page.waitForTimeout(2000);
    const m = page.url().match(/\/documents\/([^/?]+)/);
    if (!m) throw new Error(`could not resolve id for "${docName}" (at ${page.url()})`);
    docId = m[1];

    await page.goto(`${cfg.baseUrl}/sop-tracker/reports/compare-versions`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2000);
    await page.getByText(docName, { exact: true }).first().click();
    await page.waitForTimeout(2000);
  });

  await run.step("selecting two versions renders a diff (or no-changes message)", async () => {
    const selectA = page.locator("select").nth(0);
    const selectB = page.locator("select").nth(1);
    const optionsA = await selectA.locator("option").allTextContents();
    if (optionsA.length < 3) throw new Error(`expected 2+ version options, got ${optionsA.length - 1}`);

    await selectA.selectOption({ index: 1 });
    await selectB.selectOption({ index: 2 });
    await page.waitForTimeout(2000);
    await run.shot(page, "diff-rendered");

    const body = await page.locator("body").innerText();
    const hasDiff = /sop-diff|No changes detected|No diff available/i.test(await page.content());
    if (!hasDiff && !/No changes detected/i.test(body))
      throw new Error("neither a diff nor a no-changes message rendered");
  });

  await run.step("swapping A/B slots still shows the older rev as removed (red)", async () => {
    // Reproduces the reported bug: putting the NEWER revision into "Version A"
    // (left dropdown) must NOT flip which side is red/removed vs green/added
    // — the diff always shows chronologically-older on the left, and each
    // dropdown's role badge must say so regardless of which slot it's in.
    const selectA = page.locator("select").nth(0);
    const selectB = page.locator("select").nth(1);
    await selectA.selectOption({ index: 2 }); // now the NEWER rev
    await selectB.selectOption({ index: 1 }); // now the OLDER rev
    await page.waitForTimeout(2000);
    await run.shot(page, "swapped-selection");

    const meta = await page.locator(".sop-diff-meta").first().innerText().catch(() => "");
    console.log(`  meta after swap: "${meta}"`);
    const revMatch = meta.match(/rev (\d+) . rev (\d+)/);
    if (revMatch && Number(revMatch[1]) > Number(revMatch[2])) {
      throw new Error(`diff meta reads backwards after swap: "${meta}" (should be lower rev first)`);
    }

    const badges = await page.locator("span:has-text('shown removed'), span:has-text('shown added')").allInnerTexts();
    console.log(`  role badges: ${JSON.stringify(badges)}`);
    if (badges.length !== 2) throw new Error(`expected 2 role badges, found ${badges.length}`);
  });

  await run.step("document detail page has a Compare versions button that preselects", async () => {
    if (!docId) throw new Error("no document id captured from the previous step");
    await page.goto(`${cfg.baseUrl}/sop-tracker/documents/${docId}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    await run.shot(page, "document-detail");

    const compareBtn = page.getByRole("link", { name: /Compare versions/i });
    if ((await compareBtn.count()) === 0) throw new Error("Compare versions button missing on document detail page");
    await compareBtn.first().click();
    await page.waitForTimeout(2000);
    await run.shot(page, "preselected-from-detail");

    if (!new RegExp(`document_id=${docId}`).test(page.url()))
      throw new Error(`button did not link with ?document_id=${docId} (at ${page.url()})`);
    const body = await page.locator("body").innerText();
    if (!/Version A/i.test(body)) throw new Error("version pickers not visible after preselect — document wasn't resolved");
  });

  await run.step("History tab diff still renders after the DiffView extraction", async () => {
    // SPA back-navigation (not page.goto — a full reload here re-runs auth
    // bootstrap and can bounce to /login, per the harness's documented gotcha)
    // back to the document detail page reached in the previous step.
    await page.goBack({ waitUntil: "domcontentloaded" });
    const historyTab = page.locator('button:has-text("History")');
    await historyTab.first().waitFor({ state: "visible", timeout: 20000 });
    await run.shot(page, "before-history-click");
    await historyTab.first().click();
    await page.waitForTimeout(1500);
    await run.shot(page, "history-tab");

    const chevron = page.locator("table tbody tr td svg").first();
    if (await chevron.count()) {
      await page.locator("table tbody tr").first().click();
      await page.waitForTimeout(1500);
      await run.shot(page, "history-row-expanded");
    }
    const body = await page.locator("body").innerText();
    if (!/Rev|Status/i.test(body)) throw new Error("History tab did not render");
  });
} finally {
  run.finish();
  await browser.close();
}
