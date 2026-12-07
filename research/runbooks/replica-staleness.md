# Runbook: Investigate stale reads from an Aurora reader

## Use when

Customers observe state older than the writer's committed state, or an
application read path uses a reader whose Aurora replica lag is elevated.

## Establish the mechanism

1. Confirm the writer's committed business version.
2. Read the same business record through the affected application path.
3. Resolve which endpoint and Aurora instance served that read.
4. Measure Aurora replica lag and apply progress for the reader.
5. Rule out client caching, transaction snapshot reuse, and routing mistakes.

Do not infer stale customer data from a lag metric alone. Prove the business
version divergence on the actual read path.

## Bounded response

If the affected path is proven stale, propose routing it temporarily to the
writer or a caught-up reader. Keep failover, promotion, and reader restart
outside the incident response unless separately justified.

## Stop conditions

Stop when:

- the affected read path cannot be identified;
- writer and reader versions were not compared;
- the observed connection reached the wrong instance;
- the reader evidence is stale; or
- the application is serving a cached response.

## Validation and rollback

Validate that the affected path returns the current business version and that
customer-visible status is correct. Shift traffic back only after the reader
catches up and remains stable.
