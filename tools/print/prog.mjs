import { chromium } from 'playwright-core';
import { pathToFileURL } from 'node:url';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
const [src, pdf, job, mode, delay, out] = process.argv.slice(2);
const exe = process.env.PDFPANE_CHROMIUM || process.env.HOME + '/.cache/ms-playwright/chromium_headless_shell-1243/chrome-headless-shell-linux64/chrome-headless-shell';
const here = new URL('.', import.meta.url).pathname;
const w = spawn('python3', ['-I', here + 'prog_writer.py', src, pdf, job, mode, delay]);
let allAt = null, t0 = performance.now();
await new Promise(r => w.stdout.on('data', d => { const s = String(d); if (s.includes('READY')) r(); if (s.includes('ALL WRITTEN')) allAt = performance.now() - t0; if (s.includes('CANCELLED') || s.includes('FAILED')) console.log('writer:', s.trim()); }));
const browser = await chromium.launch({ executablePath: exe });
const page = await browser.newPage();
page.on('console', m => console.log('console:', m.text()));
page.on('pageerror', e => console.log('pageerror:', String(e)));
let printedAt = null;
// The clock is monotonic: WSL's wall clock jumps, and a jump once read as a print
// before the last page. And what was really in at print(): the images loaded.
let loadedAtPrint = null;
await page.exposeFunction('__printed', (n) => { printedAt = performance.now() - t0; loadedAtPrint = n; });
await page.addInitScript(() => { window.print = () => window.__printed([...document.images].filter(i => i.complete && i.naturalWidth > 0).length); });
await page.goto(pathToFileURL(job + '/print.html').href, { waitUntil: 'domcontentloaded' });
console.log(`${Math.round(performance.now() - t0)} ms tab shown`);
let last = '';
for (let i = 0; i < 150 && printedAt === null; i++) {
  await new Promise(r => setTimeout(r, 100));
  const note = await page.evaluate(() => document.getElementById('note').textContent);
  if (note !== last && (i % 10 === 0 || /cancel|cleared|could not/.test(note))) { console.log(`${Math.round(performance.now() - t0)} ms note: ${note}`); last = note; }
  if (/cancel|cleared|could not prepare/.test(note)) break;
}
if (w.exitCode === null) await new Promise(r => { w.on('exit', r); setTimeout(r, 5000); });
await new Promise(r => setTimeout(r, 1500));     // time for a print() that must not come
console.log('all written at', allAt === null ? null : Math.round(allAt), 'ms; print() at', printedAt === null ? null : Math.round(printedAt), 'ms');
console.log('loaded images at print()', loadedAtPrint);
const st = await page.evaluate(() => ({ imgs: [...document.images].filter(i => i.getAttribute('src')).length, broken: [...document.images].filter(i => i.getAttribute('src') && (!i.complete || !i.naturalWidth)).length, missing: document.querySelectorAll('.sheet.missing').length }));
console.log('images with src', st.imgs, 'broken', st.broken, 'missing-sheets', st.missing);
if (printedAt !== null && out) await page.pdf({ path: out, preferCSSPageSize: true });
console.log(printedAt !== null ? 'PRINTED' : 'NOT PRINTED');
await browser.close();
