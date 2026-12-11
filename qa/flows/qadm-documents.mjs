// QADM "Linked documents" — Document Library Phase 3, as a QA Lead (no
// admin bypass; the library opens through QADM's Document Reader companion).
//
// Needs a draft audit on a numbered study, and an audit in QA Review with a
// finding — the env vars below name them (a fixture script creates them on
// the dev stack). Runs as a dedicated QA user with a trusted-device cookie.
//   QA_EMAIL, QA_PASSWORD, QA_TRUSTED_DEVICE,
//   QADM_AUDIT_ID, QADM_AUDIT_NUMBER, QADM_STUDY_NUMBER,
//   QADM_FINDING_ID, QADM_FINDING_AUDIT_NUMBER
import fs from "node:fs";

import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const base = cfg.baseUrl;
const env = process.env;
const user = { email: env.QA_EMAIL, password: env.QA_PASSWORD };
const run = new QARun("qadm-documents");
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
const STAMP = Date.now().toString(36).slice(-4);
const PROTOCOL = `protocol-${STAMP}.pdf`;
const EVIDENCE = `evidence-${STAMP}.docx`;

async function noHorizontalScroll(page) {
  const { sw, iw } = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    iw: window.innerWidth,
  }));
  if (sw > iw + 1) throw new Error(`horizontal scroll: ${sw}px content in a ${iw}px window`);
}

const browser = await launch();
try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await ctx.addCookies([
    { name: "kamilora_trusted_device", value: env.QA_TRUSTED_DEVICE, domain: "localhost", path: "/" },
  ]);
  const page = await ctx.newPage();
  run.track("lead", page);
  pages.push(page);

  await run.step("opens a study audit: Documents section with its panel", async () => {
    await login(page, user, base);
    await page.goto(`${base}/qadm/audits/${env.QADM_AUDIT_ID}`, { waitUntil: "domcontentloaded" });
    await page.getByText(/^Linked documents/).waitFor({ timeout: 20000 });
    await page.getByRole("button", { name: /Link existing/ }).waitFor({ timeout: 15000 });
    await page.getByText(/^Linked documents/).scrollIntoViewIfNeeded();
    await run.shot(page, "audit-empty-panel");
  });

  await run.step("an old attachment shows under Linked documents; no Attachments panel", async () => {
    // QADM_MOVED_FILE: a file attached before the release, moved at startup.
    if (env.QADM_MOVED_FILE) {
      await page.getByRole("link", { name: env.QADM_MOVED_FILE }).waitFor({ timeout: 15000 });
    }
    if (await page.getByRole("button", { name: /^Attachments/ }).count()) {
      throw new Error("the old Attachments panel is still on the page");
    }
    if (await page.getByText(/^Attachments$/).count()) {
      throw new Error("the old Attachments panel is still on the page");
    }
  });

  await run.step("the network file path stays editable beside Linked documents", async () => {
    await page.getByText("File Location").first().waitFor({ timeout: 15000 });
    await page.getByRole("button", { name: "Browse…" }).waitFor({ timeout: 15000 });
  });

  await run.step("uploads a PDF from the audit", async () => {
    await page.getByLabel("Upload documents").setInputFiles({
      name: PROTOCOL,
      mimeType: "application/pdf",
      buffer: PDF,
    });
    await page.getByText("Document uploaded").first().waitFor({ timeout: 15000 });
    await page.getByRole("link", { name: PROTOCOL }).waitFor({ timeout: 15000 });
    await run.shot(page, "audit-uploaded");
  });

  await run.step("previews it from the panel", async () => {
    await page.getByRole("button", { name: `Preview ${PROTOCOL}` }).click();
    await page.locator("iframe").waitFor({ timeout: 15000 });
    await page.keyboard.press("Escape");
  });

  await run.step("the access log names the audit it was opened from", async () => {
    await page.getByRole("link", { name: PROTOCOL }).click();
    await page.waitForURL(/\/document-library\/documents\//, { timeout: 15000 });
    await page.getByRole("tab", { name: "Access log" }).click();
    await page.getByRole("cell", { name: `Audit ${env.QADM_AUDIT_NUMBER}` }).first().waitFor({ timeout: 15000 });
    await page.goBack();
    await page.getByText(/^Linked documents/).waitFor({ timeout: 15000 });
  });

  await run.step("the file is filed under its study number and links back", async () => {
    await page.getByRole("link", { name: PROTOCOL }).click();
    await page.waitForURL(/\/document-library\/documents\//, { timeout: 15000 });
    // The full path is on the Details panel (the header trail is shortened).
    await page
      .getByText(`Quality Assurance / Studies / ${env.QADM_STUDY_NUMBER} / Audits / ${env.QADM_AUDIT_NUMBER}`, { exact: true })
      .waitFor({ timeout: 15000 });
    await page.getByRole("heading", { name: PROTOCOL }).waitFor({ timeout: 15000 });
    await page.getByRole("tab", { name: /Used by \(1\)/ }).click();
    await page.getByRole("cell", { name: env.QADM_AUDIT_NUMBER }).waitFor({ timeout: 15000 });
    await page.getByRole("cell", { name: "Audit", exact: true }).waitFor({ timeout: 15000 });
    await run.shot(page, "document-filed-by-study");
  });

  await run.step("a finding uploads into its audit's Findings folder", async () => {
    await page.goto(`${base}/qadm/findings/${env.QADM_FINDING_ID}`, { waitUntil: "domcontentloaded" });
    await page.getByText(/^Linked documents/).waitFor({ timeout: 20000 });
    await page.getByLabel("Upload documents").setInputFiles({
      name: EVIDENCE,
      mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      buffer: fs.readFileSync("fixtures/notes.docx"),
    });
    await page.getByRole("link", { name: EVIDENCE }).waitFor({ timeout: 15000 });
  });

  await run.step("links the audit's PDF to the finding too", async () => {
    await page.getByRole("button", { name: /Link existing/ }).click();
    await page.getByLabel("Search the library").fill(PROTOCOL);
    const result = page.locator("li", { hasText: PROTOCOL });
    await result.getByRole("button", { name: "Link" }).click();
    await page.getByText("Document linked").first().waitFor({ timeout: 15000 });
    await page.getByRole("link", { name: PROTOCOL }).waitFor({ timeout: 15000 });
    await page.getByText(/^Linked documents/).scrollIntoViewIfNeeded();
    await run.shot(page, "finding-two-documents");
  });

  await run.step("unlinks it again (confirmed)", async () => {
    await page.getByRole("button", { name: `Unlink ${PROTOCOL}` }).click();
    await page.getByRole("button", { name: "Unlink", exact: true }).last().click();
    await page.getByText("Document unlinked").first().waitFor({ timeout: 15000 });
    await page.getByRole("link", { name: PROTOCOL }).waitFor({ state: "detached", timeout: 15000 });
  });

  await run.step("the finding's file sits in Non-Study / Audits / … / Findings", async () => {
    await page.getByRole("link", { name: EVIDENCE }).click();
    await page.waitForURL(/\/document-library\/documents\//, { timeout: 15000 });
    await page
      .getByText(`Quality Assurance / Non-Study / Audits / ${env.QADM_FINDING_AUDIT_NUMBER} / Findings`, { exact: true })
      .waitFor({ timeout: 15000 });
    await run.shot(page, "finding-file-folder");
  });

  await run.step("audit page has no horizontal scroll at 375 px", async () => {
    const mobile = await ctx.newPage();
    run.track("lead-mobile", mobile);
    await mobile.setViewportSize({ width: 375, height: 800 });
    await mobile.goto(`${base}/qadm/audits/${env.QADM_AUDIT_ID}`, { waitUntil: "domcontentloaded" });
    await mobile.getByText(/^Linked documents/).waitFor({ timeout: 20000 });
    await mobile.getByText(/^Linked documents/).scrollIntoViewIfNeeded();
    await run.shot(mobile, "audit-panel-375");
    await noHorizontalScroll(mobile);
    await mobile.close();
  });
} finally {
  run.finish();
  await browser.close();
}
