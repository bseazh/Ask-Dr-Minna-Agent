// Render every diagram page next to this script to a 1.5x PNG of the same name.
// Run: node render.mjs [page.html ...]
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const frontendModules = path.resolve(here, '../../../cv-engine/frontend/node_modules');
const { chromium } = require(path.join(frontendModules, 'playwright'));

const pages = process.argv.slice(2).length
  ? process.argv.slice(2)
  : fs.readdirSync(here).filter((f) => f.endsWith('.html'));

const browser = await chromium.launch();
const page = await browser.newPage({ deviceScaleFactor: 1.5 });
for (const name of pages) {
  const file = path.resolve(here, name);
  await page.goto(pathToFileURL(file).href);
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(150);
  const size = await page.evaluate(() => {
    const c = document.getElementById('canvas');
    return { width: c.scrollWidth, height: c.scrollHeight };
  });
  const out = file.replace(/\.html$/, '.png');
  await page.screenshot({ path: out, fullPage: true, clip: { x: 0, y: 0, ...size } });
  const kb = Math.round(fs.statSync(out).size / 1024);
  console.log(`${name} -> ${path.basename(out)}  ${size.width}x${size.height} css px, ${kb} KB`);
}
await browser.close();
