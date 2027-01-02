---
name: tick-wake
description: "Run a recurring tick script outside the agent and wake its T3 thread only when the script prints something, so idle ticks never land in the thread's context. A systemd user timer runs the script; new output lines go to the thread through a webhook scheduled task bound to it, or straight to a thread with `t3 thread send`, and a line can name its own thread (`@<threadId> …`). Use when setting up any recurring /<skill> tick (monitoring jobs) instead of an interval scheduled task, and when a woken turn finishes (`done`). Usage: tick-wake.sh setup|run|done|last|status|remove"
---

# tick-wake

An interval scheduled task makes the agent take a turn on every tick, even when the script has nothing for it, and each idle turn re-reads the whole thread. tick-wake moves the loop out of the agent: a systemd user timer runs the tick script, and the thread only gets a turn when the script printed a line it hasn't been given yet.

Script: `W=~/.agents/skills/tick-wake/scripts/tick-wake.sh`. Config in `~/.config/tick-wake/<name>.json` (holds the webhook token, mode 600), state in `~/.local/state/tick-wake/<name>/`, units `tick-wake-<name>.{service,timer}` in `~/.config/systemd/user`.

## Set one up

The job wakes one thread, its own. Two ways to reach it:

- **Thread** (simplest, no task): `$W setup <name> --thread <threadId> --prompt '/<skill> tick' --script <tick script> --every 10min`. Each wake-up is `t3 thread send <thread>` with the prompt, a blank line, then the lines.
- **Webhook task**: a webhook task bound to the thread, whose prompt is the command plus `{{body}}`, e.g. `/<skill> tick` then a blank line, then `{{body}}`. Create it with `schedule_task` (`schedule: {type: "webhook"}`, from the thread that should be woken), or turn an existing interval task into one with `update_scheduled_task` (same `scheduledTaskId`, new `schedule` and `prompt`; the bound thread stays). Then `$W setup <name> --task <scheduledTaskId> --script …`; it reads the task's webhook token from T3's DB (the MCP only shows the URL with T3 Connect).

Both take `[--match '<regex>'] [--timeout <seconds>]`, write the config and units, and start the timer (first run a minute later). `--match`: only lines matching it wake the thread (for scripts that also print status lines); `$W last <name>` shows the full output. `$W status <name>` after the first run. If the user asks to keep the monitoring thread out of the inbox until there is news, snooze it with no end date after setup and unsnooze it when a tick produces an update to share.

A job shared by several threads (one tick, items owned by different threads) gets a dedicated thread of its own, never the thread that happened to set it up, and its script routes each line: a line `@<threadId> <text>` goes to that thread (the top-level one; its own inbox, sent and snoozes), every other line to the job's thread. When the routed thread is deleted or archived, its lines go to the job's thread as `(thread <id> is gone) <text>`.

The script must print one line per thing the agent has to act on and nothing else on stdout. A non-zero exit or a timeout becomes a `TICK_FAILED exit=<n>: <last stderr line>` line, so a broken tick doesn't fail in silence.

## A dead destination

When the job's own webhook task answers 404 (deleted) or its thread is deleted or archived, the lines are held, `$W status` shows a `DEAD:` line and the timer unit fails (`systemctl --user --failed`). Tell Thalles, or fix it from the thread that owns the job. Never "fix" it by creating a task in your own thread and running setup with it: every line of the job, including other threads' work, would wake you from then on.

## When you are woken

The lines are in the prompt, after the command. Handle them as the skill says, then end the turn with:

- `$W done <name>`: you handled them. It clears only your thread's lines (it finds your thread through `T3CODE_THREAD_ID`). Lines that arrived meanwhile wake the thread again right after this turn. A line the script keeps printing (a state, not an event) wakes you again on the next run, so only call `done` once it's actually handled.
- `$W done <name> --snooze 2h [<prefix>]`: some line is a wait you can't act on yet (a release still building, a known stall). Those exact lines (or only the ones starting with `<prefix>`, e.g. `RELEASED`) stay quiet for that long; if their text changes, they wake you right away. Several prefixes go in one call (`done <name> --snooze 12h DISK_FULL --snooze 2h BIG_PROC`): `done` clears the turn's lines, so a second `done` snoozes nothing.

Without a `done`, the lines are delivered again after an hour.

## Notes

- The timer runs from the systemd user manager (linger is on), with PATH `~/.local/bin`, `~/.fly/bin` (flyctl), the fnm default node, `~/.cargo/bin` and the system dirs. The script inherits nothing else from a shell.
- T3's address comes from `~/.t3/userdata/server-runtime.json` on every run (its port moves). While T3 is down, lines wait in the inbox and go out on the next run. After an hour with nothing delivered, `$W status` shows `STUCK:` with the last send error and the unit fails: check that T3 is up and `~/.t3/bin/t3 thread send` works (it wraps `~/Applications/T3-Code.AppImage`, which another app's updater once overwrote).
- Run a tick now: `systemctl --user start tick-wake-<name>`. The unit is oneshot, so the command returns once the tick has run and `$W last <name>` already shows its output: no `sleep` in between.
- `$W remove <name>` stops the timer and deletes its units and config; turn the T3 task back to an interval or delete it yourself.
- Logs: `journalctl --user -u tick-wake-<name>`.
