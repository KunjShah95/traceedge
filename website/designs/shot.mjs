import { chromium } from 'playwright-core';
import fs from 'node:fs';
import path from 'node:path';

const root = process.env.LOCALAPPDATA + '/ms-playwright';
function findExe(dir) {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) { const r = findExe(p); if (r) return r; }
    else if (/chrome\.exe$|headless_shell\.exe$/i.test(e.name)) return p;
  }
  return null;
}
const dirs = fs.readdirSync(root).filter(d => d.startsWith('chromium_headless_shell-')).sort().reverse();
let exe = null;
for (const d of dirs) { exe = findExe(path.join(root, d)); if (exe) break; }
if (!exe) throw new Error('no chromium in ms-playwright cache');

const html = process.argv[2], out = process.argv[3];
const browser = await chromium.launch({ executablePath: exe });
const page = await browser.newPage({ viewport: { width: 1440, height: 1020 }, deviceScaleFactor: 2 });
await page.goto('file:///' + html.replace(/\\/g, '/'), { waitUntil: 'networkidle', timeout: 60000 }).catch(() => {});
await page.waitForTimeout(1800);
await page.screenshot({ path: out, fullPage: true });
await browser.close();
console.log('saved', out);
