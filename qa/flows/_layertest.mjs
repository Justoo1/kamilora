import { chromium } from "playwright";
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
await page.setContent(`
<style>
@layer base {
  div { border: 0px solid red; }
}
div.foo { border: 3px solid blue; }
</style>
<div class="foo">hi</div>
`);
const result = await page.evaluate(() => {
  const el = document.querySelector("div.foo");
  const cs = getComputedStyle(el);
  return { borderWidth: cs.borderWidth, borderColor: cs.borderColor };
});
console.log(result);
await browser.close();
