// Partners (Contacts) module E2E — admin (A) full access vs lower-privileged
// user (B) gating. Verifies the Contacts list + detail render and that the app
// doesn't crash on a missing partner; and adversarially checks the frontend RBAC
// posture — unlike HR, the partners pages use no PermissionGate, so the
// "New Partner" create affordance is shown to every role (defense-in-depth gap).
//
// Run with:  qa/run.sh partners      (WAIT=30 qa/run.sh partners to cool down)
import { QARun, launch, loadConfig, login, navSidebar } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("partners");

const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));

const browser = await launch();
try {
  const ctxA = await browser.newContext();
  const ctxB = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();
  run.track("A(admin)", pageA);
  run.track("B(limited)", pageB);

  let firstPartnerId = null;

  // ── Admin ──
  await run.step("admin logs in", async () => {
    await login(pageA, cfg.users.a, cfg.baseUrl);
  });

  await run.step("admin sees the Contacts list + New Partner CTA", async () => {
    await pageA.goto(`${cfg.baseUrl}/partners`, { waitUntil: "domcontentloaded" });
    await pageA.waitForTimeout(3000);
    await run.shot(pageA, "A-partner-list");
    const body = await pageA.locator("body").innerText();
    if (!/Contacts|Partners/i.test(body)) throw new Error("partner list did not render for admin");
    const canCreate = await pageA.getByRole("button", { name: /New Partner/i }).count();
    if (canCreate === 0) throw new Error("admin has no New Partner create affordance");
    // grab a partner id from a card so we can open detail without a fixture
    firstPartnerId = await pageA
      .evaluate(() => {
        const onClickCard = document.querySelector("button.group, tr[class*='cursor-pointer']");
        return onClickCard ? "present" : null;
      })
      .catch(() => null);
  });

  await run.step("admin search box filters without crashing", async () => {
    const search = pageA.getByPlaceholder(/Search partners/i);
    if ((await search.count()) === 0) throw new Error("search input missing");
    await search.fill("zzz-no-such-partner-zzz");
    await pageA.waitForTimeout(1500);
    await run.shot(pageA, "A-search-empty-state");
    const body = await pageA.locator("body").innerText();
    if (!/No partners found/i.test(body)) throw new Error("empty-state did not render on no-match search");
    await search.fill("");
    await pageA.waitForTimeout(1200);
  });

  await run.step("admin opens a partner detail (renders, no crash)", async () => {
    // click the first card/row to navigate via SPA
    const card = pageA.locator("button.group, tr[class*='cursor-pointer']").first();
    if ((await card.count()) === 0) {
      console.log("  NOTE: no partners exist in this tenant — skipping detail open");
      return;
    }
    await card.click();
    await pageA.waitForTimeout(3000);
    await run.shot(pageA, "A-partner-detail");
    const url = pageA.url();
    if (!/\/partners\/[0-9a-f-]{36}/i.test(url)) throw new Error(`did not navigate to a partner detail (url=${url})`);
  });

  await run.step("missing partner id does not crash the app", async () => {
    await pageA.goto(`${cfg.baseUrl}/partners/00000000-0000-0000-0000-000000000000`, {
      waitUntil: "domcontentloaded",
    });
    await pageA.waitForTimeout(2500);
    await run.shot(pageA, "A-partner-missing");
    const body = await pageA.locator("body").innerText();
    if (/Application error|Unhandled|TypeError/i.test(body))
      throw new Error("FINDING: missing partner id throws an unhandled client error");
  });

  // ── Lower-privileged user (B) — frontend RBAC posture ──
  await run.step("user B logs in", async () => {
    await login(pageB, cfg.users.b, cfg.baseUrl);
  });

  await run.step("user B: New Partner CTA visibility (defense-in-depth check)", async () => {
    await pageB.goto(`${cfg.baseUrl}/partners`, { waitUntil: "domcontentloaded" });
    await pageB.waitForTimeout(3000);
    await run.shot(pageB, "B-partner-list");
    const url = pageB.url();
    if (/\/login/.test(url)) throw new Error("user B bounced to login");
    const body = await pageB.locator("body").innerText();
    // If B can read partners at all, check whether write affordances are gated.
    if (/Contacts|Partners/i.test(body)) {
      const ctaCount = await pageB.getByRole("button", { name: /New Partner/i }).count();
      if (ctaCount > 0) {
        console.log(
          "  FINDING: partners pages render the 'New Partner' CTA regardless of role — " +
            "no PermissionGate (HR gates the equivalent 'New Employee' CTA). Backend still enforces 403."
        );
      }
    } else {
      console.log("  NOTE: user B has no read access to partners (list did not render)");
    }
  });

  await run.step("user B: /partners/new form is reachable with no AccessDenied guard", async () => {
    await pageB.goto(`${cfg.baseUrl}/partners/new`, { waitUntil: "domcontentloaded" });
    await pageB.waitForTimeout(2500);
    await run.shot(pageB, "B-partner-new-form");
    const url = pageB.url();
    if (/\/login/.test(url)) throw new Error("user B bounced to login");
    const body = await pageB.locator("body").innerText();
    const guarded = /Access Denied|don.t have permission|not authorized/i.test(body);
    const formVisible = /Save|Create|Partner type|Name/i.test(body);
    if (!guarded && formVisible) {
      console.log(
        "  FINDING: /partners/new renders the create form with no page-level permission guard " +
          "(HR's /hr/employees/new wraps the page in <PermissionGate fallback={<AccessDenied/>}>)."
      );
    }
  });
} finally {
  run.finish();
  await browser.close();
}
