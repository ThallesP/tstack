---
name: code-like-thalles
description: Write code the way Thalles writes it by hand. Use whenever you write or edit TypeScript, React, Next.js, React Native or Go for Thalles (Keel, side projects), and when reviewing an agent's diff for style. Covers folder structure, component shape, data fetching, forms, conditionals, null handling, helpers, comments and the habits agents keep repeating that he rejects.
---

# Code like Thalles

Thalles reads every diff. He wants code that looks like he typed it: flat, short, named well, one way to do each thing, nothing clever. This skill is his style, mined from code he wrote by hand before agents (2023 to Jan 2025) and from what he corrects agents on today. Where his old code and his current corrections disagree, the corrections win.

## 0. The codebase is the style guide

Before writing, open two or three files that already do the same kind of thing in this repo (a page, a hook, a handler) and copy their shape: folder, file name, export style, how they fetch, how they handle errors. Extend the existing pattern; don't introduce a second one. If the repo has a rules table (Keel's `CLAUDE.md` "Code rules") or lint config, it overrides this skill. If the nearest example is bad, don't copy the bad part; say so in your reply.

## 1. Structure

- **Folder per feature, file per thing.** Route files stay thin and their UI sits next to them (`billing/page.tsx` + `billing/billing-page.tsx`, `billing/plan-card.tsx`). Page-only parts stay with the page; only reused UI goes to `components/<feature>/<feature>.tsx`. Related pieces share a folder (`header/{header,org-switcher,theme-toggle}.tsx`).
- **Layers mirror each other by name.** `http/invite-member.ts` (one API call) ↔ `hooks/use-invite-member.ts` (one hook). Queries and mutations are separate hooks. Domain types and their predicates live in `entities/` (or the Go `domain` package).
- **kebab-case files, named exports, `function` declarations.** `export default` only where the framework demands it (Next `page`/`layout`, expo-router screens). No barrels.
- **Generated code lives apart** (`gen/`, `Code generated` header), is never edited, and is imported directly, not re-exported through a rename layer.

## 2. Components

- **One exported component per file.** Small slot components that only this file uses may stay (`SectionHeader`, `SectionHeaderTitle`, `SectionHeaderActions`). Unrelated components get their own file.
- **Props:** `export type XProps = {...}` right above the component, destructured in the signature with defaults there (`variant = "padding"`). `type`, not `interface`.
- **The body reads top to bottom:** hooks, then derived values as named consts and booleans (`const isDeposit = tx.type === "CRYPTO_DEPOSIT"`), then JSX. No helper functions declared inside the component except event handlers (`handleCopy`, `onSubmit`). A pure helper goes to module scope next to the type it serves, to `lib/`, or better, to the server.
- **No `useEffect`** unless syncing with something outside React. Derive during render, reset by remounting (`key`), change state in the event that caused it.

## 3. Data

- **One function per API call, one hook per function.** The hook hides plumbing (token, route params via `useParams`) so callers pass only what they own.
- **Destructure and rename at the call site:** `const { data: members } = useMembers()`, `const { mutate: inviteMember, isPending } = useInviteMember()`. Never `useX().data?.field`; use `select` to pick the field.
- **Data the view can't render without** comes from the suspense variant or the server page, so the component never sees `undefined`. Loading and errors are handled once by the boundary (Suspense/ErrorBoundary, `loading.tsx`), not per component.
- **Busy state is the mutation's `isPending`.** Never a hand-made `useState` busy flag around `mutateAsync`.
- **Domain rules live on the server.** If the UI needs "which keys to suggest" or "the default name", the API returns it. The dashboard renders; it does not rebuild domain logic from lists with Sets and `flatMap`s.

## 4. Forms

- The repo's one form approach, everywhere. In Keel: native `<form>`, inputs carry their constraints (`type="number" min max required`), `formValues` + the generated zod schema build the body, submit through the mutation hook. Elsewhere: react-hook-form + `zodResolver` with the shared schema. Never two approaches in one repo, never hand-written `parseNumber`/`isBad` helpers.
- Submit button: `disabled={isPending}`, spinner and a verb-ing label.

## 5. Conditionals

- **Guard clauses and early returns.** Almost no `else`.
- **One level of ternary, only to pick between two values or two JSX branches.** No nested ternaries. No ternary inside `useState(...)` or other logic when a table says it.
- **Lookup tables typed by the union instead of branching:** `const stateTone: Record<Endpoint["state"], string> = {...}` then `stateTone[e.state]`; `const TransactionView = { SWAP: SwapRow, DEPOSIT: TransferRow }[tx.type]`.
- **`switch` with an explicit default** only when a table can't express it.
- **No `in` checks.** Narrow with a discriminant field (`tx.type === "SWAP"`), `instanceof` (error classes), or a type predicate (`isAboveLevelZero(): this is VerifiedCustomer`).

## 6. Null handling

- **Make the type true at the source** so guards disappear: the API sends `[]`, never `null`, for an empty list; required config is required (validated once at boot), not optional with fallbacks.
- **No `??`/`?.` on values that can't be missing.** `?.` is for genuinely optional things (an optional callback `onDone?.()`). Defaults go in destructuring, not `x ?? default` in the body.
- **No non-null `!`, no `as` casts to silence a type.** Fix the type.

## 7. Names, constants, comments

- **Names say what the value is,** units and formats included (`limitConsumedInBRL`, `timeoutMs`, `dateOfBirthDDMMYYYY`). Booleans are `is`/`has`/`should`.
- **A module-level constant earns its place:** used in two or more places, or a regex/table built once. A number used once stays inline where its key names it (`refetchInterval: 3_000`). No `POLL_MS` at the top of a file for one call.
- **A class owns what it uses.** In a file with a class (services, use cases, providers, presenters), helpers are private methods and lookup tables, status lists and provider objects are `private static readonly` members, or they're inlined. The top level holds only tunables someone turns (SCREAMING_CASE built from literals: `MAX_ATTEMPTS = 3`, `TTL_IN_MS = 10 * MINUTE_IN_MS`), schemas/ABIs, and what the class header needs. Code that belongs to another layer goes to that layer's file: the HTTP shape to a presenter, the database shape to a mapper, each exception to its own file. Lint rarely checks this, so reread the diff for it.
- **No comments.** Say it with a name, a type or a test; design reasons go in `docs/` or the commit message. When a comment is the only label of a value (an error code, a pool address), make the label data: a named key or a `name` field.

## 8. Go and backend

See `references/backend.md`: one use case per function with an input struct, ports named by capability and adapters by vendor, two error kinds with stable SCREAMING_SNAKE codes, validation at the edge, typed string enums with state predicates, flat guard ladders.

## 9. Habits agents repeat that he rejects

Check your diff against this list before you hand it over. Each one has been corrected by hand.

| Agent habit | Write instead |
|---|---|
| Comments narrating code, banners, JSDoc on everything | nothing; a better name; the reason in the commit |
| `const POLL_MS = 3000` at the top for one use | `refetchInterval: 3_000` inline |
| Utility functions, lookup tables and `const type = 'swap-liquidity'` above or below a class (`RETRYABLE_CODES`, `CLOSED_PROPOSAL_STATUSES`, `function toYYYYMMDD` on top of a use case) | a private method or `private static readonly` member, inlined when used once; a mapping to its presenter or mapper; only tunables stay at the top |
| `useX().data?.field ?? []` | `select` + destructure; suspense data; fix the API so it's never null |
| `?? []`, `?? ""`, `?? undefined` sprinkled defensively | true types at the source |
| `"key" in obj` | discriminant field, `instanceof`, type predicate |
| Helpers inside components (`num`, `bad`, `toX`, `suggestionsFor`) | delete them: platform constraints, the server, or module-level next to the type |
| `new Set(...)` + `flatMap` + `flatMap` + `find` to compute UI | the API returns the answer |
| `const [busy, setBusy] = useState(false)` around a request | the mutation's `isPending` |
| Nested ternaries; ternary in `useState(...)` | lookup table by the union, early return |
| `const rows = x; const [a, ...b] = rows` noise, `const sink = data.sink` | `const { sink } = data` (object destructuring) |
| The same getter called at every use: `useLogger().warn(…)`, then `useLogger().error(…)` | `const logger = useLogger()` once, then `logger.warn(…)` |
| Effects that set state or reset on prop change | derive in render, `key` to remount, act in the handler |
| A rename layer over generated types (`type Node = G.Node`) | import the generated type |
| Several unrelated components in one file | one exported component per file, folder per feature |
| A new pattern next to an existing one (second form library, second fetch wrapper, a feature's own `node:https` client to get a guard the shared one lacks) | extend the one the repo has; a guard every outbound call needs (private-address check, timeout, size cap) goes on the shared client, on by default with an opt-out |
| A new look for a control the app already has: custom selection cards where its screens use radio rows, a hardcoded notice where it shows a bottom sheet, a second warning card stacked on the one the screen already shows | the app's own component and style, found on its other screens; a new warning goes inside the screen's existing one; a new design only when he asks for one |
| A feature threaded through the app to ship it: an `includeArchived` option passed to every caller, the same screen push pasted into each hook, two screens each rebuilding the same block, a per-feature mutation beside the generic one | the reusable piece the app lacks (one hook every caller calls once, a provider for its state, one component both screens use, the generic endpoint), landed first as its own small PR, the feature on top |
| `as`, `!`, `any` to make it compile | fix the type |
| Go that keeps the TypeScript it was ported from: helpers that emulate `undefined` or truthiness (`jsKey`, `truthy`) or JS strings (`TrimJS`, `UTF16Len`), `any`/`map[string]any` rows walked with a loop in a loop | decode into typed structs; zero values and the standard library; delete the shim |
| Download a file (`fetch` → `arrayBuffer()`/`Buffer`/base64) to forward it or attach it | a presigned URL the destination fetches itself; where it can't, stream it (`response.body` → `Readable.fromWeb` → upload) |
| Backfill for existing rows committed with the feature: a `scripts/backfill-*.ts`, a `package.json` command, a `backfillX()` method, a data-only migration | run it once from outside the repo against the target env (psql, a throwaway script outside the repo, a message to a queue that already exists); the PR carries only the code new rows need |
| A standalone script to enforce a code rule the repo's linter can check | configure or add a rule in the repo's linter |

## 10. From his old code, don't copy

His 2023-2025 code had shortcuts he no longer wants: helpers declared inside components, if/else-if chains assigning a `let`, `switch` where a table fits, `in` checks for narrowing, `?? initialData` fallbacks everywhere, hooks called inside table cell renderers, copy-pasted table boilerplate. The rules above win.

## 11. When unsure

Write the smallest version that reads top to bottom, then reread it as Thalles: would he ask "why is this here?" about any line? Delete that line. If a choice is genuinely his taste and nothing here or in the repo settles it, pick the plainest option and say which you picked in one line.

Exemplars from his hand-written code (read them when the repo is present): `references/exemplars.md`.
