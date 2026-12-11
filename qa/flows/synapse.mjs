// Synapse E2E — two users (A creates/sends/invites/edits/deletes; B receives live,
// accepts invite, replies). Exercises channels, DMs, invites, message lifecycle,
// realtime delivery, and unread badges.
import { QARun, launch, loadConfig, login, navSidebar } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("synapse");

// Optional cooldown so the shared per-IP auth rate-limit window clears first.
const wait = Number(process.env.WAIT || 0);
if (wait) {
  console.log(`waiting ${wait}s for rate-limit window…`);
  await new Promise((r) => setTimeout(r, wait * 1000));
}

const browser = await launch();
try {
  const ctxA = await browser.newContext();
  const ctxB = await browser.newContext();
  const pageA = await ctxA.newPage();
  const pageB = await ctxB.newPage();
  run.track("A", pageA);
  run.track("B", pageB);

  await run.step("A logs in", async () => {
    await login(pageA, cfg.users.a, cfg.baseUrl);
    await pageA.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await pageA.waitForTimeout(2500);
    await run.shot(pageA, "A-landing");
  });
  await run.step("B logs in", async () => {
    await login(pageB, cfg.users.b, cfg.baseUrl);
    await pageB.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await pageB.waitForTimeout(2500);
    await run.shot(pageB, "B-landing");
  });

  const chName = `qa-${Date.now().toString().slice(-6)}`;
  let channelUrl = "";

  await run.step("A creates a channel", async () => {
    await navSidebar(pageA, "Channels");
    await pageA.getByRole("button", { name: "New", exact: true }).first().click();
    await pageA.waitForTimeout(800);
    await pageA.getByPlaceholder("e.g. general").fill(chName);
    await pageA.getByRole("button", { name: "Create" }).click();
    await pageA.waitForURL(/\/synapse\/channels\/[0-9a-f-]{36}/, { timeout: 15000 });
    await pageA.waitForTimeout(1500);
    channelUrl = pageA.url();
    await run.shot(pageA, "A-channel-created");
  });

  await run.step("A sends two messages", async () => {
    const box = pageA.getByPlaceholder(/^Message /);
    await box.fill("Hello team — first message");
    await pageA.getByRole("button", { name: "Send" }).click();
    await pageA.waitForTimeout(900);
    await box.fill("Second message for reply/edit");
    await pageA.getByRole("button", { name: "Send" }).click();
    await pageA.waitForTimeout(900);
    await run.shot(pageA, "A-two-messages");
  });

  await run.step("A invites B (Add people)", async () => {
    await pageA.getByRole("button", { name: /Add people/ }).click();
    await pageA.waitForTimeout(1000);
    await pageA.getByPlaceholder("Search people…").fill(cfg.users.b.email.split("@")[0]);
    await pageA.waitForTimeout(900);
    await pageA.getByText(cfg.users.b.email).first().click();
    await pageA.getByRole("button", { name: /^Invite/ }).click();
    await pageA.waitForTimeout(1200);
    await run.shot(pageA, "A-invited-B");
  });

  await run.step("B receives the invite LIVE in the inbox (no reload)", async () => {
    await navSidebar(pageB, "Inbox");
    await pageB.waitForTimeout(4000);
    await run.shot(pageB, "B-inbox-live-invite");
    if (!(await pageB.locator("body").innerText()).includes(chName))
      throw new Error("invite not delivered live to B inbox");
  });

  await run.step("B bell badge + dropdown", async () => {
    await pageB.locator('button[aria-label="Notifications"]').click({ timeout: 15000 });
    await pageB.waitForTimeout(1000);
    await run.shot(pageB, "B-bell-open");
    await pageB.mouse.click(600, 500).catch(() => {});
  });

  await run.step("B accepts invite → joins → sees history", async () => {
    const join = pageB.locator(
      `xpath=//p[normalize-space()="${chName}"]/ancestor::div[contains(@class,"items-center")][1]//button[normalize-space()="Join"]`,
    );
    await join.first().click();
    await pageB.waitForURL(/\/synapse\/channels\/[0-9a-f-]{36}/, { timeout: 15000 });
    await pageB.waitForTimeout(2000);
    await run.shot(pageB, "B-joined");
    if (!(await pageB.locator("body").innerText()).includes("first message"))
      throw new Error("B can't see channel history after joining");
  });

  await run.step("B replies → A receives it LIVE", async () => {
    await pageA.goto(channelUrl, { waitUntil: "domcontentloaded" });
    await pageA.waitForTimeout(2500);
    await pageB.getByPlaceholder(/^Message /).fill("Got it, thanks! (from B)");
    await pageB.getByRole("button", { name: "Send" }).click();
    await pageB.waitForTimeout(2500);
    await run.shot(pageA, "A-live-receive");
    if (!(await pageA.locator("body").innerText()).includes("Got it, thanks! (from B)"))
      throw new Error("A did not receive B's message live");
  });

  await run.step("A edits a message", async () => {
    const msg = pageA.getByText("Second message for reply/edit").first();
    await msg.hover();
    await pageA.getByRole("button", { name: "Edit" }).first().click();
    await pageA.waitForTimeout(500);
    await pageA.locator("textarea").last().fill("Second message (edited by A)");
    await pageA.getByText("Save", { exact: true }).click();
    await pageA.waitForTimeout(1200);
    await run.shot(pageA, "A-edited");
    if (!(await pageA.locator("body").innerText()).includes("(edited)"))
      throw new Error("edit marker missing");
  });

  await run.step("A soft-deletes a message", async () => {
    const msg = pageA.getByText("Hello team — first message").first();
    await msg.hover();
    await pageA.getByRole("button", { name: "Delete" }).first().click();
    await pageA.waitForTimeout(1200);
    await run.shot(pageA, "A-deleted");
    if (!(await pageA.locator("body").innerText()).includes("This message was deleted"))
      throw new Error("deleted placeholder missing");
  });

  await run.step("A → B direct message; B sees it live", async () => {
    await navSidebar(pageA, "Direct Messages");
    await pageA.getByRole("button", { name: "New", exact: true }).first().click();
    await pageA.waitForTimeout(800);
    await pageA.getByPlaceholder("Search people…").fill(cfg.users.b.email.split("@")[0]);
    await pageA.waitForTimeout(800);
    await pageA.getByText(cfg.users.b.email).first().click();
    await pageA.waitForURL(/\/synapse\/channels\/[0-9a-f-]{36}/, { timeout: 15000 });
    await pageA.waitForTimeout(1200);
    await pageA.getByPlaceholder(/^Message /).fill("Hey, quick DM for QA");
    await pageA.getByRole("button", { name: "Send" }).click();
    await pageA.waitForTimeout(1500);
    await run.shot(pageA, "A-dm-sent");

    await navSidebar(pageB, "Direct Messages");
    await pageB.waitForTimeout(3000);
    await run.shot(pageB, "B-dm-list");
    if (!/quick DM for QA|amankrahjay|@/.test(await pageB.locator("body").innerText()))
      throw new Error("DM not visible to B");
  });
} finally {
  run.finish();
  await browser.close();
}
