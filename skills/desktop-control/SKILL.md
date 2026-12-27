---
name: desktop-control
description: Computer use for Claude and Codex on Linux. See and drive Thalles's real GNOME desktop (Wayland, display :0), which neither agent can do natively — read any window's accessibility tree and press, focus or fill its controls by ref, take screenshots, click, type, press keys, open URLs in his signed-in Firefox, bring up or launch apps. Sessions take turns on the real desktop; for plain web pages `browse` gives each agent a private headless Firefox with his cookies that runs alongside the others. Use whenever something needs his browser or a GUI and he should not have to click it himself, e.g. approving npm 2FA / passkey links (`npm publish`, `npm trust`, `npm login`), web logins, OAuth consent screens, a step only a web dashboard can do (attach a repo for auto-deploys, install a GitHub app, read a provider's usage page), or checking what is on his screen.
---

# Desktop control

`D=~/.agents/skills/desktop-control/scripts/desk`

The loop is **look, act, look**. Never chain blind clicks.

Look with the **accessibility tree** first. `$D tree` lists the active window's controls as text, one per line, with a ref, the role, the name, the value and the state, and the screen point to click:

```
w1 Firefox "npm | Sign In — Mozilla Firefox" @67,32 1853x1048 active
e29 combo box "Search with Google or enter address" = "npmjs.com/login" collapsed 927,96
e41 entry "Username" focused 960,410
e42 password text "Password" 960,470
e43 button "Sign In" 960,540
```

Act on a ref: `$D do e43` presses it through the app itself (no mouse, works even when the window is covered), `$D set e41 "text"` fills a field, `$D click e43` moves the real mouse there. A tree is usually cheaper than a screenshot, you can `find` in it, and its names and click points are exact where reading them off a screenshot is a guess.

Take a **screenshot** when the tree can't tell you: to check how something looks, for canvases and images, for Chromium and Electron apps (Discord, T3 Code, Slack, VS Code), which expose nothing unless launched with `--force-renderer-accessibility`, when `tree` says "no controls exposed", or when it says the app "exposes no accessibility tree" (it started before `desk start` turned accessibility on; Firefox shows up after its next start). Screenshots are 1920×1080 and the image pixels are the click coordinates. Open the PNG with Read (Claude) or view_image (Codex).

| Command | What it does |
| --- | --- |
| `$D windows` | Every window, topmost first: `w1 Firefox "title" @x,y WxH active`. |
| `$D tree [WINDOW] [--text] [--all]` | The window's controls as refs `e1, e2, …` with screen click points. WINDOW is `w2`, or part of an app name or title (`firefox`, `calc`, `shell` for the top bar and system dialogs); default is the active window. `--text` adds paragraphs and labels so you can read the page. `--all` adds what is scrolled out of view. |
| `$D find TEXT [WINDOW]` | Only the controls whose name, value or text contains TEXT, offscreen ones too. Cheaper than a whole tree when you know what you're after. |
| `$D do REF [ACTION]` | Runs the control's own action (press, click, toggle, jump, …). Works on offscreen controls, no scrolling needed. |
| `$D set REF "text"` | Replaces a field's text. If the page doesn't react (some web forms only listen to key presses), `$D click REF`, `$D key ctrl+a`, then `$D type`. |
| `$D focus REF` | Moves keyboard focus to the control. |
| `$D raise APP` | Brings up an open app's window, or launches it, through the Activities search (Super, type, Enter). |
| `$D start` | Checks that the screenshot portal answers (and restarts it if it is hung), grants screenshot permission, starts `ydotoold`, and sets the mouse to flat accel so absolute moves land exactly, then prints `windows`. Run it first; no separate `windows` call needed. |
| `$D shot [-w WINDOW] [out.png]` | Saves a screenshot under `/work/.claude-scratch/desk/shots/` and prints the path. Open the file. `-w firefox` keeps only that window: a smaller image, and his other apps stay out of it. Its pixels are offset by the window origin it prints, so add that before a `click X Y`. |
| `$D click X Y [left\|right\|double]` | Clicks at screen pixel X,Y. `$D click e12` clicks the middle of a ref. |
| `$D key ctrl+l enter` | Presses one or more key combos in order: ctrl, shift, alt, super, letters, digits, enter, esc, tab, space, backspace, arrows, f5. |
| `$D type "text"` | Types into the focused field. |
| `$D paste [file]` | Copies the file (or stdin) to the clipboard and presses Ctrl+V. Use it for multi-line text, accents or emoji: `type` presses Enter at each newline (which sends a chat message) and drops what a US keyboard cannot type. Write the text to a file first. |
| `$D open URL` | Opens the URL in a new tab of the focused Firefox (Ctrl+T, type, Enter). |
| `$D -l 3 click X Y` | Any action (`click`, `key`, `type`, `paste`, `open`, `move`, `raise`, `do`, `set`, `focus`) followed by a 3 s wait and a `shot`, so act-then-look is one call. `-t 3` looks with a `tree` of the active window instead. Use them instead of `$D click X Y; sleep 3; $D shot`. |
| `$D stop` | Restores mouse accel, stops `ydotoold`, and revokes the screenshot permission, then hands the desktop to the next agent. Always run it when done. |

## Two agents at once

His desktop is one screen, one mouse and one keyboard, so only one agent session drives it at a time. `desk` takes turns on its own. The first action takes a lease that each action renews for 90 s, and `stop` gives it back. Another session's actions wait for it (up to 3 min) instead of clicking into the other agent's window. Once you get the desktop after someone else used it, your next action exits 3 until you look again with `shot`, `tree`, `find` or `windows`, because the screen you remember may be gone.

For anything that is just a web page, use the private browser instead, so you never have to wait:

`B=~/.agents/skills/desktop-control/scripts/browse`

`$B start` launches a headless Firefox of your own (Playwright's build) signed in with a copy of his cookies. It stays up between calls, so refs, tabs and logins carry over. `$B stop` deletes the profile, which matters because it holds his cookies. If your session ends without `stop`, the browser notices within 15 s, shuts down and deletes the profile.

Look with `$B snap`: the page's accessibility tree with refs, the same format as Playwright MCP:

```
- textbox "Email" [ref=e12]
- button "Continue" [ref=e14] [cursor=pointer]
```

Act on refs, or on any Playwright selector (`'text=Continue'`, `'role=button[name="Continue"]'`, `'#email'`):

| Command | What it does |
| --- | --- |
| `$B open URL` / `$B url` | Goes to the URL / prints where the page is. |
| `$B snap [SELECTOR] [--depth N]` | The tree with refs. A whole page can run to 20 KB, so scope it (`$B snap main`, `--depth 4`) or pipe it through `grep`. A ref with a frame prefix (`f1e12`) is normal after a navigation. |
| `$B click REF\|SELECTOR [right\|double]` | Clicks the element (Playwright scrolls to it and waits until it can be clicked). `click X Y` clicks page pixels from a `shot`. |
| `$B fill REF\|SELECTOR "text"` | Replaces a field's value. `type "text"` and `key ctrl+a enter` type into whatever has focus. |
| `$B run 'JS'` | Runs Playwright code with `page`, `context` and `browser` in scope, and prints what it returns (`console.log` prints too). A bare expression returns itself: `$B run 'await page.title()'`. For more than a line, `$B run - <<'EOF'` from stdin. Use it for anything the verbs don't cover: `getByRole`, `waitForURL`, reading values, several steps in one call. |
| `$B tabs` / `$B tab N` | Lists the tabs (`*` marks the one commands act on) / switches. A popup or `target=_blank` link becomes the current tab on its own. |
| `$B scroll DY [X Y]`, `$B upload FILE [REF]`, `$B wait "text" [seconds]` | Scroll the wheel; fill a file input (searches every frame when no REF is given, because Teams and Google hide it in an iframe); wait for text instead of sleeping. |
| `$B shot [out.png]` | The page only, no browser bar, 1920×1080; its pixels are `click X Y` coordinates. |
| `$B -l 2 …` / `$B -t 2 …` | Act, wait, then `shot` / `snap`, in one call. |

A stale ref fails at once with "not on the page any more": `snap` again. Other failures print Playwright's reason (a timeout waiting for the selector, an element covered by another) and exit 1.

- It sees sites where he stays signed in. Sign-ins that live only in a session cookie (Microsoft/Teams on 2026-10-27) ask for the password again. Get it with `request_secret`, never in chat. Container tabs and partitioned cookies don't come along.
- It has no Bitwarden, so passkeys and npm 2FA still need the real desktop.

## Rules

The first five are about the real desktop (`desk`); the last three hold for `browse` too.

- **`desk` refs last until the window changes.** After a page loads, a dialog opens or a list re-renders, `do` exits 4 with "is gone": run `tree` or `find` again. Each `tree` or `find` replaces your refs.
- **Before clicking or typing, put the window in front.** `do`, `set` and `focus` reach a covered window, but the mouse and keyboard only reach the top one. `$D windows` shows the stacking; `$D raise firefox` brings it up (the dock icon at about 33,64 works too). If any dialog covers the screen, read it before dismissing it. Ubuntu crash reports: Continue. Stale "Allow apps to take screenshots?" prompts from an earlier run: Deny.
- **Open links with `$D open`, not `firefox --new-tab` / `xdg-open`.** The snap launcher can hang forever.
- **Never `pkill -f`.** It matches and kills your own Bash shell. Use `kill $(pgrep -x name)`.
- **Hangs come from the portal.** If `shot` times out, run `$D start` again; it restarts `xdg-desktop-portal` when it stops answering. An unanswered permission dialog on his screen wedges the portal for every later call.
- **Stay in scope.** Only touch the tab or window you opened. He has personal tabs open: don't read them out or click into them. Close your tab with Ctrl+W when done.
- **Do the dashboard step yourself.** When a task he asked for hits a step that only a web dashboard can do (the CLI or API refuses it), do it here. Don't write him the click path, and don't ask "want me to open it?" first. Ask only when the step adds something he didn't ask for: a payment, a deletion, access for someone new. A sign-in on the way is part of the step: Bitwarden fills the login, and a 2FA code he receives (Apple's SMS) comes through `request_secret`. Never hand him the sign-in.
- **Don't send him links to click.** This skill exists so he doesn't have to. If he asks for the link anyway, he is on his Mac, not this desktop, so a `localhost` URL won't open: send where it redirects (`curl -s -o /dev/null -w '%{redirect_url}\n' <url>`).

## npm 2FA (publish, trust, login)

npm prints `https://www.npmjs.com/auth/cli/<id>` and polls for about 5 minutes. Run the npm command detached (`setsid nohup script -qfc '<cmd>' log`), grep the log for the URL, then:

1. `$D open "$url"`, wait 4 s, then `shot`. You should see "Two-Factor Authentication / Security key".
2. Tick **"Do not challenge npm publish, npm trust … for the next 5 minutes"** (checkbox at about 801,628). This lets every later publish in the batch go through without another prompt.
3. Click **Use security key** (about 993,711). Bitwarden's "Log in with passkey?" popup opens.
4. Click his **npmjs.com** passkey row (about 966,433), wait 4 s, then `shot`. You should see "Authentication Successful".
5. `$D key ctrl+w`, then watch the log for the next URL (there usually isn't one inside the 5-minute window).

If the log shows `E404 … /-/v1/done?authId=` the link expired: rerun the command for a fresh one. Verify publishes with `curl -s -H 'Cache-Control: no-cache' https://registry.npmjs.org/<pkg>/<version>`; the CDN lags a minute or two.

## Bitwarden

Which item to use for a site is in `~/.config/desktop-control/accounts.md`. Pick it from the inline menu on the username field (Ctrl+Shift+L can fill the wrong account). Ctrl+Shift+Y opens Firefox Downloads, not Bitwarden.

When several items match a site (staging and production of one service), the inline menu's order changes between visits: pick the item by its name, never by its place in the list, and take the TOTP code from that same item. A rejected password or code means you filled the wrong item, not that the vault is out of date. He signs in with it fine.

## App stores

- **Play Console** works in `browse`. He has more than one Google account, so check which developer `/u/0/` and `/u/1/` open.
- **App Store Connect** needs `desk`: `browse` doesn't carry the Apple session and lands on `/login`. When Apple texts a code, get it with `request_secret` (`delivery: "file"`), then trust the browser so later sign-ins skip it.
