# Runbook: Investigate connection saturation

## Use when

An application cannot acquire Aurora PostgreSQL connections, connection errors
rise, or role and cluster connection headroom approaches exhaustion.

## Establish the mechanism

1. Confirm the failed customer operation and the relevant connection budget.
2. Review connection growth, churn, and deployment or reconnect timing.
3. Inspect session state, wait events, transaction age, application identity,
   client source, and transaction identity.
4. Separate occupied connections from genuinely abandoned transactions.
5. Treat write load, lock waits, and commit pressure as concurrent mechanisms
   unless evidence shows that they caused the admission failure.

A large count, old age, `idle in transaction`, or `ClientRead` is not enough by
itself to identify a safe termination target.

## Immediate containment

Containment must be based on an exact, reviewable population. Preserve active,
moving, ambiguous, duplicated, protected, or out-of-population sessions.

Carry a semantic application identity into approval. Resolve the current
backend and transaction incarnation again immediately before any controlled
termination. If the population changes, stop and seek new approval.

## Prevent recurrence

Investigate:

- pool sizing across the whole application fleet;
- transaction and autocommit behavior in validation paths;
- idle transaction timeouts;
- deployment-driven reconnect storms;
- connection pooling or proxy options; and
- whether connection limits were deliberately overridden.

Raising `max_connections` may add temporary headroom, but it increases potential
memory consumption and does not fix a leaking or unbounded client pool.

## Stop conditions

Stop and escalate when:

- connection exhaustion is not established;
- the safe semantic target set is empty;
- identities are duplicated, stale, or incomplete;
- the source of new abandoned work has not been stopped; or
- the proposed action relies on remembered PIDs.

## Validation and rollback

Validate restored connection admission, customer checkout success, preservation
of legitimate sessions, and lack of regrowth during the observation window.

Session termination cannot be undone. If containment does not restore service,
do not widen the target population. Reopen the diagnosis.
