// Scratch flow: verify in-conversation search + "jump to message" (scroll +
// highlight) for the new Synapse search feature. Single user, single channel.
import { QARun, launch, loadConfig, login, navSidebar } from "../lib/harness.mjs";

const cfg = loadConfig();
const run = new QARun("synapse-search-jump");

const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  run.track("A", page);

  const keyword = `findme${Date.now().toString().slice(-6)}`;
  let channelUrl = "";

  await run.step("A logs in", async () => {
    await login(page, cfg.users.a, cfg.baseUrl);
    await page.goto(`${cfg.baseUrl}/synapse`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(1500);
  });

  await run.step("A creates a channel", async () => {
    await navSidebar(page, "Channels");
    await page.getByRole("button", { name: "New", exact: true }).first().click();
    await page.waitForTimeout(800);
    const chName = `qa-search-${Date.now().toString().slice(-6)}`;
    await page.getByPlaceholder("e.g. general").fill(chName);
    await page.getByRole("button", { name: "Create" }).click();
    await page.waitForURL(/\/synapse\/channels\/[0-9a-f-]{36}/, { timeout: 15000 });
    await page.waitForTimeout(2000);
    channelUrl = page.url();
    await run.shot(page, "channel-landed");
  });

  await run.step("A sends a target message, then pushes it off-screen", async () => {
    const box = page.getByPlaceholder(/^Message /);
    await box.waitFor({ state: "visible", timeout: 15000 });
    await box.fill(`Target message with keyword ${keyword}`);
    await box.press("Enter");
    await page.waitForTimeout(900);
    await run.shot(page, "first-message-sent");
    for (let i = 0; i < 15; i++) {
      await box.fill(`filler message number ${i}`);
      await box.press("Enter");
      await page.waitForTimeout(250);
    }
    await page.waitForTimeout(500);
    const visible = await page.getByText(keyword).count();
    if (visible !== 0) throw new Error("target message unexpectedly still in viewport before scroll test");
    await run.shot(page, "scrolled-past-target");
  });

  await run.step("Search finds the target message", async () => {
    await page.getByRole("button", { name: "Search messages" }).click();
    await page.waitForTimeout(400);
    await page.getByPlaceholder("Search in this conversation…").fill(keyword);
    await page.getByPlaceholder("Search in this conversation…").press("Enter");
    await page.waitForTimeout(1200);
    await run.shot(page, "search-results");
    const resultText = await page.locator("body").innerText();
    if (!resultText.includes(keyword)) throw new Error("search result not shown");
  });

  await run.step("Clicking the result scrolls to + highlights the message", async () => {
    await page.getByText(`Target message with keyword ${keyword}`).first().click();
    await page.waitForTimeout(1000);
    // Search panel should close and the target message should now be visible.
    const stillSearching = await page.getByPlaceholder("Search in this conversation…").count();
    if (stillSearching !== 0) throw new Error("search panel did not close after jump");
    const targetLocator = page.getByText(`Target message with keyword ${keyword}`).first();
    if (!(await targetLocator.isVisible())) throw new Error("target message not visible after jump");
    // Highlight class check: nearest ancestor with the amber highlight background.
    const highlighted = await targetLocator.evaluate((el) => {
      let node = el;
      for (let i = 0; i < 6 && node; i++) {
        if (node.className && String(node.className).includes("amber")) return true;
        node = node.parentElement;
      }
      return false;
    });
    await run.shot(page, "jumped-and-highlighted");
    if (!highlighted) throw new Error("highlight class not applied to jumped-to message");
  });
} finally {
  run.finish();
  await browser.close();
}
