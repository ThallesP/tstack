---
name: improve-skills
description: Review recent Claude Code and Codex sessions and improve the tstack skills from evidence. Commands and scripts agents keep writing by hand become skill scripts, corrections Thalles repeats become skill rules, recurring workflows with no skill become skill proposals. Commits straight to main on ThallesP/tstack, never a PR. Runs daily from a T3 scheduled task. Usage: /improve-skills [--since <ISO time>]
---

# Improve skills

`S=~/.agents/skills/improve-skills/scripts`. tstack lives at `/work/tstack` (`github.com/ThallesP/tstack`, **public**). That checkout is what every harness loads, so never edit it in place. Work in a worktree, push to `main`, then fast-forward the checkout.

## 1. Sync the live checkout

If `/work/tstack` is on `main`, `git -C /work/tstack pull --ff-only` and run `/work/tstack/install.sh`, so changes merged since the last run and any new skills go live. Uncommitted changes there are another session's work that never got committed. Untouched for 12 hours (`find <path> -mmin -720` prints nothing) and no claude/codex process with its cwd in `/work/tstack` mid-turn: syntax-check its scripts, check it against "The repo is public" in step 5, commit it as-is in `/work/tstack`, one commit per skill, and push to main. Fresher ones stay: never stash or discard them. They don't stop this run, since you commit from a worktree; `pull --ff-only` refuses only when a commit touches the same files. If it is on another branch, still push to main, but don't pull.

## 2. Digest the sessions

```bash
python3 -I $S/digest.py            # since the last review (24h on first run)
python3 -I $S/digest.py --since 2026-10-01T00:00:00Z
```

It prints JSON with the digest path and a `started` time. Keep `started` for step 7. With `"sessions": 0`, skip to step 7.

Read the whole digest. It has:
- the skills used in the window;
- commands and inline scripts agents ran by hand in 2+ runs (a run is a session on one day, so each day of a scheduled thread counts), counted over the last 14 days and shown only if they came back inside the window (plain reads, lone skill-script calls and JSON heredocs are left out);
- every session in the window that has messages or skills (the rest are only counted), with Thalles's messages and the tail of the agent reply each one answered.

Each session names its log file. When a message needs more context, grep the log around it. Don't read whole logs. Sessions that ran this skill are excluded.

## 3. Find candidates

Read the SKILL.md (and scripts) of every tstack skill the evidence touches before proposing a change to it.

1. **Hand-rolled commands and scripts.** If agents rebuild the same command or script during a skill's work, it becomes a script in that skill's `scripts/` (or an option on an existing one), plus one line in SKILL.md saying when to run it. If the repeat belongs to a project rather than a skill (starting Keel's dev servers, a repo's test setup), it goes to that project (item 5) instead.
2. **Corrections during a skill run.** When Thalles redirects an agent that was following a skill, fix the instruction the agent followed, or add the missing one.
3. **Instructions that failed.** A wrong path, a script error, a step agents skip every time. Fix it so it can't fail the same way, preferably with a check in a script rather than more text.
4. **Workflows with no skill.** The same kind of work in 3+ sessions on 2+ days with no skill. Draft the skill when the evidence shows the steps clearly. Otherwise, and for any change one session short of the bar, append it with its evidence to `~/.local/state/tstack/improve-skills-candidates.md`; read that file every run, and act once the evidence adds up.
5. **Corrections outside tstack.** Thalles doesn't read the reply, so act on them instead of listing them. His own tooling and config (`~/.local/share/*` scripts like the overnight supervisor, `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` for corrections that hold in every project): fix it directly, the same bar applies. Timers run those scripts every minute, so edit a copy, `bash -n` or `py_compile` it, then `mv` it over the original. Product repos (Keel): don't edit or open PRs. Memory is off in Claude and Codex (Thalles turned it off on 2026-12-09), so a memory file reaches no one. A rule about how code is written goes to `code-like-thalles`; anything else goes to the candidates file.

## 4. Apply the bar

A change needs two independent sessions (two days of one scheduled thread count), or one explicit correction from Thalles. One odd session is an anecdote. Every change names its evidence (session id, time, and the command or a short quote) in the private log of step 5.

Skills that came from upstream (the "From Theo" table in the README) stay as he wrote them so his updates merge cleanly: a preference about one of them goes to `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` instead.

Prefer tightening or deleting text over adding it. Match the skill's existing voice: short, concrete sentences. Never copy secrets, tokens, keys, customer data, log dumps or anything step 5 calls private into a skill. This skill may improve itself too.

## 5. Commit in a worktree

```bash
git -C /work/tstack fetch origin
git -C /work/tstack worktree add --detach /work/tstack/.worktrees/improve-<date> origin/main
```

Run every script you add or change once for real, or at least `bash -n` / `python3 -m py_compile` it with a sample input. One commit per change, whose message says only what changed and why, in general terms.

**The repo is public.** Files and commit messages never carry session ids, quotes from his sessions, employer, client or product-internal names, hosts, IPs, account names or anything personal. A skill that needs such a value reads it from `~/.config/<skill>/`. The evidence goes to `~/.local/state/tstack/improve-skills-log.md` instead: append the short sha, the session ids, times, and the command or quote. Before pushing, read the full output of `git log -p origin/main..HEAD` for this.

## 6. Land it

Every change goes straight to main, including ones to what a skill posts, approves or merges under Thalles's account (he said so on 2026-10-29). Never open a PR:

```bash
git -C /work/tstack/.worktrees/improve-<date> push origin HEAD:main   # rejected? git pull --rebase origin main, re-check, push again
git -C /work/tstack pull --ff-only
/work/tstack/install.sh
```

Never force-push.

Remove the worktree when done: `git -C /work/tstack worktree remove /work/tstack/.worktrees/improve-<date>`. When nothing passes the bar, commit nothing.

## 7. Mark the review done

```bash
python3 -I $S/digest.py --mark --at <started>
```

Use the `started` time from step 2, so sessions that ran during the review are seen next time. Mark even when there was nothing to change. Don't mark if the run failed midway.

**Reply.** Nobody reads it; the private log is the record. One line per commit (short sha, what changed) and one line per change outside tstack (file). With no changes, say so in one line.
