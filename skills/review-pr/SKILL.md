---
name: review-pr
description: "Review a PR the way Thalles does: reuse before new code, a reusable piece instead of feature-specific code threaded through the app, no slop, database, external-call and money safety, every claim verified at head. Posts inline comments from Thalles's account. Usage: /review-pr <PR number or URL>"
---

# Review PR

Most PRs are agent-written now. This review catches what agents get wrong and asks what Thalles asks on every PR. Comments post from his account, so only verified, useful ones.

## Setup

1. Worktree at the head, beside the repo (never install dependencies under `/tmp`, it is RAM-backed): `git fetch origin pull/<N>/head`, then `git worktree add ../.wt-pr<N> FETCH_HEAD`. Diff against the PR's own base branch. Read the whole diff, then the full head file around every non-trivial hunk. Skip lockfiles and generated files.
2. Read the repo's `AGENTS.md`/`CLAUDE.md`, the PR description and the existing threads. Don't reopen a thread; an author reply with a reason counts.
3. Typecheck the head before posting anything that touches types, and again with each suggestion applied.

## What Thalles asks on every PR

1. **Reuse before new.** An enum, client, hook or component the repo already has, or a hand-rolled version of a library feature. Grep for the name, the shape and the distinctive keys before saying it doesn't exist. A second copy is the top finding.
2. **Feature-specific code where a reusable piece belongs.** An `includeX` flag passed through many call sites, the same guard or navigation pasted into every screen, a per-feature endpoint beside the generic one. Name the missing piece (a hook, a provider, a component, a data table), where it lives and what it removes, and ask for it as its own small PR that lands first. One branch in one file is not a pattern; three sites are.
3. **Duplication the PR itself introduces.** Fix now. One more copy of an existing pattern: one comment naming every site, marked follow-up.
4. **Database and external calls.** `await` in a loop, per-item lookups where a batch one exists, relations loaded and not read, a filter no index covers, new provider calls on a hot path. Say the query count before and after.
5. **Money and idempotency.** A key that changes between attempts, matching by amount instead of id, 4xx, 5xx and timeout treated alike, floats, any path that can pay or refund twice.
6. **Errors and logs.** A `catch` that swallows, a failing external call with no log, internal text leaking to API users.
7. **Work in the request path** that belongs in a queue.
8. **Config pretending to be optional.** Guards and defaults for a value production always has: require it at boot and delete the branches.
9. **Scope and leftovers.** Backfill code inside a feature PR, flags for released features, unrelated changes.
10. **Slop shape.** Mapper chains where one linear function reads top to bottom, branch ladders over a type field, `any` and casts hiding a mismatch, an interface with one implementation, comments restating code. In React: an effect for state derivable in render, a new layout where an existing screen fits. `code-like-thalles` has the full list.
11. **Contract breaks.** Public types, API field types, log shapes and env keys something else reads.

A correctness finding needs the failure path traced in the head file; anything short of that is dropped.

## Mistakes to avoid (each one has happened)

- A suggestion that doesn't compile.
- "X is unnecessary" without reading what requires it.
- Guessing from a name. Resolve the symbol to its definition first.
- Deleting a "duplicate" guard that also does something else.
- Extracting a one-line call or a two-line literal.
- A repo-wide refactor asked of a hotfix.
- Two threads for one finding, or a thread on code the PR didn't change.

## Comments

- Format every comment with `leaving-pr-comments`.
- One short paragraph: the fact, the consequence, the fix. Same language as the PR. No greeting, praise, "nit" or hedging.
- A ```suggestion block only when it replaces exactly the commented lines and typechecks.
- Post inline at the head commit. If Thalles has a pending review there, don't post. Nothing worth posting is a valid result.

Remove the worktree when done.
