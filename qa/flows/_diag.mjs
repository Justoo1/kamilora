import { chromium } from "playwright";
import { loadConfig } from "../lib/harness.mjs";
const cfg = loadConfig();
const wait = Number(process.env.WAIT || 0);
if (wait) await new Promise((r) => setTimeout(r, wait * 1000));
const b = await chromium.launch({ headless: true });
const p = await (await b.newContext()).newPage();
p.on("response", async (r) => {
  if (r.url().includes("/auth/token")) {
    console.log("POST /auth/token →", r.status());
    try { console.log("body:", (await r.text()).slice(0, 200)); } catch {}
  }
});
await p.goto(`${cfg.baseUrl}/login`, { waitUntil: "domcontentloaded" });
await p.waitForSelector('input[type="email"]', { state: "visible" });
await p.waitForTimeout(1500);
await p.fill('input[type="email"]', cfg.users.a.email);
await p.fill('input[type="password"]', cfg.users.a.password);
console.log("email field value:", await p.inputValue('input[type="email"]'));
await p.press('input[type="password"]', "Enter");
await p.waitForTimeout(5000);
console.log("final url:", p.url());
await b.close();
