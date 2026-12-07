"""The Code Editor host's setup survives a reboot instead of failing the stack.

An account's patch association can install updates on a new instance within a minute of
launch and reboot it, 3 minutes into a 20-minute setup (the us-east-1 own-account proof of
9 November 2026). Setup therefore runs as a systemd unit that starts again on every boot until
the bootstrap writes its ready marker, and neither failure path signals CloudFormation while
the host is shutting down. The shell functions are run under bash with stub commands.
"""

from __future__ import annotations

import os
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
LAUNCH = TEMPLATE["Resources"]["CodeEditorLaunchTemplate"]
USER_DATA = LAUNCH["Properties"]["LaunchTemplateData"]["UserData"]["Fn::Base64"]["Sub"]
BOOTSTRAP = LAUNCH["Metadata"]["AWS::CloudFormation::Init"]["config"]["files"][
    "/usr/local/sbin/eval-skills-bootstrap"
]["content"]["Sub"]
READY = "/var/lib/eval-skills/bootstrap-ready"
BASH = shutil.which("bash") or "/bin/bash"


def heredoc(text: str, name: str) -> str:
    """The body of the ``<<'NAME'`` heredoc in ``text``."""
    return text.split(f"<<'{name}'\n", 1)[1].split(f"\n{name}\n", 1)[0]


def function(text: str, name: str) -> str:
    """The shell function ``name`` from ``text``, dedented."""
    body = text.split(f"{name}() {{", 1)[1]
    lines, depth = [], 1
    for line in body.splitlines(keepends=True):
        depth += line.count("{") - line.count("}")
        lines.append(line)
        if depth == 0:
            break
    return textwrap.dedent(f"{name}() {{" + "".join(lines))


def run(script: str, tmp_path: Path, system_state: str) -> tuple[int, list[str]]:
    """Run ``script`` with stub systemctl, curl and readiness helper; return (status, calls)."""
    stubs = tmp_path / "bin"
    stubs.mkdir(exist_ok=True)
    calls = tmp_path / "calls"
    calls.write_text("")
    for name, body in {
        "systemctl": f'echo "systemctl $*" >> {calls}; echo {system_state}',
        "curl": f'echo "curl $*" >> {calls}',
    }.items():
        stub = stubs / name
        stub.write_text(f"#!/bin/bash\n{body}\n")
        stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}"}
    done = subprocess.run(  # noqa: S603 - resolved bash on the template's own shell
        [BASH, "-c", script], env=env, capture_output=True, text=True
    )
    return done.returncode, [c for c in calls.read_text().splitlines() if c.startswith("curl")]


def test_user_data_installs_a_unit_that_runs_setup_on_each_boot_until_ready() -> None:
    unit = heredoc(USER_DATA, "UNIT")
    assert f"ConditionPathExists=!{READY}" in unit
    assert "ExecStart=/usr/local/sbin/eval-skills-setup" in unit
    assert "Type=simple" in unit, "a oneshot unit would hold multi-user.target for 20 minutes"
    assert "After=network-online.target" in unit and "Wants=network-online.target" in unit
    assert "WantedBy=multi-user.target" in unit
    assert "Environment=HOME=/root" in unit
    started = USER_DATA.split("<<'UNIT'", 1)[1]
    assert "systemctl enable eval-skills-setup.service" in started
    assert "systemctl start --no-block eval-skills-setup.service" in started
    assert "/usr/local/sbin/eval-skills-bootstrap" not in started, "cloud-init must not run it"


def test_the_setup_unit_runs_cfn_init_and_then_the_bootstrap() -> None:
    setup = heredoc(USER_DATA, "SETUP")
    assert setup.index("cfn-init") < setup.index("/usr/local/sbin/eval-skills-bootstrap")
    assert "trap fail_bootstrap ERR" in setup
    assert f"touch {READY}" in BOOTSTRAP, "the marker the unit's condition reads"


def test_a_failure_while_the_host_shuts_down_sends_nothing(tmp_path: Path) -> None:
    setup = heredoc(USER_DATA, "SETUP")
    script = function(setup, "host_is_stopping") + function(setup, "fail_bootstrap")
    script = script.replace("/usr/local/sbin/eval-skills-readiness-failed", "true")
    script += "fail_bootstrap\n"
    assert run(script, tmp_path, "stopping") == (0, [])
    status, calls = run(script, tmp_path, "running")
    assert status == 0 and len(calls) == 1 and '"Status":"FAILURE"' in calls[0]


def test_the_bootstrap_does_not_report_a_reboot_as_a_failure(tmp_path: Path) -> None:
    signal = function(BOOTSTRAP, "signal_stack").replace("${BootstrapWaitHandle}", "handle")
    script = (
        function(BOOTSTRAP, "host_is_stopping")
        + signal
        + f"SIGNAL_MARKER={tmp_path}/signalled\n"
        + 'signal_stack FAILURE "Bootstrap failed near line 467"\necho after\n'
    )
    status, calls = run(script, tmp_path, "stopping")
    assert (status, calls) == (0, [])
    status, calls = run(script, tmp_path, "running")
    assert status == 0 and len(calls) == 1 and "Bootstrap failed near line 467" in calls[0]


def test_the_ready_signal_names_a_setup_that_a_reboot_interrupted(tmp_path: Path) -> None:
    block = BOOTSTRAP.split("setup_boots=", 1)[1].split("signal_stack SUCCESS", 1)[0]
    runs = tmp_path / "setup-runs"
    script = textwrap.dedent("setup_boots=" + block).replace(
        "/var/lib/eval-skills/setup-runs", str(runs)
    )
    script += 'echo "$ready"\n'
    runs.write_text("Host setup run on boot aaaa, 2026-11-09T07:40:31Z\n")
    one = subprocess.run(  # noqa: S603 - resolved bash on the template's own shell
        [BASH, "-c", script], capture_output=True, text=True, check=True
    )
    assert one.stdout.strip() == "Code Editor, AgentEats and private origin listeners are ready"
    runs.write_text(runs.read_text() + "Host setup run on boot bbbb, 2026-11-09T07:43:13Z\n")
    two = subprocess.run(  # noqa: S603 - resolved bash on the template's own shell
        [BASH, "-c", script], capture_output=True, text=True, check=True
    )
    assert "setup resumed across 2 boots after a reboot interrupted it" in two.stdout


def test_each_setup_run_appends_to_the_log_and_is_counted() -> None:
    assert "tee -a /var/log/eval-skills-bootstrap.log" in BOOTSTRAP
    assert "| tee -a /var/lib/eval-skills/setup-runs" in BOOTSTRAP
