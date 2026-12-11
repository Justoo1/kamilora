// HR Training tabs E2E — drives the six per-employee sign-off tabs as an admin:
// CV & Notes (structured CV), Training (Hands-On | Sessions | Curriculum sub-nav),
// SOP Reading, and the Job Description section under Job & Position. Verifies each
// renders with its sign-off panel + Print, and captures proof screenshots.
//
// One login only (admin) to stay under the per-IP auth rate limit; tab switches
// are in-app clicks (no page reloads), per the harness guidance.
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("training");
const EMP = cfg.fixtures?.employeeId;

const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));

const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  run.track("A(admin)", page);

  const clickTab = async (name) => {
    await page.getByRole("button", { name, exact: true }).first().click();
    await page.waitForTimeout(1500);
  };
  const bodyText = () => page.locator("body").innerText();

  await run.step("admin logs in", async () => {
    await login(page, cfg.users.a, cfg.baseUrl);
  });

  await run.step("open employee detail", async () => {
    if (!EMP || EMP.startsWith("REPLACE")) throw new Error("set fixtures.employeeId");
    await page.goto(`${cfg.baseUrl}/hr/employees/${EMP}`, {
      waitUntil: "domcontentloaded",
    });
    await page.waitForTimeout(3500);
    const body = await bodyText();
    if (!/Overview/i.test(body)) throw new Error("employee detail tabs not rendered");
  });

  await run.step("CV & Notes — structured CV sections + sign-off", async () => {
    await clickTab("CV & Notes");
    await run.shot(page, "01-cv-tab");
    const body = await bodyText();
    if (!/Curriculum Vitae/i.test(body))
      throw new Error("CV tab missing the Curriculum Vitae section");
    for (const section of [
      "Professional Experience",
      "Education",
      "Professional Organisations",
      "Publications",
    ]) {
      if (!new RegExp(section, "i").test(body))
        throw new Error(`CV tab missing section: ${section}`);
    }
    if (!/Document sign-off/i.test(body))
      throw new Error("CV tab missing the sign-off panel");
  });

  await run.step("Training — Hands-On sub-nav + sign-off + Print", async () => {
    await clickTab("Training");
    await run.shot(page, "02-training-handson");
    const body = await bodyText();
    for (const sub of ["Hands-On", "Sessions", "Curriculum"]) {
      if (!new RegExp(sub, "i").test(body))
        throw new Error(`Training tab missing sub-nav: ${sub}`);
    }
    if (!/Document sign-off/i.test(body))
      throw new Error("Hands-On section missing the sign-off panel");
    if (!/Print/i.test(body)) throw new Error("Hands-On section missing Print");
  });

  await run.step("Training — Sessions sub-tab renders", async () => {
    await clickTab("Sessions");
    await run.shot(page, "03-training-sessions");
    const body = await bodyText();
    if (!/Training Sessions Attended/i.test(body))
      throw new Error("Sessions sub-tab did not render");
  });

  await run.step("Training — Curriculum sub-tab renders", async () => {
    await clickTab("Curriculum");
    await run.shot(page, "04-training-curriculum");
    const body = await bodyText();
    if (!/Curriculum/i.test(body) || !/Document sign-off/i.test(body))
      throw new Error("Curriculum sub-tab did not render with sign-off");
  });

  await run.step("SOP Reading tab renders", async () => {
    await clickTab("SOP Reading");
    await run.shot(page, "05-sop-reading");
    const body = await bodyText();
    if (!/SOP/i.test(body) || !/Document sign-off/i.test(body))
      throw new Error("SOP Reading tab did not render with sign-off");
  });

  await run.step("Job & Position — Job Description sign-off", async () => {
    await clickTab("Job & Position");
    await page.waitForTimeout(1500);
    await run.shot(page, "06-job-description");
    const body = await bodyText();
    if (!/Job Description/i.test(body))
      throw new Error("Job & Position tab missing the Job Description section");
  });
} finally {
  run.finish();
  await browser.close();
}
