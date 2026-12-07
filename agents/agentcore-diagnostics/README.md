# AgentEats diagnostics Lambda

The AgentCore Gateway target `AgentEatsDiagnostics`. It serves the AgentEats Agent's
read-only tools, so the agent's Runtime has no direct path to Aurora or its telemetry.

`handler.py` imports the vendored `apg_investigation_agent.py` unchanged and builds its
seven tools with `build_config()` and a `TargetResolver`, exactly as `build_agent` does:
`list_databases`, `execute_read_only_db_query`, `execute_read_only_cwli_query`,
`extract_cw_metric`, `extract_pi_metric`, `extract_sql_stats` and
`extract_db_load_with_dimensions`. Three first-party tools join them:

| Tool | File | What it returns |
|---|---|---|
| `describe_db_proxy` | `proxy_tools.py` | The event's proxy: status, TLS, idle timeout; each target group's connection pool (`InitQuery`, `MaxConnectionsPercent`, `MaxIdleConnectionsPercent`, `ConnectionBorrowTimeout`, `SessionPinningFilters`); each target's role and health. No endpoints. |
| `extract_proxy_metric` | `proxy_tools.py` | One `AWS/RDS` series with `ProxyName` pinned to the event's proxy, and the writer target (`TargetGroup` `default`, `TargetRole` `READWRITE`) where the metric has one, for an allowlisted metric such as `DatabaseConnectionsCurrentlySessionPinned`. Counts default to Sum, the proxy's nodes added, with still-arriving newest minutes left out; latencies to Average. The Incident Lab's Proxy tiles read the same series. |
| `describe_target` | `target_tools.py` | The fields of the vendored `ResolvedTarget` for the configured default database. The Runtime adapter calls it for the system prompt; the model is not offered it. |

## Guards

Every call passes these checks before any AWS call. AgentCore Policy checks the pinned
arguments at the Gateway first:

- the tool name must carry the `AgentEatsDiagnostics___` prefix and name a known tool;
- arguments must be ones the tool declares (a null argument counts as omitted);
- `region`, when present, must be the event's region;
- `database_identifier`, when present, must be one of `AGENTEATS_DATABASE_IDENTIFIERS`, the
  writer, reader and cluster names;
- `proxy_name`, when present, must be the event's proxy.

"Present" includes an empty string, exactly as the Cedar statements read it, so the three
pins agree with `workshop/live/diagnostics_policies.py` value for value. The Runtime adapter
leaves identifiers to this boundary and repeats the SQL check and the region and
logical-database pins. Further guards:

- `execute_read_only_db_query` SQL must pass `aurora_pg_guardrails.allowlist`
  (`block_reason`, then `read_only_block_reason`) before the upstream read-only
  transaction runs. `block_reason` takes the statement count, its type and its calls from
  PostgreSQL's parse tree, so `(x).f`, `alias.f` on a function in FROM and `EXPLAIN(ANALYZE)`
  with no space are checked as what PostgreSQL runs;
- a `execute_read_only_db_query` or `execute_read_only_cwli_query` result above 100,000 bytes of
  JSON returns as many leading rows as fit in 20,000 bytes, with `truncated: true`, `rows_returned`,
  `total_rows` and a `note` that advises narrowing the query, the columns or the time window;
  the whole payload, note included, stays at or under 20,000 bytes (measured with ASCII
  escaping, the largest form) because the Runtime ends an investigation as incomplete when
  one tool output exceeds 100,000 characters or all retained outputs exceed 250,000. A result at
  or under 100,000 bytes is unchanged. Any other tool's oversize result is
  refused with the same advice;
- when the Data API raises `UnsupportedResultException` (it cannot return `interval` or the
  internal `"char"` type) for a statement that is exactly one SELECT, a `WITH ... SELECT`
  included, the Lambda runs it once more as
  `SELECT to_jsonb(q.*)::text FROM (<statement>) AS q`. The wrapped text must pass the same
  allowlist and read-only filter, and the same tool call then runs inside the read-only
  transaction. Rows come back in the usual shape (column name to value) with a `note` that
  values such as intervals arrived as text. EXPLAIN, SHOW and every other statement type are
  never retried, nothing is retried twice, and a refused or failed retry returns the original
  error with its hint. A repeated column name keeps only its last value in the retry; a column
  the statement names `q` stays a column, because `q.*` is the whole row.
The Lambda reads exactly the window it is asked for; an omitted `start_time` still means the
last 24 hours here. During a live comparison the Runtime adapter rewrites `start_time` to the
live run's start before the call reaches the Gateway (`docs/build-reference.md`, *Metric
window*), so this Lambda, its tool schemas and its Cedar statements are unchanged.

The Lambda never raises. Success is `{"result": ...}` and every refusal or failure is
`{"error": "..."}`, both plain JSON.

## Environment

| Variable | Value |
|---|---|
| `APG_REGION` | The event region |
| `APG_DB_INSTANCE_ID` | Required: the writer instance, the default database |
| `APG_SECRET_ARN` | Required: the `agenteats_live_reader` secret |
| `APG_DATABASES` | Required: `workshop` |
| `APG_ACCOUNT_ID` | Optional; derived from the cluster ARN otherwise |
| `APG_PRINT_QUERIES` | `1` prints each query to the Lambda log, `0` does not |
| `AGENTEATS_DATABASE_IDENTIFIERS` | Required: comma-separated writer, reader and cluster names |
| `AGENTEATS_PROXY_NAME` | The event's RDS Proxy; unset refuses both Proxy tools |

A missing required value would let a guard fail open, so the Lambda refuses every call
until it is set. `AGENTEATS_DATABASE_IDENTIFIERS` must be the same names, in any order,
that the template passes to `render_statements(database_identifiers=...)`; each must be an
RDS name (the pattern is shared with the policy source, and a test pins that the Lambda and
Cedar admit exactly the same identifiers).

The Lambda role needs, scoped to the event: `rds-data:ExecuteStatement`,
`BeginTransaction`, `CommitTransaction` and `RollbackTransaction` on the cluster;
`secretsmanager:GetSecretValue` on the reader secret; `rds:DescribeDBInstances`,
`DescribeDBClusters`, `DescribeDBProxies`, `DescribeDBProxyTargetGroups` and
`DescribeDBProxyTargets`; `cloudwatch:GetMetricData`; `pi:GetResourceMetrics` and
`pi:DescribeDimensionKeys` on the instances; `logs:StartQuery` on the cluster's log groups
and `logs:GetQueryResults` and `logs:StopQuery`. It writes nothing.

## Package

```bash
PYTHON=.venv/bin/python scripts/build-diagnostics-asset.sh .local/assets/agentcore-diagnostics.zip
```

The zip targets `python3.13` on `arm64` with handler `handler.lambda_handler`. Its packages
are the Runtime's hash-locked `agents/agentcore-runtime/requirements.txt`, downloaded as
`manylinux2014_aarch64` wheels and unpacked byte for byte. The script checks the vendored
module against `PROVENANCE.json` first and writes a zip that is reproducible on one build
host: entries, stamps and modes are fixed, but the deflate stream depends on the
interpreter's zlib, so another host can produce different bytes with the same contents.
Record the SHA-256 of the zip you publish. It also writes
`diagnostics-tools.json`, the GatewayTarget's inline tool schema, derived from the tools'
own Strands specs by `handler.tool_catalog()`.

The upstream tools carry their names as descriptions and `Parameter <name>` as argument
descriptions, because their docstrings are string concatenations that Python does not
keep as `__doc__`. The catalog reproduces that faithfully; the vendored system prompt
describes the tools to the model. One addition: `extract_cw_metric.dimensions` is a free
`dict[str, str]` upstream, and the Gateway schema cannot say so, so the catalog declares its
`DBInstanceIdentifier` and `DBClusterIdentifier` properties. Otherwise a Gateway that drops
undeclared keys would leave the dimensions empty, and upstream would silently read the
writer instance instead of the cluster.

The Lambda uses its own `requirements.in` and hash-locked `requirements.txt`, compiled with the
Runtime lock as its constraint, so both run the same OpenTelemetry release (1.45.2, which fixes
GHSA-mf5v-w3w3-f6cg). It does not package the Runtime server or ADOT distro.
The builder retains the botocore models for RDS, RDS Data, Performance Insights, CloudWatch,
Logs, Secrets Manager, STS, SSO, SSO OIDC and Bedrock Runtime; shared SDK metadata,
executable files and distribution licenses keep their wheel bytes. It refuses more than
2,500 archive entries. CI loads the resulting ZIP under ARM64 Python 3.13 with `-I -S`,
checks all ten tool schemas, the SQL parser and every retained service model without any
ambient site packages or AWS calls. Runtime trace instrumentation remains in the Runtime.

## Known issues

- Strands 1.51 `MCPClient.stop()` after a failed `start()` schedules a close coroutine on an
  event loop that is already shut down, and Python reports `coroutine
  'MCPClient.stop.<locals>._set_close_event' was never awaited`. It is harmless: the Runtime
  adapter only stops a client that started, and the one test that forces a failed start
  filters that warning by name.
