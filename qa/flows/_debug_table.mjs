import { launch, loadConfig, login } from "../lib/harness.mjs";

const cfg = loadConfig();
const browser = await launch();
try {
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  page.on("console", (m) => console.log("[console]", m.type(), m.text()));
  page.on("pageerror", (e) => console.log("[pageerror]", e.message));

  await login(page, cfg.users.a, cfg.baseUrl);
  await page.goto(`${cfg.baseUrl}/sop-tracker/documents/new`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2500);

  await page.fill('input[placeholder="e.g. Vermin Control"]', "Debug Table SOP " + Math.random().toString(36).slice(2, 8));
  await page.locator("select").first().selectOption({ index: 1 });
  await page.getByRole("button", { name: "Create document" }).click();
  await page.waitForURL((u) => /sop-tracker\/documents\/[0-9a-f-]+$/.test(u.pathname), { timeout: 15000 });
  const docId = page.url().split("/").pop();
  console.log("created doc id:", docId);

  await page.goto(`${cfg.baseUrl}/sop-tracker/documents/${docId}/versions/new`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(2000);
  await page.screenshot({ path: "reports/_runs/debug-01-landing.png" });

  const editor = page.locator(".rich-text-editor").first();
  await editor.locator(".ProseMirror").click();
  await page.waitForTimeout(300);

  const insertBtn = editor.getByTitle("Insert table");
  await insertBtn.click();
  await page.waitForTimeout(500);
  await page.screenshot({ path: "reports/_runs/debug-02-after-insert.png" });

  const html = await editor.locator(".ProseMirror").innerHTML();
  console.log("=== ProseMirror innerHTML ===");
  console.log(html);

  const tableCount = await editor.locator("table").count();
  console.log("table count:", tableCount);

  if (tableCount > 0) {
    const table = editor.locator("table").first();
    const box = await table.boundingBox();
    console.log("table boundingBox:", box);
    const computed = await table.evaluate((el) => {
      const cs = getComputedStyle(el);
      const td = el.querySelector("td, th");
      const tdCs = td ? getComputedStyle(td) : null;
      return {
        table: { display: cs.display, width: cs.width, height: cs.height, borderCollapse: cs.borderCollapse },
        td: td ? {
          border: tdCs.border,
          borderWidth: tdCs.borderWidth,
          borderStyle: tdCs.borderStyle,
          borderColor: tdCs.borderColor,
          width: tdCs.width,
          height: tdCs.height,
          padding: tdCs.padding,
          background: tdCs.backgroundColor,
        } : null,
        tdOuterHTML: td ? td.outerHTML : null,
      };
    });
    console.log("computed styles:", JSON.stringify(computed, null, 2));

    const matches = await table.evaluate((tableEl) => {
      const td = tableEl.querySelector("td, th");
      const out = [];
      function walk(rules, layerPath) {
        for (const rule of rules) {
          if (rule.type === CSSRule.LAYER_BLOCK_RULE || (rule.constructor && rule.constructor.name === "CSSLayerBlockRule")) {
            walk(rule.cssRules, layerPath.concat(rule.name || "(anonymous)"));
          } else if (rule.type === CSSRule.MEDIA_RULE) {
            walk(rule.cssRules, layerPath);
          } else if (rule.type === CSSRule.STYLE_RULE) {
            try {
              if (td.matches(rule.selectorText) && /border/i.test(rule.style.cssText)) {
                out.push({
                  layer: layerPath.length ? layerPath.join(" > ") : "(none)",
                  selector: rule.selectorText,
                  border: rule.style.border || rule.style.borderWidth || rule.style.borderStyle,
                  cssText: rule.style.cssText,
                });
              }
            } catch (e) {
              // invalid selector for matches(), skip
            }
          }
        }
      }
      for (const sheet of document.styleSheets) {
        try {
          walk(sheet.cssRules, []);
        } catch (e) {
          out.push({ error: "cannot read sheet: " + (sheet.href || "inline") + " :: " + e.message });
        }
      }
      return out;
    });
    console.log("=== matching border-related rules (in document order) ===");
    console.log(JSON.stringify(matches, null, 2));

    const sheetInfo = await page.evaluate(() => {
      return [...document.styleSheets].map((s, i) => {
        let ruleCount = -1, err = null, topLevelLayerStatements = [];
        try {
          ruleCount = s.cssRules.length;
          for (const r of s.cssRules) {
            if (r.type === CSSRule.LAYER_STATEMENT_RULE || (r.constructor && r.constructor.name === "CSSLayerStatementRule")) {
              topLevelLayerStatements.push(r.nameList ? [...r.nameList] : r.cssText);
            }
          }
        } catch (e) { err = e.message; }
        return { i, href: s.href, ownerNode: s.ownerNode ? s.ownerNode.tagName + (s.ownerNode.id ? "#"+s.ownerNode.id : "") : null, ruleCount, err, topLevelLayerStatements };
      });
    });
    console.log("=== stylesheets ===");
    console.log(JSON.stringify(sheetInfo, null, 2));
  }
} finally {
  await browser.close();
}
