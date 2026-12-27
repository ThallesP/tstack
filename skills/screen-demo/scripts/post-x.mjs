// Post a video to X with the user's text, signed in as the user's Firefox session.
//   node post-x.mjs <video.mp4> <text.txt> [--dry-run] [--shot out.png]
// Reads the x.com cookies from the Firefox profile (FIREFOX_PROFILE, else the first one found)
// and posts from headless Chromium: no window, so it runs while the user sleeps. --dry-run
// composes the post, waits for the upload, screenshots it and stops before Post.
// Prints one JSON line: {"ok":true,"url":"https://x.com/…/status/…"} or {"ok":false,"error":…}.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";

const args = process.argv.slice(2);
const flag = (f) => args.includes(f);
const opt = (f) => (args.includes(f) ? args[args.indexOf(f) + 1] : undefined);
const [video, textFile] = args.filter((a, i) => !a.startsWith("--") && !args[i - 1]?.startsWith("--shot"));
const dryRun = flag("--dry-run");
const shot = opt("--shot") ?? "/tmp/post-x.png";

const out = (o) => {
  console.log(JSON.stringify(o));
  process.exit(o.ok ? 0 : 1);
};
if (!video || !textFile) out({ ok: false, error: "usage: post-x.mjs <video> <text.txt> [--dry-run]" });
const text = fs.readFileSync(textFile, "utf8").replace(/\s+$/, "");

function firefoxProfile() {
  if (process.env.FIREFOX_PROFILE) return process.env.FIREFOX_PROFILE;
  for (const root of [
    path.join(os.homedir(), "snap/firefox/common/.mozilla/firefox"),
    path.join(os.homedir(), ".mozilla/firefox"),
    path.join(os.homedir(), "Library/Application Support/Firefox/Profiles"),
  ]) {
    if (!fs.existsSync(root)) continue;
    const dir = fs
      .readdirSync(root)
      .map((d) => path.join(root, d))
      .find((d) => fs.existsSync(path.join(d, "cookies.sqlite")));
    if (dir) return dir;
  }
  out({ ok: false, error: "no Firefox profile with cookies; set FIREFOX_PROFILE" });
}

// Firefox keeps cookies.sqlite locked while it runs: read a copy (with its WAL).
function xCookies() {
  const src = firefoxProfile();
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "post-x-"));
  try {
    for (const f of ["cookies.sqlite", "cookies.sqlite-wal"]) {
      if (fs.existsSync(path.join(src, f))) fs.copyFileSync(path.join(src, f), path.join(tmp, f));
    }
    const rows = execFileSync(
      "python3",
      ["-I", "-c", `import sqlite3,json,sys
c=sqlite3.connect(sys.argv[1])
print(json.dumps([dict(zip(["host","name","value","path","expiry","secure","httpOnly","sameSite"],r)) for r in c.execute("select host,name,value,path,expiry,isSecure,isHttpOnly,sameSite from moz_cookies where host like '%x.com' or host like '%twitter.com'")]))`,
        path.join(tmp, "cookies.sqlite")],
      { encoding: "utf8" },
    );
    const cookies = JSON.parse(rows).map((c) => ({
      name: c.name,
      value: c.value,
      domain: c.host,
      path: c.path,
      // Firefox stores ms since 2024; older versions seconds.
      expires: c.expiry > 1e11 ? Math.floor(c.expiry / 1000) : c.expiry,
      secure: !!c.secure,
      httpOnly: !!c.httpOnly,
      sameSite: ["None", "Lax", "Strict"][c.sameSite] ?? "Lax",
    }));
    if (!cookies.some((c) => c.name === "auth_token")) out({ ok: false, error: "Firefox is not signed in to x.com" });
    return cookies;
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined });
try {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: "en-US" });
  await ctx.addCookies(xCookies());
  const page = await ctx.newPage();
  await page.goto("https://x.com/compose/post", { waitUntil: "domcontentloaded" });
  if (page.url().includes("/login") || page.url().includes("/i/flow")) out({ ok: false, error: `signed out: ${page.url()}` });

  const box = page.locator('[data-testid="tweetTextarea_0"]').first();
  await box.waitFor({ timeout: 30000 });
  await box.click();
  // The editor turns Enter into a new line; typing line by line keeps blank lines.
  const lines = text.split("\n");
  for (const [i, line] of lines.entries()) {
    if (line) await page.keyboard.insertText(line);
    if (i < lines.length - 1) await page.keyboard.press("Enter");
  }

  await page.locator('input[data-testid="fileInput"]').first().setInputFiles(video);
  const post = page.locator('[data-testid="tweetButton"]').first();
  // Uploading and processing keep Post disabled; long videos take a while.
  await page.waitForFunction(
    () => {
      const b = document.querySelector('[data-testid="tweetButton"]');
      return document.querySelector('[data-testid="attachments"]') && b && b.getAttribute("aria-disabled") !== "true";
    },
    null,
    { timeout: 300000 },
  ).catch(async () => {
    await page.screenshot({ path: shot });
    const over = await page.locator('[data-testid="countdown-circle"], [aria-label*="characters"]').count();
    out({ ok: false, error: `Post stayed disabled (upload stuck${over ? ", or the text is over the length limit" : ""}); see ${shot}` });
  });
  // What X will publish must be the user's text, character for character.
  const typed = (await box.innerText()).replace(/\n+$/, "");
  const norm = (t) => t.replace(/\n{2,}/g, "\n\n");
  if (norm(typed) !== norm(text)) out({ ok: false, error: "composed text differs from the text file", typed });
  await page.locator('[data-testid="attachments"]').first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: shot });
  if (dryRun) out({ ok: true, dryRun: true, screenshot: shot });

  await post.click();
  // The "Your post was sent" toast links to it.
  const link = page.locator('[data-testid="toast"] a[href*="/status/"]').first();
  await link.waitFor({ timeout: 120000 }).catch(async () => {
    await page.screenshot({ path: shot });
    out({ ok: false, error: `no confirmation after Post; check the profile before retrying; see ${shot}` });
  });
  out({ ok: true, url: new URL(await link.getAttribute("href"), "https://x.com").href });
} finally {
  await browser.close().catch(() => {});
}
