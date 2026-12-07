# AgentEats executor Lambda

The AgentCore Gateway target behind the workshop's five mutation tools. It never
executes anything. On each call it resolves the trusted `worker_registry` row and the
live `pg_stat_activity` backend through the RDS Data API, denies on any mismatch, and
otherwise inserts one single-use authorization row that the participant runtime must
consume in one transaction before acting.

The database stamps every authorization, not the Lambda: one statement reads
`clock_timestamp()` once and sets `expires_at` to that time plus
`AUTHORIZATION_TTL_SECONDS`. The ALLOW payload carries the stamps as stored. The
`authorizations` table caps the lifetime with
`CHECK (expires_at <= issued_at + interval '60 seconds')`. The Lambda accepts a TTL from
1 to 60 seconds and logs and uses 30 for anything else. The executor login holds INSERT
only on that table, so the stamps are read back from the statement's own CTE, not with
`RETURNING`.

Every DENY payload carries `decision`, `reason`, `registry_matches`, `fresh` and
`unverifiable`. `unverifiable` is `true` only when the Lambda could not reach its facts
(any exception; the reason then starts `UNVERIFIABLE:`), and the Gateway client reports
that as `UNAVAILABLE` rather than `DENIED`.

`TARGET_NAME`, `TOOL_OWNERS` and `TOOL_INTERRUPTION` are verbatim copies of
`workshop/live/executor_policies.py`, because this file ships alone; a test pins them.

Packaged by `scripts/build-executor-asset.sh` into the Studio asset
`agentcore-executor.zip`. Environment: `CLUSTER_ARN`, `EXECUTOR_SECRET_ARN`,
`DATABASE_NAME`, optional `AUTHORIZATION_TTL_SECONDS` (1 to 60, default 30).
