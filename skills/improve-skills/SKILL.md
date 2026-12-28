---
name: improve-skills
description: "Dreaming: a nightly job reads what Thalles typed to his agents, finds where he corrected them, repeated himself or got annoyed, and proposes up to 5 small edits to CLAUDE.md or a skill, each backed by his exact words and judged by a second model. It never applies anything: in the morning he approves or denies each diff, and a denial never comes back. Usage: /improve-skills (the night run) | /improve-skills review (show the diffs and ask) | \"approve P3, deny P4\""
---

# Improve skills

`S="python3 -I $HOME/.agents/skills/improve-skills/scripts/dream.py"`

Two scheduled runs: `/improve-skills` at 4am his time and `/improve-skills review` at 9am. The script reads T3 Code's database, where each message says whether a person typed it, and removes secrets before you see anything. Read his messages only through it, never from the raw database or session logs.

**Never apply an edit he hasn't approved.** At night, don't touch CLAUDE.md, a skill or any other file outside `/tmp`.

## Night run

1. **Collect.** `$S collect` prints the digest path and a `started` time; keep it for step 5. With `"messages": 0`, go to step 5. Read the whole digest: what he denied before, what already waits for him, and every message he typed with the end of the agent reply before it.

2. **Find the patterns.** Every spot where he
   - **corrected** the agent: undid, redirected or rejected what it did;
   - **repeated** himself: asked again for something he already said, in this thread or another. Check with `$S grep '<regex>' --days 30`;
   - got **annoyed**.

   A new request, a change of mind or a preference about one screen is not a pattern. When the digest isn't enough to tell, `$S context <message id>` prints the conversation around it.

3. **Propose.** One small edit per pattern. Read the target first. If a rule already covers it, agents ignored that rule: sharpen or shorten it rather than adding a second one. Prefer replacing text to adding it, and write the rule so it holds in the next task, not only the one he was in.
   - `skills/<name>/….md`: the default, one of his own skills. Design goes to `design-like-thalles`, code to `code-like-thalles`. This repo is public: no quotes from him, employer, client, host or account names, or anything personal, in `title` or `new`.
   - `CLAUDE.md`: the last resort, he keeps it very slim. Only when he was clearly annoyed and no skill fits. Shorten or replace what is there; the script refuses more than 150 added characters. It applies to `~/.codex/AGENTS.md` too.
   - A rule for one product repo has no target here. Leave it out. When several patterns need a skill that doesn't exist, name it in the step 5 reply instead.

   Write them to `/tmp/dream-<date>.json`, then `$S propose /tmp/dream-<date>.json`:

   ```json
   [{
     "title": "say what changed in plain words, it becomes the commit message",
     "target": "CLAUDE.md",
     "pattern": "corrected",
     "old": "exact text to replace, found once in the file; empty to append",
     "new": "the replacement",
     "why": "one sentence: what went wrong and how this prevents it",
     "evidence": [{"message": "<message id>", "quote": "his exact words"}]
   }]
   ```

   It refuses what has no exact quote, was denied before, isn't small, or could leak something. Fix a refusal only when the proposal is really sound; never reword a denied one to get it through. No patterns is a good night: go to step 5.

4. **Judge.** A model from another provider scores them, never you. `delegate_task` with `role: "review"`, `target: {"providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": {"reasoningEffort": "high"}}` and the task `Read <brief path> and do what it says. Reply with only the JSON.` End your turn; its result wakes you. Save the JSON as it came to `/tmp/dream-<date>-verdict.json` and run `$S judge <file>`, which takes over any wording the judge narrowed and keeps the best 5. If Codex can't run, use the `antigravity` provider's `gemini-4-neon`. If neither can, stop without marking, so tomorrow's run covers today too.

5. **Mark.** `$S mark --at <started>`. Reply in one line: how many wait for the morning. Don't ask him anything at night.

## Review

1. `$S show`. With `nothing pending`, say so in one line and settle the thread (`t3_thread_organize`).
2. Send each proposal as printed, one `send_to_user` per proposal: the diff, his quotes, the judge's line.
3. Ask with the question tool, one question per proposal (4 per call, so a fifth takes a second call): `P3: <title>?` with **Approve** and **Deny**. Wait as long as it takes.
4. `$S approve P3 P5`, then `$S deny P4 --reason "<his words, if he gave any>"`. Approving applies it: CLAUDE.md and AGENTS.md on this machine, skills as a commit pushed to main. When he wants it worded differently, that is not an approval yet: write the new text to a file, `$S revise P3 <file>`, show him the new diff and ask again.
5. No answer means it stays pending for the next morning. If he answers later in plain text, do step 4 then.

Reply with one line per decision. `~/.local/state/tstack/improve-skills/log.jsonl` keeps every proposal, verdict and decision, and `backups/` the files from before each CLAUDE.md edit.
