FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.13-slim@sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0 AS builder
WORKDIR /app
RUN python -m venv /app/.venv
COPY agents/agentcore-runtime/requirements.txt /app/requirements.txt
RUN /app/.venv/bin/pip install --no-cache-dir --require-hashes -r requirements.txt

FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.13-slim@sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 1001 --create-home agent
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --chown=agent:agent agents/agentcore-runtime/app.py /app/agents/agentcore-runtime/app.py
COPY --chown=agent:agent agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py /app/agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py
COPY --chown=agent:agent backend/workshop_backend/__init__.py backend/workshop_backend/agentcore_auth.py backend/workshop_backend/completion_record.py backend/workshop_backend/observation_format.py backend/workshop_backend/request_size.py /app/backend/workshop_backend/
COPY --chown=agent:agent mcp-server/aurora_pg_guardrails/allowlist.py /app/mcp-server/aurora_pg_guardrails/allowlist.py
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
# AgentCore Observability: ADOT's distro and configurator, chosen explicitly because the
# plain opentelemetry-distro is installed alongside it. AgentCore Runtime supplies the
# exporter endpoints and resource attributes.
ENV OTEL_PYTHON_DISTRO=aws_distro OTEL_PYTHON_CONFIGURATOR=aws_configurator
# These two settings keep message content out of exported spans: the 27 September proof
# found no prompts, skills or answers in them. Tool spans still carry each call's arguments
# and results (gen_ai.tool.call.arguments and .result); these settings do not remove them.
# docs/agent-platform-status.md has the evidence and how to turn content capture on.
ENV OTEL_SEMCONV_STABILITY_OPT_IN="gen_ai_unredacted_attributes=" OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=false
USER agent
EXPOSE 8080
CMD ["opentelemetry-instrument", "uvicorn", "app:app", "--app-dir", "agents/agentcore-runtime", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
