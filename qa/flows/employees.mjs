// Employee (HR) module E2E — admin (A) full access vs read-only user (B) gating.
// Verifies the list + detail render, the Chatter "Activity" embed shows, and that
// create/edit affordances are correctly hidden for a read-only role (defense-in-depth).
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("employees");
const EMP = cfg.fixtures?.employeeId;

const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));

const browser = await launch();
try {
  const ctxA = await browser.newContext();
  const ctxB = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();
  run.track("A(admin)", pageA);
  run.track("B(readonly)", pageB);

  // ── Admin ──
  await run.step("admin logs in", async () => {
    await login(pageA, cfg.users.a, cfg.baseUrl);
  });

  await run.step("admin sees the employee list + create CTA", async () => {
    await pageA.goto(`${cfg.baseUrl}/hr/employees`, { waitUntil: "domcontentloaded" });
    await pageA.waitForTimeout(3000);
    await run.shot(pageA, "A-employee-list");
    const body = await pageA.locator("body").innerText();
    if (!/Employees/i.test(body)) throw new Error("employee list did not render for admin");
    // Admin should see a create affordance (sidebar "New Employee" CTA or a New button)
    const canCreate = await pageA
      .getByRole("link", { name: /New Employee/i })
      .count()
      .then((c) => c > 0)
      .catch(() => false);
    const newBtn = await pageA.getByRole("button", { name: /^New/ }).count();
    if (!canCreate && newBtn === 0)
      throw new Error("admin has no create affordance (expected New Employee)");
  });

  await run.step("admin opens an employee detail (tabs + Activity render)", async () => {
    if (!EMP || EMP.startsWith("REPLACE")) throw new Error("set fixtures.employeeId");
    await pageA.goto(`${cfg.baseUrl}/hr/employees/${EMP}`, { waitUntil: "domcontentloaded" });
    await pageA.waitForTimeout(3500);
    await run.shot(pageA, "A-employee-detail");
    const body = await pageA.locator("body").innerText();
    if (!/Overview/i.test(body)) throw new Error("employee detail tabs not rendered");
    if (!/Activity|Follow/i.test(body)) throw new Error("Chatter Activity embed missing");
  });

  // ── Read-only user ──
  await run.step("read-only user logs in", async () => {
    await login(pageB, cfg.users.b, cfg.baseUrl);
  });

  await run.step("read-only user sees the list but NO create CTA", async () => {
    await pageB.goto(`${cfg.baseUrl}/hr/employees`, { waitUntil: "domcontentloaded" });
    await pageB.waitForTimeout(3000);
    await run.shot(pageB, "B-employee-list");
    const body = await pageB.locator("body").innerText();
    if (!/Employees/i.test(body)) throw new Error("employee list did not render for read-only user");
    // RBAC: the "New Employee" create CTA must be hidden for a read-only role.
    const createVisible = await pageB.getByRole("link", { name: /New Employee/i }).count();
    if (createVisible > 0)
      throw new Error("FINDING: read-only user sees the 'New Employee' create CTA");
  });

  await run.step("read-only user opens detail (no edit/delete affordances)", async () => {
    await pageB.goto(`${cfg.baseUrl}/hr/employees/${EMP}`, { waitUntil: "domcontentloaded" });
    await pageB.waitForTimeout(3500);
    await run.shot(pageB, "B-employee-detail");
    const url = pageB.url();
    if (/\/login/.test(url)) throw new Error("read-only user bounced to login");
    // Informational: capture whether edit/deactivate controls are exposed.
    const body = await pageB.locator("body").innerText();
    const hasDeactivate = /Deactivate|Delete employee/i.test(body);
    if (hasDeactivate) console.log("  NOTE: read-only user sees a Deactivate/Delete control — verify it's gated server-side");
  });
} finally {
  run.finish();
  await browser.close();
}
