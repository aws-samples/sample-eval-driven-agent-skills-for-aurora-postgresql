# DBA Agent as an A2A remote agent on Bedrock AgentCore Runtime.
#
# The platform requires linux/arm64, a server on 0.0.0.0:9000, A2A at /, the agent card at
# /.well-known/agent-card.json and health at /ping. Built with --platform explicitly rather than
# relying on the host: a silently amd64 image is accepted by ECR and then fails to start in the
# runtime, which is an expensive way to learn about architecture.
# Official Python image published 2026-09-19; refresh the digest together with
# an OS/package advisory scan rather than retaining a vulnerable frozen base.
FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.13-slim@sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0

# strands-agents is DBA Agent itself; boto3 is its evidence plane (RDS Data API) and Bedrock client;
# pgparse and sqlparse are what the allowlist parses statements with, taken from mcp-server's declared
# dependencies rather than discovered one ImportError at a time, which is how the first two
# deployments found them. The A2A server itself is stdlib, so the image is the specialist and its dependencies and
# nothing more.
COPY constraints-reinvent-2026.txt /tmp/constraints-reinvent-2026.txt
RUN pip install --no-cache-dir --root-user-action=ignore \
        --constraint /tmp/constraints-reinvent-2026.txt \
        "strands-agents>=1.47,<2" \
        "boto3>=1.35" \
        "pgparse>=1.0.3,<2.0" \
        "sqlparse>=0.6.0"

# The layout mirrors the repository, because the agent's system prompt is loaded from disk relative
# to the repo root: agent_service.py resolves it as three parents up, so workshop_backend has to sit
# under /app/backend and agents/ and skills/ have to be at /app. Flattening this made repo_root
# resolve to / and the agent refused to start unguided, which is the correct behaviour and a
# confusing way to find out about a COPY path.
WORKDIR /app
COPY scenarios/aurora_pg_scenarios      /app/scenarios/aurora_pg_scenarios
COPY backend/workshop_backend           /app/backend/workshop_backend
# The guarded executor DBA Agent runs on. Omitting it deployed cleanly and then reported
# ModuleNotFoundError: aurora_pg_guardrails on the first invocation, with the specialist silently
# degraded to evidence-gathering only.
COPY mcp-server/aurora_pg_guardrails    /app/mcp-server/aurora_pg_guardrails
COPY agents                             /app/agents
COPY skills                             /app/skills
ENV PYTHONPATH=/app/scenarios:/app/backend:/app/mcp-server \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Provenance, supplied at build time. "unrecorded" is reported rather than omitted, so a response
# never looks provenanced when it is not.
ARG SOURCE_COMMIT=unrecorded
ENV AGENTEATS_AGENT_SOURCE_COMMIT=${SOURCE_COMMIT}

# The server needs nothing root can do: it binds an unprivileged port and reads
# the files copied above. A dependency flaw should not inherit the container's
# root either.
RUN useradd --system --uid 10001 --no-create-home agenteats-agent
USER agenteats-agent

EXPOSE 9000
CMD ["python", "-m", "aurora_pg_scenarios.agenteats.a2a_server"]
