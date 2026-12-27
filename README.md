# tstack

My agent skills for Claude Code and Codex, driven from T3 Code. Based on [Theo's tstack](https://github.com/t3dotgg/tstack), plus my own.

## Install

```bash
git clone https://github.com/ThallesP/tstack.git /work/tstack
/work/tstack/install.sh
```

`install.sh` links every skill into `~/.agents/skills`, `~/.claude/skills` and `~/.codex/skills`, and removes links to skills that are gone. The checkout is the source of truth: edit a skill here and every harness sees it.

## From Theo

Kept as he wrote them, so his updates merge cleanly. My preferences about them live in `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`.

| Skill | Say | What it does |
|---|---|---|
| `full-send` | "full send" | takes a change to a merged PR with nobody watching |
| `full-stop` | "full stop" | same, but stops when the PR is ready for me to merge |
| `council` | "council" | review from three models of different providers until they agree |
| `sol-loop` | "sol loop" | review with GPT Sol in a loop |
| `file-pr` | "file a PR" | a short PR that leads with the problem |
| `takeover` | "take over" | finishes someone else's PR, branch or thread, keeping their credit |
| `babysit-pr` | "babysit" | watches a PR through CI and review bots |
| `modernize` | "modernize" | rebases an old PR and decides if it should still exist |
| `catch-up` | "catch up" | gets me back into an old thread, or drops it |
| `leaving-pr-comments` | (automatic) | formats comments an agent posts for me |

Get his updates:

```bash
git remote add upstream https://github.com/t3dotgg/tstack.git   # once
git fetch --no-tags upstream && git merge upstream/main
```

## Mine

| Skill | What it does |
|---|---|
| `code-like-thalles` | how I write code by hand, and the agent habits I reject |
| `review-pr` | reviews a PR with the questions I ask on every one |
| `desktop-control` | drives my real desktop and signed-in Firefox |
| `paper` | designs in Paper through its desktop app |
| `screen-demo` | Screen Studio-style demo videos, scripted |
| `tick-wake` | runs a script on a timer and wakes a thread only when it prints something |
| `improve-skills` | dreaming: a nightly job finds where I corrected my agents and proposes small rule edits, with my exact words as evidence and a second model as judge; I approve or deny each diff in the morning |
| `improve-dictation` | daily: fixes what my speech to text keeps mishearing |

They are written for my machine (Linux, GNOME, T3 Code), so expect to change paths. Private values live in `~/.config/<skill>/`, never here.

## License

[MIT](LICENSE)
