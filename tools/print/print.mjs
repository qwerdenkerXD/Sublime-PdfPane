// Open a print HTML in headless Chromium the way a reader's browser would
// (file:// URL), wait for load, print it to PDF honouring the CSS page sizes.
import { chromium } from 'playwright-core';
import { pathToFileURL } from 'node:url';
const [html, out, mode] = process.argv.slice(2);
const exe = process.env.PDFPANE_CHROMIUM || process.env.HOME + '/.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64/chrome-headless-shell';
const browser = await chromium.launch({ executablePath: exe });
const page = await browser.newPage();
let printed = 0;
page.on('console', m => console.log('console:', m.text()));
const url = pathToFileURL(html).href;
console.log('url', url);
const t0 = Date.now();
await page.goto(url, { waitUntil: 'load', timeout: 600000 });
const t1 = Date.now();
// An image with no src is a page that could not be drawn: its sheet says so.
const broken = await page.evaluate(() => [...document.images].filter(i => i.getAttribute('src') && (!i.complete || i.naturalWidth === 0)).length);
const n = await page.evaluate(() => document.images.length);
console.log(`load ${t1 - t0} ms, images ${n}, broken ${broken}`);
const opts = { path: out, preferCSSPageSize: true, printBackground: true, timeout: 0 };
if (mode !== 'default-margins') opts.margin = { top: 0, right: 0, bottom: 0, left: 0 };
await page.pdf(opts);
console.log(`pdf ${Date.now() - t1} ms`);
await browser.close();
