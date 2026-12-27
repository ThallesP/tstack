---
name: improve-dictation
description: Make Thalles's speech to text better from his own dictation history. Reads recent takes on his Inlay server (Parakeet speech, LLM cleanup), finds words it keeps mishearing (names, jargon, product names) from what the proofreader fixed and from context, and adds dictionary aliases, new terms, or cleanup-prompt examples, with a collision check, a backup and a changelog for every save. Runs daily from a T3 scheduled task. Usage: /improve-dictation [--since <ISO time>] | revert
---

# Improve dictation

`S=~/.agents/skills/improve-dictation/scripts`. Thalles dictates on his Mac with [Inlay](https://github.com/davis7dotsh/inlay). The Mac app only records. The server owns the dictionary, the cleanup prompt and every take's history.

## The server

- Where it runs, how to reach it and how to rebuild it: `~/.config/improve-dictation/server.md`.
- It runs a fork at API version 2, not upstream's 4. The routes this skill uses (`/v1/preferences`, `/v1/generations`) are the same.
- Each take is processed in this order: Parakeet, mechanical cleanup, **dictionary**, the proofreader (an LLM through OpenRouter, set in `models/openai-proof.json`, using the **cleanup prompt**), **dictionary again**. Parakeet takes no vocabulary hints, so the dictionary and the prompt are the only levers.

## Setup (once per machine)

```bash
umask 077; mkdir -p ~/.config/improve-dictation
cp <the server's token file> ~/.config/improve-dictation/token
echo '{"endpoint": "http://<server>:8391"}' > ~/.config/improve-dictation/config.json
```

Never print the token, the container env or `openai.env`; they hold keys.

## 1. Digest

```bash
python3 -I $S/inlay.py digest                 # since the last review (7 days on the first run)
python3 -I $S/inlay.py digest --since 2026-10-20T00:00:00Z
```

It prints a JSON line with the digest path and a `started` time, then the digest itself. Keep `started` for step 5. With `"takes": 0`, it prints only the JSON line: skip to step 5.

Read all of it; don't `sed` it or reopen the file. Its header line has the prompt size and term count. It has, in order, the **proofreader swaps** (heard after the dictionary → written by the proofreader, with how many takes in 30 days made the same swap), every take in the window with its final text, the current dictionary, and the cleanup prompt's "Fix recognition errors" section.

## 2. Find candidates

Most swaps are the proofreader shortening and rewording ("whatever" → "what", "might have understood" → "misunderstood"). Ignore those. Look for mishearings:

1. **Swaps the proofreader keeps making**: a name or term heard wrong (`click house` → `ClickHouse`, `qic` → `KYC`). The proofreader fixes them only when it gets them right, and not at all when it is skipped, rejected or fails, so they belong in the dictionary.
2. **Errors that got through**: read each final text. A word that makes no sense where it stands ("Warf", "Banana giving down a go") is a mishearing the proofreader missed. Work out from context what was said: his projects (T3 Code, tstack, Keel), the tools in the dictionary, what the sentence is about. Takes that show `heard:` were not proofread, so their errors went out as-is.
3. **Bad rules**: an alias that rewrote a word he meant (the final text has the term where the sentence wanted the ordinary word). Remove it.

To see every take where a word was heard or written, `python3 -I $S/inlay.py grep '\b(jony|johnny)\b'` (90 days; `--days N`). Don't write a history script by hand.

Thalles is a Brazilian developer speaking English. His "th" can sound like "f" (Theo → Feo), and product names come out as English look-alikes (ClickHouse → click house).

## 3. Pick the lever

- **Alias** (`add_alias`, or `add_term` with `aliases` for a new name): a deterministic whole-phrase replacement, before and after the proofreader. Use it only when the heard form is never something he means: a non-word (`inphysical`), a split name (`planet scale`), or a phrase that only occurs as the mishearing (`ice loop` → `AI slop`). Prefer the longer phrase when the short one is a real word: `cloud code` → `Claude Code`, never `cloud` → `Claude`.
- **Term** without aliases (`add_term`): a name or jargon he uses that is not in the dictionary yet. The proofreader receives the term list as `preferredTerms`, so this helps it spell the name, and the term's own spelling normalizes case.
- **Prompt example** (`replace_prompt` on the "Fix recognition errors" bullet): a mishearing that only context can fix, such as `recent` → `Resend` or `off` → `auth`. Add it to the example list. When the prompt passes 3,800 bytes (the limit is 4,096), replace an example the dictionary now covers instead of adding one.

A change needs two takes, or one take where the mishearing is unambiguous (a non-word with exactly one plausible meaning). Edit only the dictionary and the cleanup prompt's recognition section. Never touch language, audio retention, `textCorrectionEnabled`, other prompt sections, or history.

## 4. Check and apply

Write the changes to a file outside the skill folder, each with its evidence (take ids and what was heard):

```json
{"changes": [
  {"op": "add_alias", "term": "ClickHouse", "alias": "click house", "evidence": "D8C17FB5, 2532D5CD heard 'click house'"},
  {"op": "add_term", "term": "OpenTelemetry", "aliases": ["open telemetry"], "evidence": "3 takes, e.g. 6D7E54F3"},
  {"op": "remove_alias", "term": "Claude", "alias": "clot", "evidence": "<take id>: he said the word, the alias rewrote it"},
  {"op": "replace_prompt", "old": "\"backhand\" → \"backend\"", "new": "\"backhand\" → \"backend\", \"QIC\" → \"KYC\"", "evidence": "7F61CE50, 50F5211F"}
]}
```

```bash
python3 -I $S/inlay.py check /tmp/improve-dictation-<date>.json   # validates, changes nothing
python3 -I $S/inlay.py apply /tmp/improve-dictation-<date>.json   # backs up, saves, prints one "saved revision" line (the report only on errors)
```

`check` runs the server's dictionary rules (8 aliases per term, 500 terms, one term per spelling, prompt size). It also searches the last 90 days for each new alias and refuses one that the final text kept as a real word, or that is a single English word. Read the takes it names. A kept take that is the mishearing itself (the proofreader missed it) passes once its id is in the change's `evidence`. Otherwise narrow the alias or turn it into a prompt example. Set `"force": true` only for a single English word he never means (like `clot` → `Claude`), and say so in the reply. A 409 means preferences changed meanwhile: run `check` again and retry.

`apply` saves the previous snapshot to `~/.local/state/tstack/improve-dictation/backups/rev-<N>.json` and appends to `changelog.jsonl` next to it. `python3 -I $S/inlay.py revert` puts back the snapshot from before the last apply; `--revision N` puts back a specific one.

## 5. Mark the review done

```bash
python3 -I $S/inlay.py mark --at <started>
```

Mark even when nothing changed. Don't mark if the run failed midway.

**Reply.** One line per change (what, which lever, how many takes), what you refused and why, errors you found but could not fix without guessing, and the new revision. With no changes, say so in one line.

## Limits

- The dictionary cannot recover a word Parakeet dropped, and no prompt helps when the proofreader is down. Takes with proofreading `failed` or `skipped` many days in a row are a server problem: say so instead of patching around it.
- Ground truth is rare. Thalles almost always sends a dictation unedited, so his sent messages are not a useful check on this.
