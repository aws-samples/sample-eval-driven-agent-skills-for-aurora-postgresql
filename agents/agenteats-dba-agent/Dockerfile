# Self-contained Aurora PostgreSQL investigation agent -- A2A "Remote Agent" for AWS DevOps Agent.
#
# INDEPENDENT image: only public PyPI packages. No Amazon-internal framework, no sibling src/
# trees from the wider repo. The build context is THIS directory (environment/).
#
# ARM64 is REQUIRED by AgentCore Runtime: an x86 image fails at startup with "exec format
# error". Build with `--platform linux/arm64` (the workshop's CloudFormation stack builds it
# on ARM64 with CodeBuild).
#
#   docker buildx build --platform linux/arm64 -t apg-investigation-agent:latest .
#
# (run from environment/)

FROM --platform=linux/arm64 public.ecr.aws/docker/library/python:3.13-slim@sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    # A2A/AgentCore contract: serve on port 9000, host 0.0.0.0.
    AGENT_PORT=9000 \
    APG_SERVE=1

WORKDIR /app

# --- Dependencies first, for layer caching ---
# requirements.txt is generated before a build: run
# `uv export --no-hashes --no-emit-project -o requirements.txt` first.
COPY requirements.txt /app/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/requirements.txt

# --- The agent package + entrypoint ---
COPY src /app/src
COPY main.py /app/main.py
COPY pyproject.toml /app/pyproject.toml
# pyproject.toml declares readme = "README.md"; uv_build reads it during `pip install /app`.
COPY README.md /app/README.md

# --- SKILLS baked into the image ---
# APG_SKILLS entries that are FOLDER PATHS are read from the CONTAINER filesystem at startup by
# load_skills() (SKILL.md body + references/ folded in) and inlined into the system prompt, so the
# skill folders must exist INSIDE the image. This repo does not ship a default skills/ or
# example_skills/ directory at this package's root (see PROVENANCE.json for why); add a matching
# `COPY <top-level-dir> /app/<top-level-dir>` line here for whatever PATH
# skill APG_SKILLS references (e.g. `governance/aurora_remediation_approval_policy`), so a skill
# folder still gets baked in for a given deployment. If you keep per-database skills in a directory
# of your own, either add it to APG_SKILLS (which triggers the auto-injection) or COPY it explicitly.
# The vendored governance skill is copied here so the apply env default never rewrites this file.
COPY governance /app/governance

# Install the package so `import environment` works without PYTHONPATH juggling.
RUN pip install --no-deps /app

EXPOSE 9000

# Health check mirrors AgentCore's GET /ping.
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:9000/ping').status==200 else 1)" || exit 1

CMD ["python", "/app/main.py"]
