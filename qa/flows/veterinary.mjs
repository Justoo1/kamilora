// Veterinary Care — end-to-end as a real user holding the veterinary Manager
// role (every veterinary verb, no admin bypass).
//
// Needs at least one active animal whose cage sits in a room. The dev seed used
// while building this module names them VETDEMO-01..04 (cage "VETDEMO Cage A").
//
// Run with:  qa/run.sh veterinary
import { QARun, launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
// QA_EMAIL / QA_PASSWORD run the flow as a dedicated veterinary user rather
// than users.a — logging in as someone who is also using the app elsewhere
// trips single-session enforcement and the two sessions evict each other.
const user = process.env.QA_EMAIL
  ? { email: process.env.QA_EMAIL, password: process.env.QA_PASSWORD }
  : cfg.users.a;
const run = new QARun("veterinary");
const ANIMAL = process.env.VET_ANIMAL ?? "VETDEMO-01";
const ANIMAL2 = process.env.VET_ANIMAL2 ?? "VETDEMO-02";

async function pickAnimal(page, name) {
  const box = page.getByPlaceholder(/Search by ID or chip|Scan or type/);
  await box.click();
  await box.fill(name);
  await page.getByRole("option", { name: new RegExp(name) }).first().click();
}

const browser = await launch();
let caseUrl = "";
try {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  // A stack with LOGIN_OTP_ENABLED emails a code per login. QA_TRUSTED_DEVICE
  // (a trusted-device token minted for the QA user on the dev backend) lets the
  // password step issue the session directly, as it does on a trusted browser.
  if (process.env.QA_TRUSTED_DEVICE) {
    await ctx.addCookies([
      { name: "kamilora_trusted_device", value: process.env.QA_TRUSTED_DEVICE, domain: "localhost", path: "/" },
    ]);
  }
  const page = await ctx.newPage();
  run.track("admin", page);

  await run.step("logs in and opens the Today dashboard", async () => {
    await login(page, user, cfg.baseUrl);
    await page.goto(`${cfg.baseUrl}/veterinary`, { waitUntil: "domcontentloaded" });
    await page.getByText("My tasks").first().waitFor({ timeout: 20000 });
    await run.shot(page, "dashboard");
  });

  await run.step("files a care request (animal → care type → description → submit)", async () => {
    await page.goto(`${cfg.baseUrl}/veterinary/cases/new`, { waitUntil: "domcontentloaded" });
    await page.getByText("1 · Which animal?").waitFor({ timeout: 20000 });
    await pickAnimal(page, ANIMAL);
    await page.getByRole("button", { name: /General Checkup/ }).click();
    await page.getByPlaceholder("e.g. Not eating, hunched").fill("Reduced appetite");
    await page.getByPlaceholder(/Signs, when they started/).fill("Left half of breakfast; quieter than usual.");
    await run.shot(page, "new-request-filled");
    await page.getByRole("button", { name: "Submit request" }).click();
    await page.waitForURL(/\/veterinary\/cases\/[0-9a-f-]{36}/, { timeout: 20000 });
    caseUrl = page.url();
    await page.getByText(/VET\d{5}/).first().waitFor({ timeout: 15000 });
    await run.shot(page, "case-submitted");
  });

  await run.step("takes & starts the case", async () => {
    await page.getByRole("button", { name: /Take & start/ }).click();
    await page.getByText("In Progress").first().waitFor({ timeout: 15000 });
  });

  await run.step("adds and signs a SOAP note with vitals and weight", async () => {
    await page.getByRole("tab", { name: "Clinical notes" }).click();
    await page.getByRole("button", { name: /Add exam note/ }).click();
    const nums = page.locator('input[type="number"]');
    await nums.nth(0).fill("38.9"); // temp
    await nums.nth(1).fill("96"); // HR
    await nums.nth(3).fill("10300"); // weight g
    await page.locator("textarea").first().fill("Quiet, ate half ration.");
    await page.locator("textarea").nth(2).fill("Mild inappetence, r/o dental");
    await page.getByRole("button", { name: "Sign note" }).click();
    await page.getByText(/Signed by/).first().waitFor({ timeout: 15000 });
    await run.shot(page, "soap-note-signed");
  });

  await run.step("prescribes a BID treatment and sees its dose schedule", async () => {
    await page.getByRole("tab", { name: "Treatments" }).click();
    await page.getByRole("button", { name: /Prescribe treatment/ }).click();
    await page.getByPlaceholder("e.g. Meloxicam").fill("Meloxicam");
    await page.locator('input[type="number"]').first().fill("0.1");
    await page.getByRole("button", { name: /BID/ }).click();
    await page.getByRole("button", { name: "Prescribe", exact: true }).click();
    await page.getByText(/Meloxicam · 0.1 mg\/kg · PO/).first().waitFor({ timeout: 15000 });
    await run.shot(page, "treatment-prescribed");
  });

  await run.step("records a body temperature from the case's Records tab", async () => {
    // An animal's health records are entered here and read on its page in
    // Test System Management (2026-11-18). A temperature needs no set-up.
    await page.getByRole("tab", { name: "Records" }).click();
    const types = page.getByRole("tablist", { name: "Record types" });
    await types.getByRole("tab", { name: "Body Temperature" }).click();
    await page.getByRole("button", { name: /Add New Line/ }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(/Body Temp/).fill("38.9");
    await dialog.getByRole("button", { name: /^Save$/ }).click();
    await dialog.waitFor({ state: "hidden", timeout: 15000 });
    await page.getByRole("cell", { name: /38\.9/ }).first().waitFor({ timeout: 15000 });
    await run.shot(page, "case-records");
  });

  await run.step("treatment board lists the day's doses", async () => {
    const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
    await page.goto(`${cfg.baseUrl}/veterinary/treatments?day=${tomorrow}`, { waitUntil: "domcontentloaded" });
    await page.getByText("Meloxicam").first().waitFor({ timeout: 20000 });
    await run.shot(page, "treatment-board");
    await page.goto(caseUrl, { waitUntil: "domcontentloaded" });
    await page.getByText(/VET\d{5}/).first().waitFor({ timeout: 15000 });
  });

  await run.step("records a humane-endpoint score", async () => {
    await page.getByRole("tab", { name: "Endpoint scores" }).waitFor({ timeout: 15000 });
    await page.getByRole("tab", { name: "Endpoint scores" }).click();
    await page.getByRole("button", { name: /Score now/ }).first().click();
    await page.getByRole("button", { name: /^1\s*Slightly subdued/ }).click();
    await run.shot(page, "endpoint-sheet");
    await page.getByRole("button", { name: "Record score" }).click();
    await page.getByText(/Within normal limits|Above watch threshold/).waitFor({ timeout: 15000 });
    await page.getByRole("dialog").getByRole("button", { name: "Done" }).click();
  });

  await run.step("completing a clinical case demands an outcome, then completes", async () => {
    await page.getByRole("button", { name: /^Complete$/ }).click();
    await page.getByText(/1 active treatment on this case/).waitFor({ timeout: 10000 });
    await page.getByRole("button", { name: "Complete case" }).click();
    await page.getByText("Pick an outcome.").waitFor({ timeout: 5000 });
    await page.getByRole("button", { name: "Resolved" }).click();
    await page.getByPlaceholder(/What was done/).fill("Dental check normal; appetite back after 24 h.");
    await page.getByRole("button", { name: "Complete case" }).click();
    await page.getByText("Completed").first().waitFor({ timeout: 15000 });
    await run.shot(page, "case-completed");
    // Closing the case stopped its treatment — nothing left on the board.
    await page.getByRole("tab", { name: "Treatments" }).click();
    await page.getByText("discontinued").first().waitFor({ timeout: 15000 });
  });

  await run.step("cases list and board views render", async () => {
    await page.goto(`${cfg.baseUrl}/veterinary/cases?state=all`, { waitUntil: "domcontentloaded" });
    await page.getByText(/VET\d{5}/).first().waitFor({ timeout: 20000 });
    await run.shot(page, "cases-list");
    await page.goto(`${cfg.baseUrl}/veterinary/cases?view=board`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "In Progress" }).waitFor({ timeout: 20000 });
    await page.waitForTimeout(1500);
    await run.shot(page, "cases-board");
  });

  await run.step("files a cage-side report from a phone-sized screen", async () => {
    const phone = await ctx.newPage();
    run.track("phone", phone);
    await phone.setViewportSize({ width: 390, height: 844 });
    await phone.goto(`${cfg.baseUrl}/veterinary/observations/new`, { waitUntil: "domcontentloaded" });
    await phone.getByText("Report a sick animal").waitFor({ timeout: 20000 });
    await pickAnimal(phone, ANIMAL2);
    await phone.getByRole("button", { name: "Hunched posture" }).click();
    await phone.getByRole("button", { name: "Not eating" }).click();
    await run.shot(phone, "phone-quick-report");
    await phone.getByRole("button", { name: /Send report/ }).click();
    await phone.getByText("Report sent").waitFor({ timeout: 15000 });
    await run.shot(phone, "phone-report-sent");
    await phone.close();
  });

  await run.step("triages the report into a case", async () => {
    await page.goto(`${cfg.baseUrl}/veterinary/observations`, { waitUntil: "domcontentloaded" });
    await page.getByText("Hunched posture").first().waitFor({ timeout: 20000 });
    await run.shot(page, "triage-list");
    await page.getByRole("button", { name: "Escalate to case" }).first().click();
    await page.getByRole("button", { name: "Create case" }).click();
    await page.waitForURL(/\/veterinary\/cases\/[0-9a-f-]{36}/, { timeout: 20000 });
  });

  await run.step("configures a round room and walks the round", async () => {
    await page.goto(`${cfg.baseUrl}/veterinary/rounds`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(2500);
    let cards = page.locator('a[href^="/veterinary/rounds/"]');
    if ((await cards.count()) === 0) {
      await page.goto(`${cfg.baseUrl}/veterinary/settings/rounds`, { waitUntil: "domcontentloaded" });
      await page.getByText("Add a room").waitFor({ timeout: 20000 });
      await page.waitForTimeout(1000);
      await run.shot(page, "round-rooms-before");
      // The picker sits inside its <label>, which owns its accessible name —
      // click the visible placeholder instead.
      await page.getByText("Choose a room", { exact: true }).click();
      await page.keyboard.type(process.env.VET_ROOM ?? "AS-S-012");
      await page.keyboard.press("ArrowDown");
      await page.keyboard.press("Enter");
      await page.getByRole("button", { name: "Add", exact: true }).click();
      await page.waitForTimeout(1500);
      await run.shot(page, "round-rooms");
      await page.goto(`${cfg.baseUrl}/veterinary/rounds`, { waitUntil: "domcontentloaded" });
      await page.waitForTimeout(2500);
      cards = page.locator('a[href^="/veterinary/rounds/"]');
    }
    await run.shot(page, "rounds-today");
    await cards.first().click();
    await page.waitForURL(/\/veterinary\/rounds\/[0-9a-f-]{36}/, { timeout: 20000 });
    const allNormal = page.getByRole("button", { name: /Mark remaining \d+ normal/ });
    // A rerun on the same day finds today's round already walked.
    await allNormal.or(page.getByText(/completed ·/i)).first().waitFor({ timeout: 20000 });
    await run.shot(page, "round-checklist");
    if (await allNormal.count()) await allNormal.click();
    await page.getByText(/completed ·/i).first().waitFor({ timeout: 15000 });
    await run.shot(page, "round-completed");
  });

  await run.step("animal clinical history shows the timeline", async () => {
    await page.goto(caseUrl, { waitUntil: "domcontentloaded" });
    await page.getByRole("link", { name: ANIMAL }).first().click();
    await page.waitForURL(/\/veterinary\/animals\//, { timeout: 15000 });
    await page.getByText(/Exam note/).first().waitFor({ timeout: 15000 });
    await run.shot(page, "animal-history");
    // The same records, on the animal: Timeline | Records.
    await page.getByRole("tab", { name: "Records" }).click();
    await page.getByRole("tablist", { name: "Record types" }).getByRole("tab", { name: "Body Temperature" }).click();
    await page.getByRole("cell", { name: /38\.9/ }).first().waitFor({ timeout: 15000 });
  });

  await run.step("reports and settings render", async () => {
    await page.goto(`${cfg.baseUrl}/veterinary/reports`, { waitUntil: "domcontentloaded" });
    await page.getByText(/still open/).waitFor({ timeout: 20000 });
    await page.waitForTimeout(800);
    await run.shot(page, "reports");
    await page.goto(`${cfg.baseUrl}/veterinary/settings/care-types`, { waitUntil: "domcontentloaded" });
    await page.getByText("Emergency Care").waitFor({ timeout: 20000 });
    await run.shot(page, "settings-care-types");
    await page.goto(`${cfg.baseUrl}/veterinary/settings/general`, { waitUntil: "domcontentloaded" });
    await page.getByText("Humane endpoints").waitFor({ timeout: 20000 });
  });

  await run.step("dashboard reflects the work", async () => {
    await page.goto(`${cfg.baseUrl}/veterinary`, { waitUntil: "domcontentloaded" });
    await page.getByText("Needs attention").waitFor({ timeout: 20000 });
    await page.waitForTimeout(1500);
    await run.shot(page, "dashboard-after");
  });
} finally {
  run.finish();
  await browser.close();
}
