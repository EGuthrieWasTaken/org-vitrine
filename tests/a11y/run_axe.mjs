// Runs axe-core and a keyboard walk over a list of pages, in a real browser.
//   node run_axe.mjs <base url> <plan.json>   (prints one JSON document on stdout)
//
// The plan lists people (each with the headers that sign them in) and the paths to visit as each.
// Every page is visited in the light and the dark colour scheme. Dev tooling only: nothing here
// ships with the service.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");

const [base, planPath] = process.argv.slice(2);
const plan = JSON.parse(readFileSync(planPath, "utf8"));

const RULE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];

const browser = await chromium.launch({
  executablePath: process.env.A11Y_CHROMIUM || undefined,
  args: ["--no-sandbox"],
});

async function keyboardWalk(page) {
  // Everything a person can operate must be reachable with Tab alone and must show where the
  // focus is. The skip link must be the first stop and must appear on screen when focused.
  const wanted = await page.evaluate(() => {
    const els = [...document.querySelectorAll("a[href], button, input:not([type=hidden]), select, textarea")]
      .filter((el) => !el.disabled && el.getClientRects().length > 0);
    els.forEach((el, i) => el.setAttribute("data-a11y-id", String(i)));
    return els.length;
  });
  const reached = new Set();
  const noOutline = [];
  let firstIsSkip = null;
  let skipVisible = null;
  for (let i = 0; i < wanted + 5; i++) {
    await page.keyboard.press("Tab");
    const info = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const s = getComputedStyle(el);
      const box = el.getBoundingClientRect();
      return {
        id: el.getAttribute("data-a11y-id"),
        cls: el.className,
        outline: s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0,
        onScreen: box.right > 0 && box.bottom > 0 && box.left < innerWidth && box.top < innerHeight,
        tag: el.tagName.toLowerCase(),
      };
    });
    if (info === null) continue;
    if (i === 0 && wanted > 0) {
      firstIsSkip = info.cls === "skip";
      skipVisible = info.onScreen;
    }
    if (info.id !== null) reached.add(info.id);
    if (!info.outline) noOutline.push(info.tag);
  }
  const unreachable = [];
  for (let i = 0; i < wanted; i++) if (!reached.has(String(i))) unreachable.push(i);
  return { controls: wanted, unreachable, noOutline, firstIsSkip, skipVisible };
}

const results = [];
for (const scheme of ["light", "dark"]) {
  for (const who of plan.people) {
    const context = await browser.newContext({
      colorScheme: scheme,
      extraHTTPHeaders: who.headers,
      viewport: { width: 1000, height: 800 },
    });
    for (const path of who.paths) {
      const page = await context.newPage();
      const response = await page.goto(base + path);
      await page.evaluate(axeSource);
      const axe = await page.evaluate(
        (tags) => axe.run(document, { runOnly: { type: "tag", values: tags } }),
        RULE_TAGS,
      );
      const keyboard = await keyboardWalk(page);
      results.push({
        scheme,
        who: who.name,
        path,
        status: response.status(),
        violations: axe.violations.map((v) => ({
          id: v.id,
          impact: v.impact,
          help: v.help,
          nodes: v.nodes.length,
          targets: v.nodes.slice(0, 3).map((n) => n.target.join(" ")),
        })),
        keyboard,
      });
      await page.close();
    }
    await context.close();
  }
}
await browser.close();
process.stdout.write(JSON.stringify(results));
