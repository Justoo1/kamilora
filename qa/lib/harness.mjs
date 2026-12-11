// Reusable browser-QA harness for Kamilora.
//
// Runs inside the pinned Playwright Docker image (see ../run.sh) so it needs no
// host browser or system libraries. A "flow" is a Node script under ../flows that
// imports these helpers, drives the live app as one or more users, and produces a
// run report (markdown + screenshots) under ../reports/assets/<app>/.
//
// Hard-won conventions baked in here (don't remove without reading why):
//  - Hydration-safe login: wait for the form, fill, VERIFY the value stuck, then
//    submit with Enter. Filling a controlled input before React hydrates silently
//    drops the value.
//  - SPA navigation (click links) instead of page.goto reloads: a full reload
//    re-runs auth bootstrap; the auth rate-limit is per-IP, so two browser
//    contexts share it. Reloading in a loop trips 429s. Click to navigate.
//  - Capture pageerror + console.error per page: this is how we catch the
//    "blank page / silent runtime error" class of bugs.

import fs from "node:fs";
import { chromium } from "playwright";

export function loadConfig() {
  const path = fs.existsSync("config.local.json")
    ? "config.local.json"
    : "config.example.json";
  return JSON.parse(fs.readFileSync(path, "utf8"));
}

export function launch() {
  // The full Chromium build (new headless mode), not the stripped-down
  // headless shell: it has the built-in PDF viewer, so a screenshot of a
  // previewed PDF shows the document rather than an empty frame.
  return chromium.launch({ channel: "chromium", headless: true });
}

/** Hydration-safe credential login. Lands the page off /login (on /apps|/synapse). */
export async function login(page, creds, baseUrl) {
  await page.goto(`${baseUrl}/login`, { waitUntil: "domcontentloaded" });
  await page.waitForSelector('input[type="email"]', { state: "visible", timeout: 20000 });
  await page.waitForTimeout(1500); // let React hydrate the controlled inputs
  await page.fill('input[type="email"]', creds.email);
  await page.fill('input[type="password"]', creds.password);
  if ((await page.inputValue('input[type="email"]')) !== creds.email) {
    await page.fill('input[type="email"]', creds.email); // re-fill if hydration ate it
  }
  await page.press('input[type="password"]', "Enter");
  // With LOGIN_OTP_ENABLED the password step opens a "Check your email" code
  // dialog instead of navigating. The harness can't read email: pass
  // `creds.getOtp` (async () => "123456") to supply the code, or run the flow
  // against a stack with LOGIN_OTP_ENABLED=false.
  const otpDialog = page.getByRole("dialog", { name: /check your email/i });
  const outcome = await Promise.race([
    page.waitForURL((u) => !/\/login/.test(u.href), { timeout: 30000 }).then(() => "in"),
    otpDialog.waitFor({ state: "visible", timeout: 30000 }).then(() => "otp"),
  ]);
  if (outcome === "otp") {
    if (typeof creds.getOtp !== "function") {
      throw new Error(
        "Login needs an emailed code (LOGIN_OTP_ENABLED). Pass creds.getOtp or " +
          "run QA against a stack with LOGIN_OTP_ENABLED=false.",
      );
    }
    const code = String(await creds.getOtp());
    await otpDialog.getByRole("textbox").first().focus();
    await page.keyboard.type(code);
    await page.waitForURL((u) => !/\/login/.test(u.href), { timeout: 30000 });
  }
}

/** Click a sidebar nav link by name. Prefix-matches so trailing unread badges
 *  ("Inbox 3") don't break the match. */
export async function navSidebar(page, name) {
  await page
    .getByRole("link", { name: new RegExp(`^${name}(\\s|$)`) })
    .first()
    .click();
  await page.waitForTimeout(1200);
}

/**
 * A single QA run: tracks step pass/fail, captured JS errors, and screenshots,
 * then writes a markdown run-report you can paste into a findings doc.
 */
export class QARun {
  constructor(app) {
    this.app = app;
    this.results = [];
    this.errors = [];
    this.shotN = 0;
    // Transient per-run output (gitignored). Copy chosen screenshots into
    // reports/assets/<report-name>/ when you author a findings report.
    this.assetDir = `reports/_runs/${app}`;
    fs.mkdirSync(this.assetDir, { recursive: true });
  }

  track(tag, page) {
    page.on("pageerror", (e) => this.errors.push(`[${tag}] pageerror: ${e.message}`));
    page.on("console", (m) => {
      if (m.type() === "error") this.errors.push(`[${tag}] console.error: ${m.text()}`);
    });
  }

  async step(name, fn) {
    try {
      await fn();
      this.results.push({ name, ok: true });
      console.log(`PASS  ${name}`);
    } catch (e) {
      this.results.push({ name, ok: false, detail: e.message.split("\n")[0] });
      console.log(`FAIL  ${name}  :: ${e.message.split("\n")[0]}`);
    }
  }

  async shot(page, label) {
    const file = `${this.assetDir}/${String(++this.shotN).padStart(2, "0")}-${label}.png`;
    await page.screenshot({ path: file }).catch(() => {});
    return file;
  }

  finish() {
    const pass = this.results.filter((r) => r.ok).length;
    const fail = this.results.length - pass;
    const uniqErrors = [...new Set(this.errors)];
    const lines = [];
    lines.push(`# QA run — ${this.app}`);
    lines.push("");
    lines.push(`**Steps:** ${pass}/${this.results.length} passed` + (fail ? ` · ${fail} FAILED` : ""));
    lines.push("");
    lines.push("| Result | Step | Detail |");
    lines.push("|---|---|---|");
    for (const r of this.results) {
      lines.push(`| ${r.ok ? "✅" : "❌"} | ${r.name} | ${r.detail ?? ""} |`);
    }
    lines.push("");
    lines.push("## Console / runtime errors");
    lines.push(uniqErrors.length ? uniqErrors.map((e) => `- ${e}`).join("\n") : "_(none)_");
    lines.push("");
    lines.push("## Screenshots");
    lines.push("See `_runs/" + this.app + "/` (copy the keepers into `assets/<report>/`).");
    lines.push("");
    const out = `reports/_runs/run-${this.app}.md`;
    fs.writeFileSync(out, lines.join("\n") + "\n");
    console.log(`\n${pass}/${this.results.length} passed${fail ? ` (${fail} FAILED)` : ""}`);
    console.log(`report → qa/${out}`);
    return { pass, fail };
  }
}
