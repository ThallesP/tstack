// Full-page screenshots of each URL, for scouting a take or checking a layout.
// node scout.mjs [--out dir] [--width 1280] [--height 740] [--mobile] [--dark] URL...
// Prints one line per page: the PNG path, the URL and the page height in CSS px.
import fs from "node:fs";
import { chromium, devices } from "./pw.mjs";

const args = process.argv.slice(2);
const opt = { out: "/tmp/demo/scout", width: 1280, height: 740, mobile: false, dark: false };
const urls = [];
for (let i = 0; i < args.length; i++) {
  const a = args[i];
  if (a === "--mobile" || a === "--dark") opt[a.slice(2)] = true;
  else if (a === "--out") opt.out = args[++i];
  else if (a === "--width" || a === "--height") opt[a.slice(2)] = Number(args[++i]);
  else if (a.startsWith("--")) throw new Error(`unknown option ${a}`);
  else urls.push(a);
}
if (!urls.length) {
  console.error("usage: node scout.mjs [--out dir] [--width 1280] [--height 740] [--mobile] [--dark] URL...");
  process.exit(2);
}

fs.mkdirSync(opt.out, { recursive: true });
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
const ctx = await browser.newContext({
  ...(opt.mobile ? devices["iPhone 13"] : { viewport: { width: opt.width, height: opt.height } }),
  colorScheme: opt.dark ? "dark" : "light",
});
const page = await ctx.newPage();
let failed = 0;
for (const url of urls) {
  const name = new URL(url).href.replace(/^https?:\/\//, "").replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "");
  const file = `${opt.out}/${name || "page"}${opt.mobile ? "-mobile" : ""}.png`;
  try {
    await page.goto(url, { waitUntil: "networkidle", timeout: 30000 }).catch(() => page.waitForLoadState("load"));
    await page.waitForTimeout(800);
    await page.screenshot({ path: file, fullPage: true });
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    console.log(`${file}  ${url}  ${height}px`);
  } catch (e) {
    failed++;
    console.log(`FAILED  ${url}  ${e.message.split("\n")[0]}`);
  }
}
await browser.close();
process.exit(failed ? 1 : 0);
