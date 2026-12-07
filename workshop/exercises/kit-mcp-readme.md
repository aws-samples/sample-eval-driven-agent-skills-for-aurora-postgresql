# Starter MCP server for Aurora and RDS PostgreSQL diagnostics

A small [Model Context Protocol](https://modelcontextprotocol.io/) server that gives an agent
read-mostly diagnostic tools for Amazon Aurora PostgreSQL and Amazon RDS for PostgreSQL. It is
the code behind the guardrails the workshop agent ran under. Every SQL statement it issues is
checked against a default-deny allow list first, so a statement that is not a known safe read
never reaches your database.

It is a starter, not a product. Read the safety model below, run the tests, and try it on a
database you can afford to lose before you point an agent at anything else.

## What it holds

| Path | What it is |
|---|---|
| `aurora_pg_guardrails/allowlist.py` | The default-deny SQL allow list. This is the safety authority. |
| `aurora_pg_guardrails/executor.py` | The chokepoint every statement goes through, and read-only wrappers. |
| `aurora_pg_guardrails/data_api_executor.py` | Runs statements through the Amazon RDS Data API. |
| `aurora_pg_guardrails/psycopg_executor.py` | Runs statements over a direct PostgreSQL connection. |
| `aurora_pg_guardrails/tools.py` | The diagnostic tools and the fixed SQL behind each. |
| `aurora_pg_guardrails/server.py` | Registers the tools with an MCP server. |
| `aurora_pg_guardrails/validation.py` | Checks identifiers before they are placed in SQL. |
| `tests/` | The allow list's adversarial test corpus, and tests for each module. |
| `constraints.txt` | Exact versions of every package, the same set the workshop ran on. |

The workshop also had diagnostics that call its own scenario code (`scenario_bridge.py`). They are
left out, because they only work inside the workshop. The server registers every other tool.

## Install

You need Python 3.13. Use a virtual environment. Install pip at its pinned version first, then
install with the pinned versions in `constraints.txt`, so the packages you get are the ones the
tests ran on.

```bash
cd mcp-server
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install pip=={{pip_version}}
python -m pip install -c constraints.txt -e '.[server,dev]'
```

Check that nothing conflicts, then run the tests:

```bash
python -m pip check
python -m pytest -q
```

The tests need no database and no AWS account.

## Configure

The server builds its database connection from environment variables. Put no secret in a file
you commit.

**RDS Data API** (set `AURORA_CLUSTER_ARN` and this is the default):

```bash
export AURORA_SQL_BACKEND=data-api
export AURORA_CLUSTER_ARN='<the cluster ARN>'
export AURORA_SECRET_ARN='<the ARN of the secret holding the database login>'
export AURORA_DATABASE='<database name>'
export AWS_REGION='<region>'
```

Credentials come from the normal AWS credential chain. Enable the Data API on the cluster first.

**Direct connection** (psycopg, which reads the standard libpq variables):

```bash
export AURORA_SQL_BACKEND=psycopg
export PGHOST='<writer endpoint>' PGDATABASE='<database>' PGUSER='<login>' PGSSLMODE=require
export PGPASSWORD='<password, from your secrets manager>'
```

Use a dedicated login for the server. The workshop agent's login could read statistics views
and nothing else, as `guardrails/README.md` describes. Create yours the same way: not a
superuser, a member of `pg_read_all_stats`, no `pg_signal_backend`, and read-only by default.
`get_slow_queries` also needs the `pg_stat_statements` extension created in the database.

## Run it

```bash
python -m aurora_pg_guardrails.server
```

The server speaks MCP over standard input and output. To use it from an MCP client, point the
client at `.venv/bin/python` with the arguments `-m aurora_pg_guardrails.server` and the
environment variables above.

To see which tools the server offers, without a database, start it with made-up Data API settings
and ask it to list its tools. Nothing connects until a tool is called:

```bash
AURORA_SQL_BACKEND=data-api AURORA_CLUSTER_ARN=placeholder AURORA_SECRET_ARN=placeholder \
  AURORA_DATABASE=placeholder AWS_REGION=us-east-1 python - <<'PY'
import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    params = StdioServerParameters(command="python", args=["-m", "aurora_pg_guardrails.server"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            for tool in (await session.list_tools()).tools:
                print(tool.name)

asyncio.run(main())
PY
```

It prints these thirteen tools, each a read except the last, which only inspects a session:

```text
get_vacuum_status
get_index_usage
get_fk_index_gaps
get_invalid_indexes
get_table_stats
explain_query_plan
get_session_census
get_relation_lock_census
get_replication_slot_status
get_index_build_progress
get_lock_info
get_slow_queries
recommend_terminate_backend
```

## Safety model

- **Default deny.** A statement runs only if its parsed form is a known safe shape. The reasons
  are listed in `guardrails/README.md`. Anything else is refused with a plain reason.
- **One chokepoint.** Tools never talk to the database. They call an executor, and the executor
  checks every statement first, so a tool cannot skip the check by mistake.
- **No mutating tool by default.** `python -m aurora_pg_guardrails.server` serves the advisory
  surface: reads, and `recommend_terminate_backend`, which only inspects a session. It returns an
  approval target for a person to review: the session's application name and role, and the
  details that identify this one run of it. It returns no SQL and never ends a session. A separate
  executor you write would have to look the session up again and run the command only after the
  person approves.
- **Mutations stay off unless you ask twice.** `create_index` and `run_vacuum` exist only on the
  operations server, which you must start yourself, and each refuses to run unless
  `AURORA_MCP_ALLOW_MUTATIONS=1` is set before the server starts (`WORKSHOP_ALLOW_MUTATIONS`
  is accepted as the same switch; when both are set, `AURORA_MCP_ALLOW_MUTATIONS` decides):

  ```bash
  AURORA_MCP_ALLOW_MUTATIONS=1 python -c \
    "from aurora_pg_guardrails.server import build_executor_server; build_executor_server().run()"
  ```

  Both are bounded: `CREATE INDEX CONCURRENTLY`, and `VACUUM` or `ANALYZE` of one named table
  (`VACUUM FULL` is refused).
- **Validated inputs.** A table or column name is checked before it goes into SQL.

The allow list judges the shape of one statement. It does not decide whether a permitted read is
a good idea. Keep the database login narrow as well, so that a mistake in either layer is not
the last one.

## Extend the allow list safely

Add one thing at a time, with a test, and only when a tool or an investigation needs it. Never
add a function or setting because it looks harmless. A function can run code, read a file or
change state even when its name sounds like a read.

This example adds `pg_conf_load_time()`, which returns when the server last loaded its
configuration. It reads one value and changes nothing.

1. Check that it is refused today:

   ```bash
   python -c "from aurora_pg_guardrails.allowlist import block_reason; print(block_reason('SELECT pg_conf_load_time()'))"
   ```

   It prints `Function pg_conf_load_time is not on the diagnostic function allowlist`.
2. Read the function's page in the PostgreSQL documentation. Confirm it takes no file path or
   command, writes nothing and takes no lock.
3. Add its name to `_ALLOWED_READ_FUNCTIONS` in `aurora_pg_guardrails/allowlist.py`, with a
   comment that says why a tool needs it.
4. Add a test in `tests/`, in a new file such as `tests/test_my_additions.py`:

   ```python
   from aurora_pg_guardrails.allowlist import block_reason


   def test_the_configuration_load_time_is_a_permitted_read():
       assert block_reason("SELECT pg_conf_load_time()") is None


   def test_a_neighbouring_function_that_changes_state_is_still_refused():
       assert block_reason("SELECT pg_reload_conf()") is not None
   ```
5. Run all the tests, not only yours, so you see if the change opens something the corpus
   forbids:

   ```bash
   python -m pytest -q
   ```

To allow one more setting for `current_setting`, `SHOW` or `pg_settings`, add its exact name to
`_ALLOWED_SETTINGS` the same way. Never add a setting from `_SENSITIVE_SETTINGS`: those name a
file, a command or a key.
