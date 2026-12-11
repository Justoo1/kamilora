// Document Library — end-to-end as two real users, no admin bypass:
//   * a Document Manager (QA_EMAIL / QA_TRUSTED_DEVICE) sets up tags and a
//     folder, grants a reader group, uploads, previews, edits, versions, locks,
//     trashes and restores;
//   * a Document Reader in that group (QA_READER_EMAIL / QA_READER_DEVICE)
//     checks the read-only view.
//
// Run (dedicated QA users — see memory "QA browser login gotchas"):
//   docker run ... -e QA_EMAIL=... -e QA_PASSWORD=... -e QA_TRUSTED_DEVICE=...
//     -e QA_READER_EMAIL=... -e QA_READER_DEVICE=... node flows/document-library.mjs
import fs from "node:fs";

import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const base = cfg.baseUrl;
const manager = { email: process.env.QA_EMAIL, password: process.env.QA_PASSWORD };
const reader = { email: process.env.QA_READER_EMAIL, password: process.env.QA_PASSWORD };
const TEAM = process.env.QA_TEAM_GROUP ?? "QA Docs Readers";
const RUN = Date.now().toString(36).slice(-5);
const FOLDER = `QA Library ${RUN}`;
const CATEGORY = `QA Kind ${RUN}`;
const run = new QARun("document-library");
const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const NOTES = fs.readFileSync("fixtures/notes.docx");
const WEIGHTS = fs.readFileSync("fixtures/weights.xlsx");
// Screenshot every failing step, so a failure shows what was on screen.
const pages = [];
const step = run.step.bind(run);
run.step = async (name, fn) =>
  step(name, async () => {
    try {
      await fn();
    } catch (e) {
      for (const p of pages) await run.shot(p, `FAIL-${name.slice(0, 30).replace(/\W+/g, "-")}`);
      throw e;
    }
  });

const PDF = Buffer.from(
  "%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n" +
    "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 144]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n",
);

async function context(browser, device, width = 1440) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 } });
  if (device) {
    await ctx.addCookies([{ name: "kamilora_trusted_device", value: device, domain: "localhost", path: "/" }]);
  }
  return ctx;
}

async function toast(page, text) {
  await page.getByText(text).first().waitFor({ timeout: 15000 });
}

async function noHorizontalScroll(page) {
  const { sw, iw } = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    iw: window.innerWidth,
  }));
  if (sw > iw + 1) throw new Error(`horizontal scroll: ${sw}px content in a ${iw}px window`);
}

const browser = await launch();
let folderUrl = "";
let docUrl = "";
try {
  // ── Manager ────────────────────────────────────────────────────────────────
  const mctx = await context(browser, process.env.QA_TRUSTED_DEVICE);
  const page = await mctx.newPage();
  run.track("manager", page);
  pages.push(page);

  await run.step("manager logs in and opens the Document Library", async () => {
    await login(page, manager, base);
    await page.goto(`${base}/document-library`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: /All documents/ }).waitFor({ timeout: 20000 });
    await run.shot(page, "library-empty");
  });

  await run.step("creates a tag category and a tag", async () => {
    await page.getByRole("link", { name: /^Tags$/ }).first().click().catch(async () => {
      await page.goto(`${base}/document-library/tags`, { waitUntil: "domcontentloaded" });
    });
    await page.getByRole("button", { name: /New category/ }).click();
    await page.getByRole("textbox").last().fill(CATEGORY);
    await page.getByRole("button", { name: /^Save$/ }).click();
    await toast(page, "Saved");
    const section = page.locator("section", { hasText: CATEGORY });
    await section.getByRole("button", { name: /Tag/ }).click();
    await page.getByRole("textbox").last().fill("Final");
    await page.getByRole("radio", { name: "Green" }).click();
    await page.getByRole("button", { name: /^Save$/ }).click();
    await section.getByText("Final").first().waitFor({ timeout: 15000 });
    await run.shot(page, "tags");
  });

  await run.step("creates a top-level folder", async () => {
    await page.goto(`${base}/document-library`, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: "New top-level folder" }).click();
    await page.getByLabel(/^Name\b/).fill(FOLDER);
    await page.getByRole("button", { name: "Create folder" }).click();
    await page.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 15000 });
    folderUrl = page.url();
  });

  await run.step("grants the reader group Read access in folder settings", async () => {
    await page.getByRole("button", { name: /Folder settings/ }).click();
    await page.getByRole("heading", { name: "Folder settings" }).waitFor({ timeout: 15000 });
    await page.getByLabel("Add a group").fill("QA Docs");
    await page.getByRole("button", { name: new RegExp(TEAM) }).first().click();
    await page.getByRole("button", { name: "Save access" }).click();
    await toast(page, "Access saved");
    await run.shot(page, "folder-access");
  });

  await run.step("creates a sub-folder that inherits the access", async () => {
    await page.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: /New sub-folder/ }).click();
    await page.getByLabel(/^Name\b/).fill("Audits");
    await page.getByRole("button", { name: "Create folder" }).click();
    await page.getByRole("heading", { name: "Audits" }).waitFor({ timeout: 15000 });
    await page.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 15000 });
  });

  await run.step("moves a folder into another one from Folder settings", async () => {
    await page.getByRole("button", { name: /New sub-folder/ }).click();
    await page.getByLabel(/^Name\b/).fill("Holding");
    await page.getByRole("button", { name: "Create folder" }).click();
    await page.getByRole("heading", { name: "Holding" }).waitFor({ timeout: 15000 });
    await page.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("button", { name: `Expand ${FOLDER}` }).click();
    await page.getByRole("button", { name: "Audits", exact: true }).click();
    await page.getByRole("heading", { name: "Audits" }).waitFor({ timeout: 15000 });
    await page.getByRole("button", { name: /Folder settings/ }).click();
    await page.getByRole("button", { name: /Move folder/ }).click();
    await page.getByRole("button", { name: "Choose a folder…" }).click();
    await page.getByPlaceholder("Search folders…").fill("Holding");
    await page.locator("li", { hasText: `${FOLDER} / Holding` }).first().click();
    await page.getByRole("button", { name: "Move", exact: true }).click();
    await page.getByText("Folder moved").first().waitFor({ timeout: 15000 });
    await run.shot(page, "folder-moved");
    await page.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 15000 });
  });

  await run.step("uploads a PDF, a Word and an Excel file at once with a tag", async () => {
    await page.getByRole("button", { name: /^Upload$/ }).click();
    await page.locator('input[type="file"]').setInputFiles([
      { name: "protocol.pdf", mimeType: "application/pdf", buffer: PDF },
      { name: "notes.docx", mimeType: DOCX, buffer: NOTES },
      { name: "weights.xlsx", mimeType: XLSX, buffer: WEIGHTS },
    ]);
    await page.getByRole("button", { name: "Final" }).first().click();
    await run.shot(page, "upload-dialog");
    await page.getByRole("button", { name: /Upload 3 files/ }).click();
    await toast(page, "3 documents uploaded");
    for (const name of ["protocol.pdf", "notes.docx", "weights.xlsx"]) {
      await page.getByRole("cell", { name, exact: true }).waitFor({ timeout: 15000 });
    }
    await run.shot(page, "library-with-documents");
  });

  await run.step("a file that isn't Word, Excel or PDF is refused with a plain message", async () => {
    await page.getByRole("button", { name: /^Upload$/ }).click();
    await page.locator('input[type="file"]').setInputFiles([
      { name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("Audit notes\n") },
    ]);
    await page.getByRole("button", { name: /^Upload$/ }).last().click();
    await page.getByText("notes.txt isn't a Word, Excel or PDF file.").waitFor({ timeout: 15000 });
    await run.shot(page, "refused-type");
    await page.getByRole("button", { name: "Cancel", exact: true }).last().click();
  });

  await run.step("previews the Word and the Excel file as a PDF", async () => {
    for (const name of ["notes.docx", "weights.xlsx"]) {
      await page.getByRole("cell", { name, exact: true }).click();
      await page.waitForURL(/\/document-library\/documents\//, { timeout: 15000 });
      await page.getByRole("button", { name: /Preview/ }).first().click();
      await page.locator("iframe").waitFor({ timeout: 60000 });
      await page.waitForTimeout(1500);
      await run.shot(page, `preview-${name.split(".")[1]}`);
      await page.keyboard.press("Escape");
      await page.goto(folderUrl, { waitUntil: "domcontentloaded" });
      await page.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 15000 });
    }
  });

  await run.step("searches with a % literally", async () => {
    const box = page.getByLabel("Search documents");
    await box.fill("%");
    await page.getByText("No documents match").waitFor({ timeout: 15000 });
    await box.fill("protocol");
    await page.getByRole("cell", { name: "protocol.pdf", exact: true }).waitFor({ timeout: 15000 });
    await box.fill("");
  });

  await run.step("opens the PDF and previews it", async () => {
    await page.getByRole("cell", { name: "protocol.pdf", exact: true }).click();
    await page.waitForURL(/\/document-library\/documents\/[0-9a-f-]{36}/, { timeout: 15000 });
    docUrl = page.url();
    await page.getByRole("button", { name: /Preview/ }).first().click();
    await page.locator("iframe").waitFor({ timeout: 15000 });
    await run.shot(page, "preview");
    await page.keyboard.press("Escape");
  });

  await run.step("renames it (Save, toast, history entry)", async () => {
    const name = page.getByLabel(/^Name\b/);
    await name.fill("Protocol v1");
    await page.getByRole("button", { name: /^Save$/ }).click();
    await toast(page, "Saved");
    await page.getByRole("heading", { name: "Protocol v1" }).waitFor({ timeout: 15000 });
  });

  await run.step("uploads version 2 with a change note", async () => {
    await page.getByRole("button", { name: /New version/ }).click();
    await page.locator('input[type="file"]').setInputFiles({
      name: "protocol-v2.pdf",
      mimeType: "application/pdf",
      buffer: PDF,
    });
    await page.getByRole("button", { name: /Upload version/ }).click();
    await page.getByText("Change note is required for a new version.").waitFor({ timeout: 10000 });
    await page.locator("textarea").last().fill("Sponsor comments addressed");
    await page.getByRole("button", { name: /Upload version/ }).click();
    await toast(page, "Version 2 uploaded");
    await page.getByRole("tab", { name: /Versions \(2\)/ }).click();
    await page.getByText("Sponsor comments addressed").waitFor({ timeout: 15000 });
    await run.shot(page, "versions");
  });

  await run.step("the access log shows the preview", async () => {
    await page.getByRole("tab", { name: "Access log" }).click();
    await page.getByRole("cell", { name: "Previewed", exact: true }).first().waitFor({ timeout: 15000 });
    await run.shot(page, "access-log");
  });

  await run.step("the audit trail lists the changes", async () => {
    await page.getByRole("tab", { name: "Details" }).click();
    await page.getByRole("button", { name: /Audit Trail/ }).click();
    await page.getByText(/Name: protocol\.pdf → Protocol v1/).first().waitFor({ timeout: 15000 });
    await page.getByText(/Version 2 uploaded/).first().waitFor({ timeout: 15000 });
    await run.shot(page, "audit-trail");
  });

  await run.step("locks and unlocks it", async () => {
    await page.getByRole("button", { name: /^Lock$/ }).click();
    await toast(page, "Locked");
    await page.getByRole("button", { name: /^Unlock$/ }).click();
    await toast(page, "Unlocked");
  });

  await run.step("trashes it with a reason, then restores it", async () => {
    await page.getByRole("button", { name: /^Trash$/ }).click();
    await page.getByRole("button", { name: "Move to trash" }).click();
    await page.getByText("Reason is required.").waitFor({ timeout: 10000 });
    await page.locator("textarea").last().fill("Uploaded to the wrong folder");
    await page.getByRole("button", { name: "Move to trash" }).click();
    await toast(page, "Moved to trash");
    await page.getByText("In trash").first().waitFor({ timeout: 15000 });
    await page.goto(`${base}/document-library/trash`, { waitUntil: "domcontentloaded" });
    await page.getByRole("cell", { name: "Uploaded to the wrong folder", exact: true }).waitFor({ timeout: 15000 });
    await run.shot(page, "trash");
    await page.getByRole("cell", { name: "Protocol v1", exact: true }).click();
    await page.getByRole("button", { name: /Restore/ }).click();
    await page.getByRole("button", { name: /^Restore$/ }).last().click();
    await toast(page, "Restored");
  });

  await run.step("a Document Admin changes the retention; the change is logged", async () => {
    await page.goto(`${base}/document-library/settings`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Retention" }).waitFor({ timeout: 20000 });
    const days = page.getByLabel(/^Days in the trash/);
    await days.fill("14");
    await page.getByRole("radio").nth(1).check();
    await page.getByRole("spinbutton", { name: "Years after the study is completed", exact: true }).fill("10");
    await page.getByRole("button", { name: /^Save$/ }).click();
    await page.getByText("Saved").first().waitFor({ timeout: 15000 });
    await page.getByRole("button", { name: /Audit Trail/ }).click();
    await page.getByText(/Non-study documents in the trash: \d+ → 14 days/).first().waitFor({ timeout: 15000 });
    await run.shot(page, "retention-settings");
    // Back to the defaults, so the dev stack keeps behaving as before.
    await page.getByLabel(/^Days in the trash/).fill("7");
    await page.getByRole("radio").first().check();
    await page.getByRole("button", { name: /^Save$/ }).click();
    await page.getByText("Saved").first().waitFor({ timeout: 15000 });
  });

  await run.step("no horizontal scroll at 375 px", async () => {
    const mobile = await mctx.newPage();
    run.track("manager-mobile", mobile);
    await mobile.setViewportSize({ width: 375, height: 800 });
    await mobile.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await mobile.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 20000 });
    await run.shot(mobile, "library-375");
    await noHorizontalScroll(mobile);
    await mobile.goto(docUrl, { waitUntil: "domcontentloaded" });
    await mobile.getByRole("heading", { name: "Protocol v1" }).waitFor({ timeout: 20000 });
    await run.shot(mobile, "document-375");
    await noHorizontalScroll(mobile);
    await mobile.close();
  });

  // ── Reader ─────────────────────────────────────────────────────────────────
  const rctx = await context(browser, process.env.QA_READER_DEVICE);
  const rpage = await rctx.newPage();
  run.track("reader", rpage);
  pages.length = 0;
  pages.push(rpage);

  await run.step("reader sees the folder read-only", async () => {
    await login(rpage, reader, base);
    await rpage.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await rpage.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 20000 });
    const upload = rpage.getByRole("button", { name: /^Upload$/ });
    if (!(await upload.isDisabled())) throw new Error("Upload is enabled for a reader");
    if (await rpage.getByRole("button", { name: /Folder settings/ }).count()) {
      throw new Error("Folder settings offered to a reader");
    }
    await run.shot(rpage, "reader-folder");
  });

  await run.step("reader sees the retention settings read-only", async () => {
    await rpage.goto(`${base}/document-library/settings`, { waitUntil: "domcontentloaded" });
    await rpage.getByText("Only a Document Admin can change these.", { exact: false }).waitFor({ timeout: 20000 });
    if (!(await rpage.getByLabel(/^Days in the trash/).isDisabled())) throw new Error("days editable for a reader");
    await rpage.goto(folderUrl, { waitUntil: "domcontentloaded" });
    await rpage.getByRole("heading", { name: FOLDER }).waitFor({ timeout: 20000 });
  });

  await run.step("reader opens a document: fields read-only, no edit actions", async () => {
    await rpage.getByRole("cell", { name: "notes.docx", exact: true }).click();
    await rpage.getByRole("heading", { name: "notes.docx" }).waitFor({ timeout: 15000 });
    if (!(await rpage.getByLabel(/^Name\b/).isDisabled())) throw new Error("Name is editable");
    for (const label of [/New version/, /^Trash$/, /^Lock$/]) {
      if (await rpage.getByRole("button", { name: label }).count()) throw new Error(`${label} offered to a reader`);
    }
    if (await rpage.getByRole("tab", { name: "Access log" }).count()) throw new Error("Access log offered to a reader");
    const download = rpage.waitForEvent("download", { timeout: 15000 });
    await rpage.getByRole("button", { name: /Download/ }).first().click();
    await download;
    await run.shot(rpage, "reader-document");
  });
} finally {
  run.finish();
  await browser.close();
}
