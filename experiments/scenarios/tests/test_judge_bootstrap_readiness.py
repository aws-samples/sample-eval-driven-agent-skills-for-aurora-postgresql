"""Exercise the real shell gate across pending subscriptions and hard failures."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
# The shared wait budget is spent on the clock, so the stand-in sleep advances it.
FAKE_SLEEP = (
    'sleep() { SECONDS=$((SECONDS + $1)); [ -z "${SLEEP_LOG:-}" ] || echo "$1" >> "$SLEEP_LOG"; }\n'
)


def wait_budget(preflight: str) -> str:
    """The preflight block that defines the shared model wait budget."""
    after_begin = preflight.split("# BEGIN model wait budget\n", 1)[1]
    return after_begin.split("# END model wait budget", 1)[0]


@pytest.mark.parametrize(
    ("mode", "expected_code", "attempts"),
    [
        ("pending_once", 0, 2),
        ("subscription_once", 0, 2),
        ("pending_forever", 1, 13),
        ("invalid_contract", 1, 1),
    ],
)
def test_judge_contract_must_actually_pass(tmp_path, mode, expected_code, attempts):
    counter = tmp_path / "attempts"
    probe = tmp_path / "probe"
    probe.write_text(
        "#!/bin/bash\n"
        'n=0; [ ! -f "$COUNTER" ] || read -r n < "$COUNTER"\n'
        'n=$((n + 1)); echo "$n" > "$COUNTER"\n'
        'if [[ "$MODE" == invalid_contract ]]; then echo "Invalid judge schema"; exit 1; fi\n'
        'if [[ "$MODE" == subscription_once && "$n" == 1 ]]; then\n'
        '  echo "AccessDeniedException: Your AWS Marketplace subscription for this model"; exit 1\n'
        "fi\n"
        'if [[ "$MODE" == pending_forever || "$n" == 1 ]]; then\n'
        '  echo "AccessDeniedException: aws-marketplace:Subscribe pending"; exit 1\n'
        'fi\necho "PASS categorical verdict"\n'
    )
    probe.chmod(0o700)
    preflight = (ROOT / "scripts/preflight.sh").read_text()
    section = preflight.split('echo ">> 5/7', 1)[1].split('echo ">> 6/7', 1)[0]
    script = (
        "set -euo pipefail\nunset SKIP_BEDROCK_CHECK\n"
        'ok() { echo "$*"; }\nfail() { echo "$*"; exit 1; }\n'
        + FAKE_SLEEP
        + wait_budget(preflight)
        + 'echo ">> 5/7'
        + section
    )
    result = subprocess.run(  # noqa: S603 - fixed shell and extracted repository-owned gate
        ["/bin/bash", "-c", script],
        env={**os.environ, "COUNTER": str(counter), "MODE": mode, "WORKSHOP_PYTHON": str(probe)},
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == expected_code, result.stdout + result.stderr
    assert int(counter.read_text()) == attempts
    assert ("parseable categorical verdict" in result.stdout) == (expected_code == 0)


MARKETPLACE_REFUSALS = {
    "permissions": "AccessDeniedException: Model access is denied due to IAM user or service role"
    " is not authorized to perform the required AWS Marketplace actions"
    " (aws-marketplace:ViewSubscriptions, aws-marketplace:Subscribe)"
    " to enable access to this model.",
    "subscription": "AccessDeniedException: Your AWS Marketplace subscription for this model cannot"
    " be completed at this time.",
    "unavailable": "ServiceUnavailableException: Bedrock is unable to process your request.",
}


@pytest.mark.parametrize(
    ("refusal", "refused_calls", "expected_code", "calls"),
    [
        # AWS documents up to two minutes for a first-use subscription to complete.
        ("permissions", 4, 0, 6),
        ("subscription", 4, 0, 6),
        # Bedrock refusals outlast the old 10 attempts of 15 s; backoff spans about 10 minutes.
        ("unavailable", 11, 0, 13),
        # The last attempt follows a pause cut short to the time left, so none is wasted.
        ("unavailable", 12, 0, 14),
        ("unavailable", 13, 1, 13),
        ("permissions", None, 1, 13),
        ("invalid_model", None, 1, 3),
    ],
)
def test_model_access_waits_for_marketplace_activation(
    tmp_path, refusal, refused_calls, expected_code, calls
):
    counter = tmp_path / "calls"
    aws = tmp_path / "aws"
    message = MARKETPLACE_REFUSALS.get(refusal, "ValidationException: invalid model identifier")
    aws.write_text(
        "#!/bin/bash\n"
        'n=0; [ ! -f "$COUNTER" ] || read -r n < "$COUNTER"\n'
        'n=$((n + 1)); echo "$n" > "$COUNTER"\n'
        'if [[ -z "$REFUSED_CALLS" || "$n" -le "$REFUSED_CALLS" ]]; then\n'
        '  echo "$MESSAGE" >&2; exit 254\n'
        "fi\necho '{\"output\": {}}'\n"
    )
    aws.chmod(0o700)
    preflight = (ROOT / "scripts/preflight.sh").read_text()
    section = preflight.split('echo ">> 4/7', 1)[1].split('echo ">> 5/7', 1)[0]
    script = (
        "set -uo pipefail\nunset SKIP_BEDROCK_CHECK\n"
        'ok() { echo "$*"; }\nfail() { echo "$*"; exit 1; }\n'
        + FAKE_SLEEP
        + wait_budget(preflight)
        + "REGION=us-east-1 AGENT_MODEL=agent-model JUDGE_MODEL=judge-model\n"
        'echo ">> 4/7' + section
    )
    result = subprocess.run(  # noqa: S603 - fixed shell and extracted repository-owned gate
        ["/bin/bash", "-c", script],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "COUNTER": str(counter),
            "MESSAGE": message,
            "REFUSED_CALLS": "" if refused_calls is None else str(refused_calls),
        },
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == expected_code, result.stdout + result.stderr
    assert int(counter.read_text()) == calls
    assert ("model reachable: judge-model" in result.stdout) == (expected_code == 0)


def run_gate(tmp_path, script, env):
    """Run an extracted preflight section under bash with a stand-in clock and aws."""
    return subprocess.run(  # noqa: S603 - fixed shell and extracted repository-owned gate
        ["/bin/bash", "-c", script],
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", **env},
        capture_output=True,
        text=True,
        timeout=10,
    )


def test_judge_contract_keeps_its_floor_when_the_shared_budget_is_spent(tmp_path):
    probe = tmp_path / "probe"
    probe.write_text(
        '#!/bin/bash\nn=0; [ ! -f "$COUNTER" ] || read -r n < "$COUNTER"\n'
        'echo $((n + 1)) > "$COUNTER"\n'
        'echo "ServiceUnavailableException: Bedrock is unable to process your request."; exit 1\n'
    )
    probe.chmod(0o700)
    preflight = (ROOT / "scripts/preflight.sh").read_text()
    section = preflight.split('echo ">> 5/7', 1)[1].split('echo ">> 6/7', 1)[0]
    script = (
        "set -euo pipefail\nunset SKIP_BEDROCK_CHECK\n"
        'ok() { echo "$*"; }\nfail() { echo "$*"; exit 1; }\n'
        + FAKE_SLEEP
        + wait_budget(preflight)
        + "model_wait_deadline=$((SECONDS + 5))\n"
        'echo ">> 5/7' + section
    )
    env = {
        "COUNTER": str(tmp_path / "calls"),
        "SLEEP_LOG": str(tmp_path / "slept"),
        "WORKSHOP_PYTHON": str(probe),
    }
    result = run_gate(tmp_path, script, env)
    assert result.returncode == 1, result.stdout + result.stderr
    slept = sum(int(line) for line in (tmp_path / "slept").read_text().split())
    assert 118 <= slept <= 120  # the real clock may add a second or two
    assert int((tmp_path / "calls").read_text()) == 5


def test_judge_model_keeps_its_floor_when_the_agent_model_spends_the_budget(tmp_path):
    aws = tmp_path / "aws"
    aws.write_text(
        "#!/bin/bash\n"
        'model=""; while [ $# -gt 0 ]; do [ "$1" = --model-id ] && model="$2"; shift; done\n'
        'file="$COUNTER.$model"; n=0; [ ! -f "$file" ] || read -r n < "$file"\n'
        'n=$((n + 1)); echo "$n" > "$file"\n'
        'limit="$REFUSE_AGENT"; [ "$model" = judge-model ] && limit="$REFUSE_JUDGE"\n'
        'if [ "$n" -le "$limit" ]; then\n'
        '  echo "ServiceUnavailableException: Bedrock is unable to process your request." >&2\n'
        "  exit 254\nfi\necho '{\"output\": {}}'\n"
    )
    aws.chmod(0o700)
    preflight = (ROOT / "scripts/preflight.sh").read_text()
    section = preflight.split('echo ">> 4/7', 1)[1].split('echo ">> 5/7', 1)[0]
    script = (
        "set -uo pipefail\nunset SKIP_BEDROCK_CHECK\n"
        'ok() { echo "$*"; }\nfail() { echo "$*"; exit 1; }\n'
        + FAKE_SLEEP
        + wait_budget(preflight)
        + "REGION=us-east-1 AGENT_MODEL=agent-model JUDGE_MODEL=judge-model\n"
        'echo ">> 4/7' + section
    )
    env = {
        "COUNTER": str(tmp_path / "calls"),
        "SLEEP_LOG": str(tmp_path / "slept"),
        # The agent answers on its last attempt, with the whole shared budget gone.
        "REFUSE_AGENT": "12",
        # Four refusals take the judge's whole 120 s floor, the last pause cut short to fit it.
        "REFUSE_JUDGE": "4",
    }
    result = run_gate(tmp_path, script, env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "agent model reachable: agent-model" in result.stdout
    assert "judge model reachable: judge-model" in result.stdout
    slept = sum(int(line) for line in (tmp_path / "slept").read_text().split())
    assert 600 + 90 <= slept <= 600 + 120
