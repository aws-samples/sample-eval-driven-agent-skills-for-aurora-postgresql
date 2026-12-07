# AgentEats Agent

This is the AgentEats Agent: an Amazon Aurora PostgreSQL investigation agent built on the
Strands agent framework. It diagnoses performance problems (high CPU, memory, slow queries, lock
contention, connection issues, autovacuum and bloat, wait events) from four data sources: the
PostgreSQL catalog and statistics views (through the RDS Data API), PostgreSQL logs (CloudWatch
Logs Insights), CloudWatch metrics, and Performance Insights.

## Provenance

This agent is vendored from the contributed upstream DAT432 package: package `upstream-agent`,
path `demo/riv26/dat432`, commit `69bbd15e6ba8cc4caa224063de00beac4d221236`. `PROVENANCE.json`
maps every file here to its upstream path and SHA-256, marks the files that differ from upstream,
and gives the reason for each change. Files with no upstream counterpart (this README and
`.dockerignore`) are marked `"origin": "first-party"`.

Account-specific values in the vendored files (an AWS account ID, a Secrets Manager secret, IAM
role ARNs, an agent-space ID, an internal alias, a resource ID in a code comment) were replaced
with placeholders. The following upstream content was not vendored: the `cases/` tree, the
`skills/` folder and the other `example_skills/` folders (DAT428 content), the `README_*.md`
documents, `scripts/build_apply_yaml.py`, and the real `environment.env` and
`environment.apply.env` files. Some of those files contain account-specific configuration for
the upstream deployment. Comments in the vendored code that mention `README_agentcore.md`,
`README_agentspace.md` or `README_apply_agent.md` refer to those upstream documents.

## What the investigation agent enforces, and what it does not

SQL passed to `execute_read_only_db_query` must start with `SELECT`, `WITH` or a plan-only
`EXPLAIN`; `EXPLAIN ANALYZE` is rejected because it executes the statement. The query then runs
inside a transaction that first issues `SET TRANSACTION READ ONLY`, so a data-modifying statement
that passes the prefix check (for example `WITH d AS (DELETE ...) SELECT ...`) cannot commit.
CloudWatch Logs Insights, CloudWatch `GetMetricData` and the Performance Insights APIs only read.

These two checks stop data and schema writes. They do not stop privileged functions that a
`SELECT` can call: `SELECT pg_terminate_backend(pid) FROM pg_stat_activity` passes the prefix
check, and a read-only transaction still allows `pg_terminate_backend` and `pg_cancel_backend`.
Read-only operation therefore depends on the database role behind `APG_SECRET_ARN`. PostgreSQL
lets a role run `pg_terminate_backend` and `pg_cancel_backend` on backends of any role it is a
member of, including its own, without `pg_signal_backend`, so `pg_signal_backend` alone does not
close this off. Give the agent a dedicated login used by nothing else, holding only
`pg_read_all_stats` and `SELECT` on the schemas it needs, and no `pg_signal_backend`,
`rds_superuser` or superuser membership: the worst case is then that the agent ends its own
sessions, not another role's. `experiments/scenarios/tests/test_dba_agent.py` pins both
behaviours.

The workshop's live runs add a second layer: `investigate_midweek.py` and `investigate_week.py`
cancel any `execute_read_only_db_query` call that the repository's guardrail
(`aurora_pg_guardrails.allowlist.block_reason` and `read_only_block_reason`) refuses.

## Three modes

The same `src/environment/apg_investigation_agent.py` file runs in three ways:

1. **Local.** `./scripts/run_local.sh` runs the agent as a CLI (interactive, or single-shot with
   `--prompt`) using AWS credentials from your environment.
2. **Amazon Bedrock AgentCore Runtime.** The workshop deploys it with AWS CloudFormation: the
   Workshop Studio stack's live-agent template builds the image with CodeBuild (ARM64), stores it
   in Amazon ECR and creates an `AWS::BedrockAgentCore::Runtime`, with `agents/agentcore-runtime/`
   as the adapter and `scripts/stage-live-agent.py` staging the build. The upstream standalone
   deploy scripts are removed: they used the Amazon Bedrock AgentCore starter toolkit, which is
   no longer supported.
3. **AWS DevOps Agent agent space.** `./scripts/register_agentspace_subagent.sh` registers the
   deployed runtime as an external A2A remote agent, so an agent space can call it as a subagent.

## How the live experiments use it

The live-run scenarios (`experiments/scenarios/live-midweek/investigate_midweek.py`,
`experiments/scenarios/live-week/investigate_week.py`) load
`src/environment/apg_investigation_agent.py` by file path, pinned to the SHA-256 and upstream
commit in their config, so a recorded investigation names the exact bytes that produced it. The
investigation agent has no tool meant to change a database; a live run adds its own read-only
evidence tools and a proposal recorder, and a separate controller decides what executes.

The participant comparison runs the same file, unchanged, on Amazon Bedrock AgentCore Runtime
behind the first-party adapter `agents/agentcore-runtime/app.py`, over HTTP rather than A2A.
Its tools do not run in the Runtime: the AgentCore Gateway target `AgentEatsDiagnostics`
(`agents/agentcore-diagnostics/`) imports this module's tool code and serves it, and AgentCore
Policy forbids the agent every executor tool. See `docs/agent-platform-status.md`.

## The apply agent is an optional, non-default extension

`src/environment/apg_apply_agent.py`, `apply_main.py`, `environment.apply.env.example` and
`run_apply_local.sh` vendor the upstream change-applying agent. Its
one tool, `execute_gated_query`, can apply a remediation to a database behind two checks:

- **Governance guard.** At start-up the agent refuses to run unless the loaded skills mention
  CHANGE RECORD, ROLLBACK and APPROVAL REQUEST. `load_skills` wraps every loaded skill in a
  sentence that contains all three terms, so any non-empty `APG_SKILLS` satisfies the guard,
  including an unrelated skill or a bare name that matches nothing. The guard only stops an empty
  skill list. `governance/aurora_remediation_approval_policy/SKILL.md` is the one skill here that
  defines those formats.
- **Approval gate.** Before applying, the agent checks that the APPROVAL REQUEST block names the
  resolved target instance (or its cluster), carries a change ticket (`MCM-` and at least four
  digits) when one is required, and records an approver and timestamp. It does not check the
  Region or Database in that target line, and it does not check that the SQL being applied
  matches the CHANGE RECORD: an approval recorded for one change authorizes any statement on that
  instance.

Upstream labels the apply agent for the DAT428 code-talk track. No DAT432 lab or live experiment
in this repository uses it. The DAT432 labs use their own executor (see `experiments/scenarios/`),
which binds ownership fresh for each run and authorizes every recovery action through Cedar.

The Dockerfile copies only `main.py` and always runs it, so an image built from it serves the
investigation agent, not the apply agent. This is upstream behaviour and has not been changed here.

## Skills

`load_skills()` turns each comma-separated entry of `APG_SKILLS` into system-prompt text. A path
to a folder containing `SKILL.md` is read from disk, with its `references/` folded in; for the
AgentCore runtime the folder must be inside the image, and the deploy scripts add a `COPY` line
for any path they do not find in the Dockerfile. A bare name is passed to the model as a reference
to a skill registered in the DevOps Agent agent space. This package vendors only
`governance/aurora_remediation_approval_policy`, which the Dockerfile copies. The DAT432
live-experiment skills live in `experiments/scenarios/skills/` and
`experiments/scenarios/live-midweek/comparison/skill/` and are loaded by the live-run scripts, not
through `APG_SKILLS`.

## Deploying

The local mode and every script below are vendored from upstream with the changes recorded in
`PROVENANCE.json`. This repository's tests run the SQL guard, skill loading, the governance guard,
the approval gate, the IAM template rendering and the role-creation scripts against stubbed AWS
calls.

On 23 September 2026 a staged copy of this agent was deployed to Amazon Bedrock AgentCore Runtime
(container) in a development account and used to investigate a live probe on the workshop Aurora
cluster; see `docs/evidence/hosted-dba-agent-2026-09-23.json`. Registering the deployed runtime as
a remote agent in the AWS DevOps Agent agent space (mode 3) was attempted from the same account
and refused: "Only external accounts and exempted accounts are allowed at this time." Mode 3
therefore needs either an exemption from that same-account gate or a runtime deployed in a
different account from the agent space.

1. `cp environment.env.example environment.env` and fill in your account, region, writer instance,
   Secrets Manager secret (the complete ARN, including its random suffix) and
   `DATA_API_CLUSTER_ARN`. Do the same with `environment.apply.env.example` only if you intend to
   deploy the optional apply agent. Both files are git-ignored once copied.
2. `./scripts/setup.sh` checks prerequisites (`uv`, `aws`, `jq`) and runs `uv sync`.
3. Local: `./scripts/run_local.sh --prompt "why is CPU high?"`.
4. AgentCore: deploy through the workshop's CloudFormation stack (mode 2). For a Runtime of your
   own, `./scripts/create_agentcore_execution_role.sh` creates an execution role with the
   permissions this agent needs; set `AGENT_RUNTIME_ARN` in `environment.deployed.env` for the
   invoke, log and agent-card scripts.
5. DevOps Agent agent space: `./scripts/create_agentspace_invoke_role.sh`, then
   `./scripts/register_agentspace_subagent.sh`.

The role scripts render the policy templates in `examples/` from the env file before calling IAM:
`APG_ACCOUNT_ID`, `APG_REGION`, `APG_SECRET_ARN` (the secret is matched by name, so the policy
survives re-creating the secret), `DATA_API_CLUSTER_ARN` and `RUNTIME_NAME`. They stop without
calling IAM if a value is missing or malformed, or if any placeholder is left over. The execution
role may run Data API statements only against `DATA_API_CLUSTER_ARN`, and its log-delivery and
image-pull permissions are limited to the configured account and region. IAM cannot limit
`rds-data:ExecuteStatement` to reads; that depends on the agent's checks and the database role
described above.

The image receives only the paths the Dockerfile copies. The `.dockerignore` here applies to a
local `docker build` or `finch build`.

`./scripts/clean.sh` removes build and deploy artifacts (`.venv`, `requirements.txt`,
`*.deployed.env`) without touching source, docs or config.
