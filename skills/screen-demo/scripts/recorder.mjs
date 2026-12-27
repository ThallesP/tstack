// Records a scripted take of a web app for compose.py: CDP screencast frames at 2x with browser
// timestamps, plus the cursor path, clicks, camera targets and fast-forward spans. On stop it
// also renders the window chrome (with `address` in the bar) and the cursor into <out>/assets.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const HERE = path.dirname(fileURLToPath(import.meta.url));

// Fixed stage: a 1280x740 page in a Safari window (or a Terminal one, with a slimmer title bar),
// centred in a 1680x945 (16:9) scene.
const VIEW = { width: 1280, height: 740 };
const TOOLBAR = { safari: 52, terminal: 28 };
const layoutOf = (kind) => {
  const toolbar = TOOLBAR[kind];
  return { scene: [1680, 945], window: [200, Math.round((945 - VIEW.height - toolbar) / 2)], toolbar, radius: 12 };
};

// Headless Chromium paints in software unless told to use the GPU: about 3 fps of capture on an
// animated page, against 35-50 with it.
const GPU = process.platform === "linux" && fs.existsSync("/dev/dri/renderD128")
  ? ["--enable-gpu", "--ignore-gpu-blocklist", "--use-angle=gl"]
  : [];

// Scrollbars and dev overlays never belong in a demo.
const HIDE = [".TanStackRouterDevtools", ".tsqd-parent-container", "nextjs-portal"];
const hideCss = (extra) => `
  ${[...HIDE, ...extra].join(", ")} { display: none !important; }
  * { scrollbar-width: none !important; }
  *::-webkit-scrollbar { display: none !important; }`;

// macOS arrow, drawn 3x so compose.py can scale it without blur. Tip at (7, 5) of a 32x40 box.
const CURSOR = `<body style="margin:0;background:transparent">
<svg width="96" height="120" viewBox="0 0 32 40" xmlns="http://www.w3.org/2000/svg">
  <defs><filter id="s" x="-50%" y="-50%" width="200%" height="200%"><feDropShadow dx="0" dy="1" stdDeviation="1.1" flood-color="#000" flood-opacity=".38"/></filter></defs>
  <g filter="url(#s)" transform="translate(6 4)">
    <path d="M1 1L1 23.2L6.4 18.2L9.9 26.3L13.9 24.6L10.5 16.7L17.6 16.7Z" fill="#fff" stroke="#fff" stroke-width="2.6" stroke-linejoin="round"/>
    <path d="M1 1L1 23.2L6.4 18.2L9.9 26.3L13.9 24.6L10.5 16.7L17.6 16.7Z" fill="#111"/>
  </g>
</svg></body>`;

const ease = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
const escape = (s) => s.replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

/**
 * @param {object} o
 * @param {string} o.out            take directory (wiped)
 * @param {string} [o.address]      text in the fake address bar
 * @param {"safari"|"terminal"} [o.window]  window chrome: a browser, or a terminal app (for a
 *                                  web terminal such as ttyd) with `title` in its title bar
 * @param {string} [o.title]        terminal window title
 * @param {string} [o.storageState] Playwright storage state of a logged-in user
 * @param {string[]} [o.hide]       extra selectors to hide (banners, dev tools)
 * @param {string[]} [o.args]       extra Chromium flags
 * @param {"light"|"dark"} [o.colorScheme]
 */
export async function session({
  out,
  address = "app.example.com",
  window: kind = "safari",
  title = "",
  storageState,
  hide = [],
  args = [],
  colorScheme = "light",
}) {
  fs.rmSync(out, { recursive: true, force: true });
  fs.mkdirSync(`${out}/frames`, { recursive: true });
  const LAYOUT = layoutOf(kind);
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || undefined,
    // Without the flag, screencast frames come at 1x whatever the context's deviceScaleFactor.
    args: ["--force-device-scale-factor=2", "--font-render-hinting=none", "--disable-lcd-text", ...GPU, ...args],
  });
  const ctx = await browser.newContext({ viewport: VIEW, deviceScaleFactor: 2, colorScheme, storageState });
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"]);
  await ctx.addInitScript((css) => {
    const add = () => document.head.appendChild(Object.assign(document.createElement("style"), { textContent: css }));
    if (document.head) add();
    else document.addEventListener("DOMContentLoaded", add);
  }, hideCss(hide));
  const page = await ctx.newPage();
  const cdp = await ctx.newCDPSession(page);

  const tl = { view: VIEW, layout: LAYOUT, mouse: [], clicks: [], camera: [], speed: [], cursor: [], marks: {}, frames: [] };
  let n = 0;
  let writes = Promise.resolve();
  cdp.on("Page.screencastFrame", (f) => {
    const file = `frames/${String(n++).padStart(6, "0")}.jpg`;
    tl.frames.push([f.metadata.timestamp, file]);
    writes = writes.then(() => fs.promises.writeFile(`${out}/${file}`, Buffer.from(f.data, "base64")));
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });

  const now = () => Date.now() / 1000;
  let pos = { x: VIEW.width * 0.62, y: VIEW.height * 0.7 };
  const sample = () => tl.mouse.push([now(), pos.x, pos.y]);

  const s = {
    page,

    /** Starts recording. Everything before it (navigation, login, loading) is off camera. */
    async start() {
      await page.mouse.move(pos.x, pos.y);
      await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: VIEW.width * 2, maxHeight: VIEW.height * 2 });
      await page.waitForTimeout(300);
      tl.marks.start = now();
      sample();
    },

    async stop() {
      sample();
      tl.marks.end = now();
      for (const span of tl.speed) span[1] ??= tl.marks.end;
      await page.waitForTimeout(300);
      await cdp.send("Page.stopScreencast");
      await writes;
      const secs = tl.marks.end - tl.marks.start;
      const fps = tl.frames.length / secs;
      console.log(`${out}: ${tl.frames.length} frames in ${secs.toFixed(1)} s (${fps.toFixed(1)} fps)`);
      if (fps < 10)
        console.warn("Under 10 fps: anything animated will judder. Check the GPU is on (chrome://gpu in the take's browser) before rendering.");
      fs.writeFileSync(`${out}/timeline.json`, JSON.stringify(tl));
      await renderAssets(browser, `${out}/assets`, LAYOUT, kind, kind === "terminal" ? title : address);
      await browser.close();
    },

    /** Glides the cursor (eased) to viewport CSS px. */
    async move(x, y, ms) {
      if (tl.cursor.at(-1)?.[1] === false) s.cursor(true);
      const from = { ...pos };
      const dur = ms ?? Math.min(1100, 380 + Math.hypot(x - from.x, y - from.y) * 0.9);
      const t0 = Date.now();
      for (;;) {
        const p = Math.min(1, (Date.now() - t0) / dur);
        pos = { x: from.x + (x - from.x) * ease(p), y: from.y + (y - from.y) * ease(p) };
        await page.mouse.move(pos.x, pos.y);
        sample();
        if (p >= 1) break;
        await page.waitForTimeout(12);
      }
    },

    async click() {
      tl.clicks.push([now(), pos.x, pos.y]);
      await page.mouse.down();
      await page.waitForTimeout(90);
      await page.mouse.up();
    },

    /** Glides to a point of the element (fractions fx/fy of its box, plus dx/dy px), and clicks if asked. */
    async to(locator, { fx = 0.5, fy = 0.5, dx = 0, dy = 0, ms, click = false } = {}) {
      await locator.waitFor({ state: "visible", timeout: 30000 });
      let b = await locator.boundingBox();
      await s.move(b.x + b.width * fx + dx, b.y + b.height * fy + dy, ms);
      // Polling lists re-render under the cursor: re-aim if the target moved meanwhile.
      const again = await locator.boundingBox();
      if (again && (Math.abs(again.x - b.x) > 2 || Math.abs(again.y - b.y) > 2)) {
        b = again;
        await s.move(b.x + b.width * fx + dx, b.y + b.height * fy + dy, 160);
      }
      if (click) await s.click();
      return b;
    },

    /** Clicks into a field and types at human speed. */
    async type(locator, text, { delay = 90 } = {}) {
      await s.to(locator, { fx: 0.3, click: true });
      await page.waitForTimeout(200);
      await locator.pressSequentially(text, { delay });
    },

    /** Camera target from now on: zoom z around viewport point (cx, cy). zoom(1) goes back. */
    zoom(z, cx = VIEW.width / 2, cy = VIEW.height / 2, dur = 1) {
      tl.camera.push([now(), z, cx, cy, dur]);
    },

    /** Zooms around an element's centre (shifted by dx/dy). */
    async zoomTo(locator, z = 1.5, { dx = 0, dy = 0, dur = 1 } = {}) {
      await locator.waitFor({ state: "visible", timeout: 30000 });
      const b = await locator.boundingBox();
      s.zoom(z, b.x + b.width / 2 + dx, b.y + b.height / 2 + dy, dur);
    },

    /**
     * Eased page scroll that puts an element `offset` px below the top of the viewport, or scrolls
     * to y. Headless capture runs at about 20 fps, so a scroll played at real speed judders: it is
     * recorded 3x slower and played back 3x faster, about 60 real frames a second.
     */
    async scroll(target, { ms = 1400, offset = 100 } = {}) {
      const slow = 3;
      const y =
        typeof target === "number"
          ? target
          : await target.evaluate((el, o) => el.getBoundingClientRect().top + window.scrollY - o, offset);
      const done = s.fast(slow);
      await page.evaluate(
        ([y, ms]) =>
          new Promise((resolve) => {
            const from = window.scrollY;
            const t0 = performance.now();
            const ease = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
            const step = (t) => {
              const p = Math.min(1, (t - t0) / ms);
              window.scrollTo(0, from + (y - from) * ease(p));
              if (p < 1) requestAnimationFrame(step);
              else resolve();
            };
            requestAnimationFrame(step);
          }),
        [y, ms * slow],
      );
      done();
    },

    /**
     * For a take that waits on something of unknown timing (a job, another take): keep recording
     * from start(), and once it happens, trim(ago) makes the video begin `ago` seconds before now.
     */
    trim(ago = 0) {
      tl.marks.start = now() - ago;
    },

    /** Shows or hides the pointer, as macOS hides it while you type; `move`/`to` show it again. */
    cursor(visible) {
      tl.cursor.push([now(), visible]);
    },

    /** Types into whatever has focus (a terminal), with the pointer hidden meanwhile. */
    async keys(text, { delay = 70 } = {}) {
      s.cursor(false);
      await page.keyboard.type(text, { delay });
    },

    /** Plays from now until the returned function is called at `speed`x. */
    fast(speed = 5) {
      const span = [now(), null, speed];
      tl.speed.push(span);
      return () => void (span[1] = now());
    },

    wait: (ms) => page.waitForTimeout(ms),
  };
  return s;
}

async function renderAssets(browser, dir, LAYOUT, kind, label) {
  fs.mkdirSync(dir, { recursive: true });
  const [sw, sh] = LAYOUT.scene;
  const html = fs
    .readFileSync(`${HERE}/window.html`, "utf8")
    .replaceAll("KIND", kind)
    .replaceAll("SCENE_W", sw)
    .replaceAll("SCENE_H", sh)
    .replaceAll("WIN_X", LAYOUT.window[0])
    .replaceAll("WIN_Y", LAYOUT.window[1])
    .replaceAll("VIEW_W", VIEW.width)
    .replaceAll("WIN_H", VIEW.height + LAYOUT.toolbar)
    .replaceAll("TOOLBAR", LAYOUT.toolbar)
    .replaceAll("RADIUS", LAYOUT.radius)
    .replaceAll("LABEL", escape(label));
  const page = await browser.newPage({ viewport: { width: sw, height: sh }, deviceScaleFactor: 2 });
  for (const layer of ["shadow", "chrome", "border"]) {
    await page.setContent(html.replace("LAYER", layer));
    await page.screenshot({ path: `${dir}/${layer}.png`, omitBackground: true });
  }
  await page.setViewportSize({ width: 96, height: 120 });
  await page.setContent(CURSOR);
  await page.screenshot({ path: `${dir}/cursor.png`, omitBackground: true });
}
