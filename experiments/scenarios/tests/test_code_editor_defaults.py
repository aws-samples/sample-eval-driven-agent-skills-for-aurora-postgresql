"""Keep editor bootstrap repeatable and avoid changing terminal shortcut handling."""

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "editor_defaults", ROOT / "scripts/configure-code-editor.py"
)
assert SPEC and SPEC.loader
editor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(editor)

BUNDLE = (
    'const k="terminal.integrated.showTerminalConfigPrompt";'
    "s.getBoolean(k,-1,!0)&&input();s.getBoolean(k,-1,!0)&&tip();"
    "this.config.allowMnemonics;dispatchOriginalKeybinding();"
)


def test_tip_patch_is_repeatable_and_preserves_shortcuts():
    patched = editor.quiet_terminal_prompt(BUNDLE)
    assert patched == BUNDLE.replace("getBoolean(k,-1,!0)", "getBoolean(k,-1,!1)")
    assert editor.quiet_terminal_prompt(patched) == patched


def test_a_fresh_editor_does_not_ask_whether_to_trust_the_workshop_folder(tmp_path):
    bundle = tmp_path / "editor/dist/out/vs/code/browser/workbench/workbench.js"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(BUNDLE)
    editor.configure(tmp_path / "editor", tmp_path / "home", tmp_path / "workspace")
    settings = tmp_path / "home/.code-editor-server/data/User/settings.json"
    assert json.loads(settings.read_text())["security.workspace.trust.enabled"] is False


def test_unknown_vendor_shape_is_refused_before_preferences_are_written(tmp_path):
    bundle = tmp_path / "editor/dist/out/vs/code/browser/workbench/workbench.js"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(BUNDLE.replace("s.getBoolean(k,-1,!0)&&tip();", "tip();"))
    with pytest.raises(ValueError, match="contract changed"):
        editor.configure(tmp_path / "editor", tmp_path / "home", tmp_path / "workspace")
    assert not (tmp_path / "home").exists()
    assert not (tmp_path / "workspace").exists()


def test_rerun_preserves_participant_preferences_and_tasks(tmp_path):
    bundle = tmp_path / "editor/dist/out/vs/code/browser/workbench/workbench.js"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(BUNDLE)
    settings = tmp_path / "home/.code-editor-server/data/User/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        json.dumps({"editor.fontSize": 20, "security.workspace.trust.enabled": True})
    )
    tasks = tmp_path / "workspace/.vscode/tasks.json"
    tasks.parent.mkdir(parents=True)
    tasks.write_text(json.dumps({"version": "2.0.0", "tasks": [{"label": "My task"}]}))
    editor.configure(tmp_path / "editor", tmp_path / "home", tmp_path / "workspace")
    assert json.loads(settings.read_text())["editor.fontSize"] == 20
    assert json.loads(settings.read_text())["security.workspace.trust.enabled"] is True
    assert json.loads(tasks.read_text())["tasks"] == [{"label": "My task"}]


def test_existing_json_with_comments_is_kept_verbatim(tmp_path):
    settings = tmp_path / "settings.json"
    original = '{\n // My accessible size\n "editor.fontSize": 24,\n}\n'
    settings.write_text(original)
    editor.write_defaults(settings, {"editor.fontSize": 16})
    assert settings.read_text() == original


#: What a participant opens during the labs; no hidden pattern may cover any of them.
PARTICIPANT_PATHS = (
    "START_HERE.md",
    "README.md",
    "labs/01-midweek-munch/runbook.md",
    "labs/02-friday-frenzy/live-operations.md",
    "my-work/03-super-bowl-sunday/SKILL.md",
    "scripts/workshop.py",
    "workshop/exercises/gate.py",
    "agents/agenteats-dba-agent",
    "agenteats-app/src",
    "backend/workshop_backend",
    "skills",
    "docs/evaluation-metrics.md",
    "docs/behind-every-button.md",
    "experiments/upstream/friday-settlement-study",
)


def _hides(pattern: str, path: str) -> bool:
    """Whether a ``files.exclude`` glob hides ``path`` or one of its folders."""
    parts = Path(path).parts
    ancestors = ["/".join(parts[: index + 1]) for index in range(len(parts))]
    regex = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*", "[^/]*")
    return any(re.fullmatch(regex, candidate) for candidate in ancestors)


def configured(tmp_path):
    bundle = tmp_path / "editor/dist/out/vs/code/browser/workbench/workbench.js"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(BUNDLE)
    editor.configure(tmp_path / "editor", tmp_path / "home", tmp_path / "workspace")
    return json.loads((tmp_path / "workspace/.vscode/settings.json").read_text())


def test_the_workspace_opens_start_here_as_a_preview_and_hides_maintainer_folders(tmp_path):
    settings = configured(tmp_path)
    assert settings["workbench.editorAssociations"] == {
        "**/START_HERE.md": "vscode.markdown.preview.editor"
    }
    hidden = [pattern for pattern, on in settings["files.exclude"].items() if on]
    assert hidden == list(editor.HIDDEN)
    for pattern in (".env", ".venv", ".local", "**/__pycache__", "labs/*/reference", "research"):
        assert pattern in hidden
    assert _hides("labs/*/reference", "labs/01-midweek-munch/reference/evaluator.py")
    assert _hides("labs/*/actions.json", "labs/01-midweek-munch/actions.json")
    for path in PARTICIPANT_PATHS:
        assert not any(_hides(pattern, path) for pattern in hidden), path


def test_every_hidden_repository_path_exists():
    tracked = {
        pattern
        for pattern in editor.HIDDEN
        if "*" not in pattern and not pattern.startswith(".") and "/." not in pattern
    }
    assert tracked, "HIDDEN names the maintainers' folders and root files"
    for pattern in tracked:
        assert (ROOT / pattern).exists(), f"{pattern} is hidden but no longer exists"


def test_rerun_keeps_the_participants_workspace_settings(tmp_path):
    settings = tmp_path / "workspace/.vscode/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{\n // mine\n "files.exclude": {}\n}\n')
    configured_before = settings.read_text()
    bundle = tmp_path / "editor/dist/out/vs/code/browser/workbench/workbench.js"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(BUNDLE)
    editor.configure(tmp_path / "editor", tmp_path / "home", tmp_path / "workspace")
    assert settings.read_text() == configured_before


def _launch(checkout: Path, fake_bin: Path) -> subprocess.CompletedProcess:
    return subprocess.run(  # noqa: S603 - the test's own copy of the launcher
        ["/bin/bash", str(checkout / "scripts/open-workshop-terminal.sh")],
        env={"PATH": f"{fake_bin}:/usr/bin:/bin", "CODE_LOG": str(fake_bin / "code.log")},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_the_first_terminal_opens_start_here_once(tmp_path):
    checkout = tmp_path / "workshop"
    (checkout / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/open-workshop-terminal.sh", checkout / "scripts")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    for name, body in {"code": 'echo "$PWD $*" >> "$CODE_LOG"', "bash": "exit 0"}.items():
        (fake_bin / name).write_text(f"#!/bin/sh\n{body}\n")
        (fake_bin / name).chmod(0o755)
    first = _launch(checkout, fake_bin)
    assert first.returncode == 0, first.stderr
    assert "START_HERE.md" in first.stdout and "my-work/" in first.stdout
    assert (checkout / "my-work").is_dir()
    assert (checkout / ".local/code-editor-started").is_file()
    assert _launch(checkout, fake_bin).returncode == 0
    assert (fake_bin / "code.log").read_text() == f"{checkout} --reuse-window START_HERE.md\n"


def test_the_terminal_opens_without_the_code_command(tmp_path):
    checkout = tmp_path / "workshop"
    (checkout / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts/open-workshop-terminal.sh", checkout / "scripts")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "bash").write_text("#!/bin/sh\nexit 0\n")
    (fake_bin / "bash").chmod(0o755)
    assert _launch(checkout, fake_bin).returncode == 0
    assert not (checkout / ".local/code-editor-started").exists()
