"""The optional coding coach installs its guardrails and records whether it is ready.

scripts/install-coding-coach.sh runs end to end against stand-in npm, claude, timeout and sleep
commands in a temporary root, so no package, model or network is touched. The guardrails file is
checked against each lab's manifest and scaffold, so a renamed folder or TODO step fails here.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from workshop_backend.lab_names import shown_lab

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/install-coding-coach.sh"
COACH = ROOT / "workshop/coach"
LABS = ("01-midweek-munch", "02-friday-frenzy", "03-super-bowl-sunday")
BASH = shutil.which("bash") or "/bin/bash"
#: The Claude Code release the script pins; the stand-in npm installs a claude that reports it.
VERSION = re.search(r"^PINNED_VERSION=(\S+)$", SCRIPT.read_text(), re.M).group(1)


def stand_ins(bin_dir: Path, prefix: Path, reply: str, version: str) -> None:
    """npm installs a claude that prints version and answers the preflight with reply."""
    bin_dir.mkdir(parents=True)
    claude = (
        "#!/bin/sh\n"
        f'[ "$1" = --version ] && {{ echo "{version} (Claude Code)"; exit 0; }}\n'
        f'echo "$AWS_REGION" > "{prefix}/../claude-region"\n'
        f'echo "{reply}"\n'
    )
    npm = (
        "#!/bin/sh\n"
        f'if [ "$1" = prefix ]; then echo "{prefix}"; exit 0; fi\n'
        f'mkdir -p "{prefix}/bin"\n'
        f'echo "$@" > "{prefix}/../npm-args"\n'
        f"cat > \"{prefix}/bin/claude\" <<'EOF'\n{claude}EOF\n"
        f'chmod +x "{prefix}/bin/claude"\n'
    )
    scripts = {
        "npm": npm,
        "timeout": '#!/bin/sh\nshift\nexec "$@"\n',
        "sleep": "#!/bin/sh\n",
        # No instance metadata off the host.
        "curl": "#!/bin/sh\nexit 7\n",
    }
    for name, body in scripts.items():
        path = bin_dir / name
        path.write_text(body)
        path.chmod(0o755)


def install(
    tmp_path: Path, reply: str, version: str = VERSION, region: str | None = "us-west-2"
) -> tuple[subprocess.CompletedProcess, dict[str, Path]]:
    """Run the installer as the participant, over a home and workshop that may already exist."""
    paths = {
        name: tmp_path / name for name in ("stubs", "npm", "home", "workshop", "bin", "profile")
    }
    shutil.copytree(COACH, paths["workshop"] / "workshop/coach", dirs_exist_ok=True)
    paths["home"].mkdir(exist_ok=True)
    stand_ins(paths["stubs"], paths["npm"], reply, version)
    env = {
        "PATH": f"{paths['stubs']}:{os.environ['PATH']}",
        "COACH_HOME": str(paths["home"]),
        "COACH_WORKSHOP": str(paths["workshop"]),
        "COACH_BIN_DIR": str(paths["bin"]),
        "COACH_PROFILE_D": str(paths["profile"]),
        "COACH_RUN_AS": "",
    }
    if region:
        env["AWS_REGION"] = region
    result = subprocess.run(  # noqa: S603 - resolved bash and the repository's own installer
        [BASH, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60
    )
    return result, paths


def readiness(paths: dict[str, Path]) -> dict:
    return json.loads((paths["workshop"] / ".local/readiness/coding-coach.json").read_text())


def test_a_ready_coach_has_its_guardrails_settings_and_onboarding(tmp_path):
    result, paths = install(tmp_path, "DAT432_CLAUDE_READY.")
    assert result.returncode == 0, result.stderr
    record = readiness(paths)
    assert (record["status"], record["step"], record["version"]) == ("ready", "preflight", VERSION)
    home = paths["home"]
    assert (home / ".claude/CLAUDE.md").read_text() == (COACH / "CLAUDE.md").read_text()
    assert json.loads((home / ".claude/settings.json").read_text()) == json.loads(
        (COACH / "settings.json").read_text()
    )
    onboarding = json.loads((home / ".claude.json").read_text())
    assert onboarding == {
        "hasCompletedOnboarding": True,
        "lastOnboardingVersion": VERSION,
        "hasIdeOnboardingBeenShown": {"vscode": True},
        "projects": {str(paths["workshop"]): {"hasTrustDialogAccepted": True}},
    }
    profile = (paths["profile"] / "agenteats-coding-coach.sh").read_text()
    assert "export CLAUDE_CODE_USE_BEDROCK=1" in profile
    assert "export ANTHROPIC_MODEL=global.anthropic.claude-sonnet-5" in profile
    assert "export CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1" in profile
    assert (paths["bin"] / "claude").resolve() == (paths["npm"] / "bin/claude").resolve()


def test_the_coach_calls_bedrock_in_the_hosts_region(tmp_path):
    """A us-west-2 host's role allows the inference profiles only in us-west-2 (9 Nov 2026)."""
    result, paths = install(tmp_path, "DAT432_CLAUDE_READY.", region="us-west-2")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "claude-region").read_text().strip() == "us-west-2"
    profile = (paths["profile"] / "agenteats-coding-coach.sh").read_text()
    assert "export AWS_REGION=us-west-2" in profile


def test_an_unknown_region_fails_instead_of_guessing_one(tmp_path):
    result, paths = install(tmp_path, "DAT432_CLAUDE_READY.", region=None)
    assert result.returncode == 1
    assert (readiness(paths)["status"], readiness(paths)["step"]) == (
        "failed",
        "AWS Region unknown",
    )
    assert not (tmp_path / "claude-region").exists(), "no Bedrock call in a guessed Region"


def test_the_bootstrap_passes_the_stacks_region_to_the_coach():
    template = (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text()
    assert (
        "AWS_REGION='${AWS::Region}' bash \"$WORKSHOP_HOME/scripts/install-coding-coach.sh\""
        in template
    )


def test_a_failed_preflight_is_recorded_and_left_to_the_bootstrap(tmp_path):
    result, paths = install(tmp_path, "AccessDeniedException: model not enabled")
    assert result.returncode == 1
    assert "coding coach unavailable: Bedrock preflight" in result.stderr
    assert (readiness(paths)["status"], readiness(paths)["step"]) == ("failed", "Bedrock preflight")


def test_the_pin_is_an_exact_stable_release():
    assert re.fullmatch(r"\d+\.\d+\.\d+", VERSION), f"{VERSION} is not an exact release"
    assert "@latest" not in SCRIPT.read_text()


def test_a_claude_other_than_the_pinned_release_is_not_ready(tmp_path):
    for other in ("2.1.233", "2.1.400"):
        result, paths = install(tmp_path / other, "DAT432_CLAUDE_READY.", version=other)
        assert result.returncode == 1
        record = readiness(paths)
        assert (record["status"], record["step"]) == ("failed", "version check")
        assert record["version"] == other
        assert not (paths["home"] / ".claude/CLAUDE.md").exists()


def test_the_pinned_release_is_installed_and_its_version_recorded(tmp_path):
    result, paths = install(tmp_path, "DAT432_CLAUDE_READY.")
    assert result.returncode == 0, result.stderr
    assert f"@anthropic-ai/claude-code@{VERSION}" in (tmp_path / "npm-args").read_text()
    assert readiness(paths)["version"] == VERSION
    assert readiness(paths)["model"] == "global.anthropic.claude-sonnet-5"


def test_onboarding_merges_with_a_config_the_preflight_wrote(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "home/.claude.json").write_text(json.dumps({"numStartups": 1}))
    result, paths = install(tmp_path, "DAT432_CLAUDE_READY.")
    assert result.returncode == 0, result.stderr
    onboarding = json.loads((paths["home"] / ".claude.json").read_text())
    assert onboarding["numStartups"] == 1
    assert onboarding["lastOnboardingVersion"] == VERSION


def test_guardrails_name_every_lab_folder_and_the_step_each_participant_writes():
    guardrails = (COACH / "CLAUDE.md").read_text()
    for lab in LABS:
        manifest = json.loads((ROOT / "labs" / lab / "lab.json").read_text())
        assert f"my-work/{lab}/" in guardrails, lab
        assert f"`{shown_lab(manifest['lab'])}`" in guardrails, lab
        scaffold = (ROOT / "labs" / lab / "SKILL.scaffold.md").read_text()
        for step in re.findall(r"TODO: write the (\[[a-z_]+\]) step", scaffold):
            assert f"`{step}`" in guardrails, (lab, step)
        if not re.search(r"TODO: write the \[", scaffold):
            for section in manifest["authored_sections"]:
                assert section in guardrails, (lab, section)


def test_the_coach_may_run_no_check_the_participant_runs():
    """How to coach gives every check to the participant; the coach's own commands only read."""
    guardrails = (COACH / "CLAUDE.md").read_text()
    assert "The participant runs the check, not you" in guardrails
    allowed = guardrails[guardrails.index("You may run these read-only commands") :]
    allowed = allowed[: allowed.index("\n- ")]
    assert re.findall(r"scripts/workshop\.py ([a-z-]+)", allowed) == ["status", "inspect"]


def test_settings_deny_the_secrets_and_the_solutions():
    deny = json.loads((COACH / "settings.json").read_text())["permissions"]["deny"]
    assert {"Read(//workshop/.env)", "Read(~/.pgpass)"} <= set(deny)
    assert "Read(//workshop/labs/*/reference/**)" in deny


def test_settings_keep_the_coach_asking_before_it_acts():
    # Claude Code 2.1.306 starts in auto mode, and asks once to keep it, unless a setting turns
    # auto mode off: the coach must ask before each command it runs on the participant's host.
    permissions = json.loads((COACH / "settings.json").read_text())["permissions"]
    assert permissions["defaultMode"] == "manual"
    assert permissions["disableAutoMode"] == "disable"
    assert permissions["disableBypassPermissionsMode"] == "disable"


def test_settings_keep_the_maintainer_guide_out_of_the_coach():
    # The repository's CLAUDE.md imports AGENTS.md, the maintainer's instructions, not the
    # participant's; Claude Code also reads AGENTS.md by itself. The coach loads neither.
    excluded = json.loads((COACH / "settings.json").read_text())["claudeMdExcludes"]
    assert {"/workshop/CLAUDE.md", "/workshop/AGENTS.md"} <= set(excluded)
    assert not any("**" in pattern for pattern in excluded), "never the participant's own"
