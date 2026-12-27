---
name: screen-demo
description: Record a polished demo video of any web app, Screen Studio style — the real app in a macOS Safari window (or a Terminal window for CLI and coding-agent segments, joined with crossfades) on a gradient wallpaper, smooth cursor with click pulses, eased zooms, fast-forwarded loading. Scripted with headless Playwright (no display needed), composited with OpenCV + ffmpeg into a 1440p60 MP4. Use when asked for a demo, promo, feature or walkthrough video / screen recording of a web UI.
---

# Screen demo

`S=~/.agents/skills/screen-demo/scripts`, `PY=~/.agents/skills/screen-demo/.venv/bin/python`. Run `$S/setup.sh` once (idempotent; needs node and ffmpeg).

How it works: a **take** is a short Playwright script that drives the app through `recorder.mjs` (page 1280×740 at 2×, so zooms stay sharp). `compose.py` turns the take into the video.

## Steps

1. **Story and data.** Pick 3–5 beats of the new thing only, 15–30 s total. Setup and the old way of doing it stay off camera ("remove the first part of running manually, just show the new feature"). Make sure the app shows realistic data (seed it, generate traffic): empty states make dull demos.
2. **Scout.** `node $S/scout.mjs --out /tmp/demo/scout https://app/ https://app/page` saves full-page screenshots (`--mobile`, `--dark`, `--width`). Pick stable locators (role, text, label, title) and note dev overlays to hide. A script of your own lives in `/tmp` and imports `{ chromium, devices }` from `$S/pw.mjs`: a bare `"playwright"` import fails, and nothing gets written into the skill directory.
3. **Write the take.** `sed "s|__S__|$S|" $S/take.example.mjs > /tmp/demo/take.mjs`, then edit. Everything before `s.start()` is off camera (navigation, login, waiting).
4. **Record.** `node /tmp/demo/take.mjs`. Takes as long as it plays; re-recording is cheap. It prints the capture rate: the recorder turns on the GPU when the machine has one, and under 10 fps a take looks laggy and fake ("that video is lagging as hell"), so find out why before rendering.
5. **Look before rendering.** `$PY $S/compose.py /tmp/demo/take sheet.jpg --sheet 2` makes a contact sheet (a frame every 2 s); `--still 12.5 f.png` renders one frame full size. Open the images and check zoom framing, cursor rest points, and that the data looks right. Fix the take, record again.
6. **Render.** `$PY $S/compose.py /tmp/demo/take demo.mp4` → 2560×1440@60, about 2 s of rendering per second of video. `--size 1920x1080` for a smaller file, `--wallpaper img.jpg` for your own background, `--accent '#hex'` for the click ring.
   On GitHub (a README, PR or issue), ship this MP4, never a GIF: a GIF lags even at 50 fps ("still way too bad, … as it was on the .mp4"). Get a `github.com/user-attachments` URL with desktop-control's `browse`: open `https://github.com/<owner>/<repo>/issues/new`, click "Paste, drop, or click to add files" with a `filechooser` handler, `setFiles` the MP4, wait for the URL in the Markdown textarea, never submit the issue. A bare URL on its own line renders as a player.

7. **Post to X (only when the user gave the post text).** Save their text verbatim to a file, render a 1080p copy (`--size 1920x1080`), then `node $S/post-x.mjs demo-1080.mp4 text.txt --dry-run` and look at the screenshot (`/tmp/post-x.png`): text and the uploaded video. Then the same command without `--dry-run`; it prints the post URL. Text from the user plus "post it" is the go-ahead: they may be asleep, so do not wait for another confirmation. Never edit their text; mention typos you noticed in the final message instead. On failure, do not retry blindly (a post may have gone out): check their profile first.

## Recorder API

| Call | Does |
|---|---|
| `session({ out, address, storageState, hide, colorScheme, args })` | Launch. `out` is the take dir; `address` is the fake URL bar text (default `app.example.com`); `args` extra Chromium flags |
| `session({ out, window: "terminal", title })` | A dark Terminal window instead of Safari, for a web terminal (`ttyd`) |
| `s.page` | The Playwright page: `goto`, locators, `evaluate` |
| `await s.start()` / `await s.stop()` | Begin / end recording |
| `await s.to(locator, { click, fx, fy, dx, dy, ms })` | Glide the cursor to the element (`fx`/`fy` = fraction of its box), click if asked |
| `await s.type(locator, text)` | Click into a field and type at human speed |
| `await s.keys(text)` / `s.cursor(false)` | Type into whatever has focus (a terminal) with the pointer hidden, as macOS does; the next move shows it |
| `await s.move(x, y, ms)` / `await s.click()` | Raw cursor, viewport CSS px |
| `await s.scroll(locator \| y, { ms, offset })` | Eased page scroll, element `offset` px (100) below the top. Recorded 3× slow and played 3× fast, because headless capture runs at ~20 fps and a real-speed scroll judders. Never scroll with `page.mouse.wheel` or `window.scrollTo` on camera |
| `await s.zoomTo(locator, 1.5)` / `s.zoom(z, cx, cy)` | Camera eases to that zoom; `s.zoom(1)` back to the full window |
| `const done = s.fast(5); …; done()` | Play that stretch 5× faster (wrap every network wait in one) |
| `await s.wait(ms)` | Hold |
| `s.trim(ago)` | The video starts `ago` s before now: record from `start()`, cut once an event of unknown timing happens |

## Several takes

One take per window. Render each with `compose.py` (same size and wallpaper), then `$PY $S/join.py demo.mp4 a.mp4 b.mp4 c.mp4` crossfades them (0.4 s): the window keeps its place, so a fade reads as switching apps.

- **A terminal.** Serve one with `ttyd -p 7690 -i lo -W -t rendererType=dom -t fontSize=15 -t 'fontFamily=JetBrains Mono' bash` (start it under `env -i` so the shell does not inherit yours) and record it with `window: "terminal"`. The DOM renderer makes lines locators: `page.locator(".xterm-rows > div", { hasText })`. `window.term.paste(text)` pastes like Cmd+V (bracketed paste); add padding to `#terminal-container` and dispatch `resize`.
- **A coding agent on camera.** Run the real thing and fast-forward it (`s.fast(30)`): detect "busy" from its status line, record its whole run, zoom on its summary at the end. Pre-accept first-run dialogs off camera.
- **Something that happens elsewhere meanwhile** (a dashboard filling up while the agent works): a second `session()` in the same script, started together, waiting for the change, then `trim()`.

## Posting to X

`post-x.mjs` uses the X session of the user's Firefox: it copies the `x.com` cookies from the profile (`FIREFOX_PROFILE`, else the first profile found under snap, `~/.mozilla` or macOS) into headless Chromium. Nothing to log in, no window, and the running Firefox stays untouched. It checks that the composed text equals the file, waits for the upload to finish (Post stays disabled until then), and fails with a screenshot if Post never enables (an upload stuck, or text over the limit: more than 280 characters needs Premium). Prints one JSON line, `{"ok":true,"url":…}`.

## Tips

- Keep it moving. Holds of 300–600 ms between actions, 1.5 s on what the viewer must read, no repeated clicks to make a point, no dead time at either end. Thalles reads a slow take as wasted time ("make the clicking faster", "you take too much time in some places").
- Zoom only when something small matters (a number, a row, a panel): 1.3–1.7×, held at least 1.5 s, then `s.zoom(1)`. Moving the cursor while the camera moves looks natural.
- Always glide with `s.to()`. Rest the cursor next to what the viewer should read, not on it.
- Hover states are real: the cursor is the actual mouse, so tooltips and highlights show up.
- `s.to()` re-aims if the target moved (lists that re-render while polling).
- Scrollbars and common dev overlays (TanStack devtools, Next.js indicator) are hidden; add selectors with `hide`.
- Before sharing, check the frames for secrets, internal IPs, real customer data and account names. The address bar never shows the real URL.
