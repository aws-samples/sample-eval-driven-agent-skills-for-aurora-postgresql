"""The executor login and the reader endpoint are required: retry, then fail the stack.

Until 9 November 2026 a failed ``provision-executor-login.py`` or a reader endpoint that did not
answer as a replica only warned, and the stack completed with Friday and Sunday unusable. Each
step now retries a bounded number of times and then signals FAILURE with a reason that names it.
The bootstrap's own shell blocks run under bash with stub commands.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
FILES = TEMPLATE["Resources"]["CodeEditorLaunchTemplate"]["Metadata"]["AWS::CloudFormation::Init"][
    "config"
]["files"]
BOOTSTRAP = FILES["/usr/local/sbin/eval-skills-bootstrap"]["content"]["Sub"]
WAIT_CONDITION_SECONDS = int(
    TEMPLATE["Resources"]["BootstrapWaitCondition"]["Properties"]["Timeout"]
)
# The Bedrock preflight may spend 600 s waiting (MODEL_WAIT_BUDGET in scripts/preflight.sh);
# both steps together must leave room for it and for the installs inside the 2,700 s wait.
STEP_BUDGET_SECONDS = 900
BASH = shutil.which("bash") or "/bin/bash"

STUBS = r"""
sudo() {
  case "$*" in
    *provision-executor-login*) kind=executor ;;
    *pg_is_in_recovery*) kind=reader ;;
    *) return 0 ;;
  esac
  n=$(( $(cat "$CALLS/$kind.count" 2>/dev/null || echo 0) + 1 ))
  echo "$n" > "$CALLS/$kind.count"
  if [ "$FAIL_FIRST" = always ] || [ "$n" -le "$FAIL_FIRST" ]; then
    if [ "$kind" = reader ]; then
      [[ "$*" =~ PGCONNECT_TIMEOUT=([0-9]+) ]] && echo "${BASH_REMATCH[1]}" >> "$CALLS/seconds"
      echo "psql: error: connection to server failed (attempt $n)" >&2
      echo f
      return 0
    fi
    return 7
  fi
  [ "$kind" = reader ] && echo t
  return 0
}
timeout() { echo "$1" >> "$CALLS/seconds"; shift; "$@"; }
sleep() { echo "$1" >> "$CALLS/seconds"; }
install() { mkdir -p "${@: -1}"; }
chown() { :; }
signal_stack() { echo "$1|$2" >> "$CALLS/signals"; }
"""


def block(name: str) -> str:
    """The text between ``# BEGIN name`` and ``# END name``, dedented; empty when absent."""
    found = re.search(rf"# BEGIN {name}\n(.*?)\n\s*# END {name}", BOOTSTRAP, re.S)
    return textwrap.dedent(found.group(1)) if found else ""


def run(tmp_path: Path, blocks: list[str], fail_first: str) -> tuple[int, Path]:
    calls = tmp_path / "calls"
    calls.mkdir(exist_ok=True)
    home = tmp_path / "workshop"
    body = "\n".join(blocks)
    body = body.replace("${ReaderEndpoint}", "reader.example")
    body = body.replace("${DatabaseSecretPlaintext.username}", "u")
    body = body.replace("${DatabaseName}", "d")
    # The template's bootstrap has this trap; fail_step must not trip it on top of its signal.
    trap = "trap 'signal_stack FAILURE \"Bootstrap failed near line $LINENO\"' ERR\n"
    prelude = f"WORKSHOP_USER=participant\nWORKSHOP_HOME={home}\nset -Eeuo pipefail\n"
    script = prelude + STUBS + trap + body
    env = {**os.environ, "CALLS": str(calls), "FAIL_FIRST": fail_first}
    done = subprocess.run(  # noqa: S603 - resolved bash on the template's own shell
        [BASH, "-c", script], env=env, capture_output=True, text=True
    )
    (calls / "stderr").write_text(done.stderr)
    return done.returncode, tmp_path


def lines(path: Path, name: str) -> list[str]:
    target = path / "calls" / name
    return target.read_text().splitlines() if target.exists() else []


def seconds(path: Path) -> int:
    return sum(int(s) for s in lines(path, "seconds"))


def test_the_blocks_exist() -> None:
    assert block("step retry") and block("executor login guard") and block("reader endpoint check")


def test_a_transient_executor_failure_is_retried_and_recorded_ready(tmp_path: Path) -> None:
    status, path = run(tmp_path, [block("step retry"), block("executor login guard")], "2")
    assert status == 0
    assert lines(path, "executor.count") == ["3"]
    record = json.loads((tmp_path / "workshop/.local/readiness/executor-login.json").read_text())
    assert record["status"] == "ready" and record["exit_code"] == 0
    assert lines(path, "signals") == []


def test_an_executor_login_that_never_provisions_fails_the_stack(tmp_path: Path) -> None:
    status, path = run(tmp_path, [block("step retry"), block("executor login guard")], "always")
    assert status == 1
    assert int(lines(path, "executor.count")[0]) >= 2, "retried before failing"
    [signal] = lines(path, "signals")
    assert signal.startswith("FAILURE|") and "executor login" in signal.lower()
    assert "exit 7" in signal
    record = json.loads((tmp_path / "workshop/.local/readiness/executor-login.json").read_text())
    assert record["status"] == "failed" and record["exit_code"] == 7, "readiness sees the same"
    assert seconds(path) <= STEP_BUDGET_SECONDS


def test_a_reader_endpoint_that_becomes_a_replica_passes(tmp_path: Path) -> None:
    status, path = run(tmp_path, [block("step retry"), block("reader endpoint check")], "2")
    assert status == 0 and lines(path, "reader.count") == ["3"]
    assert lines(path, "signals") == []


def test_a_reader_endpoint_that_never_answers_as_a_replica_fails_the_stack(
    tmp_path: Path,
) -> None:
    status, path = run(tmp_path, [block("step retry"), block("reader endpoint check")], "always")
    assert status == 1
    assert int(lines(path, "reader.count")[0]) >= 2, "retried before failing"
    [signal] = lines(path, "signals")
    assert signal.startswith("FAILURE|") and "reader endpoint" in signal.lower()
    logged = "\n".join(lines(path, "stderr"))
    assert "psql said: psql: error: connection to server failed (attempt 6)" in logged
    assert "attempt 7" not in logged and "\n" not in signal
    assert "connection to server failed" not in signal, "psql's text stays out of the reason"
    # 5 pauses of 15, 30, 45, 60 and 75 s, plus PGCONNECT_TIMEOUT (15 s) for each of 6 attempts.
    assert seconds(path) == 225 + 6 * 15
    assert seconds(path) <= STEP_BUDGET_SECONDS


def test_both_steps_together_fit_inside_the_wait_condition(tmp_path: Path) -> None:
    executor, reader = tmp_path / "executor", tmp_path / "reader"
    executor.mkdir()
    reader.mkdir()
    run(executor, [block("step retry"), block("executor login guard")], "always")
    run(reader, [block("step retry"), block("reader endpoint check")], "always")
    worst = seconds(executor) + seconds(reader)
    assert 0 < worst <= STEP_BUDGET_SECONDS
    assert worst + 600 + 600 < WAIT_CONDITION_SECONDS, "leaves room for preflight and installs"


def test_the_fallback_readiness_reason_names_both_steps() -> None:
    script = FILES["/usr/local/sbin/eval-skills-readiness-failed"]["content"]
    bootstrap_reasons = re.findall(r'fail_step "([^"]+)"', BOOTSTRAP)
    assert len(bootstrap_reasons) == 2
    for phrase in ("Executor login provisioning failed", "Reader endpoint did not answer"):
        assert any(r.startswith(phrase) for r in bootstrap_reasons)
        assert f'"{phrase}"' in script


def test_the_new_blocks_use_only_template_parameters_in_dollar_braces() -> None:
    """A bare shell ``${NAME}`` in the Fn::Sub template would be read as a parameter."""
    known = {"ReaderEndpoint", "DatabaseSecretPlaintext.username", "DatabaseName"}
    for name in ("step retry", "executor login guard", "reader endpoint check"):
        text = re.search(rf"# BEGIN {name}\n(.*?)\n\s*# END {name}", BOOTSTRAP, re.S)
        assert text, name
        used = set(re.findall(r"\$\{([^}]*)\}", text.group(1)))
        assert used <= known, f"{name}: {sorted(used - known)}"
