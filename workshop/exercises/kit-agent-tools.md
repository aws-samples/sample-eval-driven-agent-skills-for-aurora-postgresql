# What the workshop agent ran

The AgentEats Agent in the live comparison was one Amazon Bedrock model with nine read-only
tools. This page says which model, which limits, what each tool reads and what kept it read-only.
`agent-config.json` holds the same model, tools and limits in the form the harness reads.

## Model and limits

- **Model:** `{{model}}`, an Amazon Bedrock inference profile ID. Use a model your own account has
  enabled; see `examples/` for adapters that take the model from a config file.
- **Tool calls:** at most {{tool_calls}} diagnostic calls in one investigation, and a further
  {{refused_calls}} calls the boundary may refuse beside them.
- **Model turns:** at most {{model_turns}}.
- **Time:** one investigation may run for {{seconds}} seconds in all. After {{turn_seconds}} seconds
  no new model turn starts. A turn already under way, the final answer and closing the Gateway
  connection share the last {{leftover}} seconds.
- **Answer size:** the model may write up to {{max_tokens}} tokens in a turn, shared between its
  reasoning, its tool calls and its answer.

Both runs of a comparison, Without skill and With skill, had the same model, tools and limits.

## The nine tools

| What it does | Tool name | What it reads |
|---|---|---|
{{tool_rows}}

The agent had no tool that changes the database. The tools that act on a database, such as
ending a session, belonged to a separate executor that AgentCore Policy refused the agent.

## What kept it read-only

Three layers, each one a check the others do not depend on.

1. **The database login.** The tools reached the database as a dedicated login that could read
   statistics and almost nothing else, with sessions that start read-only. `guardrails/README.md`
   lists what that login may do.
2. **The Runtime, before the Gateway.** Every call passed a boundary in the agent's Runtime
   before it was sent. For `execute_read_only_db_query` the statement had to pass the SQL allow
   list (`block_reason`, then `read_only_block_reason` with plan-only EXPLAIN). A region other
   than the event's, or a database outside the configured list, was refused. Calls that read a
   time window could not start before the run began. A refused call was answered with its reason,
   so the agent could correct the next call, and counted against the refused-call limit.
3. **The Gateway and the diagnostics Lambda.** AgentCore Policy checked each call's pinned
   arguments (region, database identifiers and proxy) first. The Lambda behind the Gateway then
   repeated the SQL allow list and those pins before any AWS call, and refused an argument the
   tool does not declare. A database or log result above 100,000 bytes was cut to its leading
   rows with `truncated: true`; any other oversize result was refused.

`mcp-server/aurora_pg_guardrails/allowlist.py` is the allow list itself.

## Where the tool code is

`agent/gateway-tools/` holds the Lambda's code, as reference. It ran behind AgentCore Gateway at
the workshop and is not meant to run here.
