# Backend and Go

Mined from a TypeScript/NestJS backend he wrote by hand (Nov 2023 to May 2024) and applied to Go (Keel).

## Shape

- **One use case per function, with an input struct.** `func (a *App) UpgradeToLevelOne(ctx context.Context, actor domain.Actor, in UpgradeInput) (Customer, error)`. Handlers parse and normalize the request, call the use case, map the result. Every business rule lives in the use case or on the domain type, never in the handler or the adapter.
- **Ports are small interfaces named by capability** (`EmailSender`, `FileStorage`); adapters are named vendor + port (`ResendEmailSender`, `S3FileStorage`) and live in an adapters package. Wiring is explicit, in one place.
- **The domain never names a vendor.** No `StripeCustomer`/`AdyenCustomer` types, per-vendor enums, retry tables or "this vendor has a finalize step" checks in entities or use cases: the provider is a plain value or a port, and what differs per vendor lives in its adapter or is passed in.
- **Repositories are dumb:** named finders (`FindByEmail`), "not found" is a value (`nil, nil` or `ok bool`), the use case decides if it is an error. One exception: atomic updates (`IncreaseFailedAttempts`) stay in the repository.
- **Responses are wrapper objects** (`{ customer }`, `{ variables }`) so fields can be added later.

## Function body

Load, guard, act, guard, persist, return. Flat: nesting of two at most, essentially no `else`, a blank line between loading a value and checking it.

```go
customer, err := tx.Customer(in.CustomerID)
if err != nil {
	return Customer{}, err
}
if customer.Level != domain.LevelZero {
	return Customer{}, domain.Errorf(domain.CodeNotAtLevelZero, "You are not at level zero")
}
```

## Errors

- **Two kinds.** Expected: a stable SCREAMING_SNAKE code (only ever added, never renamed) plus a human, actionable message for the user. Unexpected (our bug or a vendor's): wraps debug data that goes to monitoring, never to the user.
- **A vendor saying "no" is a value**, not an error (`(result, ok)` or a result struct with a reason); the use case decides.
- **One translator** maps error kinds to transport status and code. Handlers never format errors themselves.
- **Scrub PII** before anything leaves the process: mask document numbers, redact URLs with keys.

## Data

- **States are typed string enums** with predicate methods on the type (`c.IsAboveLevelZero()`), so callers don't re-derive state from nullable fields.
- **Units and formats in names:** `MonthlyLimitConsumedBRL`, `AccuracyPct`, `TimeoutMs`.
- **Invariants in the database** (CHECK, UNIQUE) as well as the code.
- **Derived values are computed,** not stored.

## Boundaries

- **Validate everything foreign at the edge:** request bodies, webhook payloads, vendor responses decode into strict types and are checked immediately; env/config is validated once at startup and the process fails fast. Inside, trust the types: no defensive nil checks for things the edge guaranteed.
- **Domain logic the UI needs is computed here** and returned ready to render (suggestions, default names, labels the client would otherwise rebuild).

## Conditionals and helpers

- `switch` on a typed value with an explicit `default`; a map when it is pure data.
- **A NestJS wrapper around an SDK registers through a method decorator** on an `@Injectable()` provider (`@InngestFunction({ id, triggers })` on a method), not a field assigned from the SDK's factory (`readonly fn = inngest.createFunction(...)`).
- Helpers are few and small and live next to what they serve. Extract a shared helper for real duplication inside one adapter (token caching, uploads) instead of copy-pasting it, which his 2023 code did and he would not accept from an agent.

## Not in his style

Log noise (he had none; report unexpected errors with context instead), comments narrating code, interfaces with one implementation and no second planned, config read deep inside adapters (pass it in), magic thresholds repeated in two places (name them once).
