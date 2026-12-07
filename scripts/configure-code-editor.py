#!/usr/bin/env python3
"""Install the workshop's first-visit editor defaults before the editor starts."""

import argparse
import json
import re
from pathlib import Path

#: Explorer entries no participant task opens: caches, build output, secrets, reference
#: answers, the maintainers' folders and root configuration files. README.md names every
#: folder; the terminal reaches all.
#: ``experiments/upstream`` stays visible: the evaluation-metrics appendix cites its study.
HIDDEN = (
    "**/__pycache__",
    "**/*.egg-info",
    "**/.pytest_cache",
    "**/.ruff_cache",
    "**/.mypy_cache",
    "**/node_modules",
    "**/.tanstack",
    "**/.DS_Store",
    ".git",
    ".github",
    ".vscode",
    ".venv",
    ".env",
    ".local",
    ".impeccable",
    ".dockerignore",
    ".env.example",
    ".gitignore",
    ".pre-commit-config.yaml",
    ".source-revision",
    "AGENTS.md",
    "CLAUDE.md",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "DESIGN.md",
    "PRODUCT.md",
    "constraints-reinvent-2026.txt",
    "contentspec.yaml",
    "mypy.ini",
    "pytest-publication.ini",
    "requirements-workshop.txt",
    "ruff.toml",
    "workshop.md",
    "my-work/.lab-actions",
    "agenteats-app/.output",
    "labs/*/reference",
    "labs/*/actions.json",
    "agenteats",
    "checkpoints",
    "deploy",
    "docs/design",
    "docs/evidence",
    "docs/superpowers",
    "evals",
    "experiments/hosted-dba-agent",
    "experiments/managed-evaluation",
    "experiments/scenarios",
    "mcp-server",
    "research",
    "scenarios",
    "static",
    "templates",
    "tests_live",
)


def quiet_terminal_prompt(script: str) -> str:
    """Suppress the pinned editor's one-time keybinding tip, without changing bindings.

    VS Code 1.101 stores this preference in browser application storage, not settings.json:
    https://github.com/microsoft/vscode/blob/1.101.2/src/vs/workbench/contrib/terminal/browser/terminalInstance.ts
    Change only its two default reads. Existing browser preferences still take precedence.
    """
    start = script.index('"terminal.integrated.showTerminalConfigPrompt"')
    end = script.index("config.allowMnemonics", start)
    section = script[start:end]
    reads = re.compile(r"(getBoolean\([A-Za-z_$][\w$]*,-1,)!([01])(\))")
    if len(reads.findall(section)) != 2:
        raise ValueError("The pinned Code Editor terminal tip contract changed")
    return script[:start] + reads.sub(r"\g<1>!1\3", section) + script[end:]


def write_defaults(path: Path, defaults: dict) -> None:
    # VS Code accepts JSON with comments. Preserve existing participant files verbatim,
    # including their formatting, instead of treating them as bootstrap-owned JSON.
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(defaults, indent=2) + "\n")


def configure(editor_root: Path, participant_home: Path, workspace: Path) -> None:
    bundle = editor_root / "dist/out/vs/code/browser/workbench/workbench.js"
    # Check the pinned vendor shape before writing any preferences.
    quiet_bundle = quiet_terminal_prompt(bundle.read_text())
    write_defaults(
        participant_home / ".code-editor-server/data/User/settings.json",
        {
            "editor.fontSize": 16,
            "terminal.integrated.fontSize": 18,
            "window.zoomLevel": 1,
            "terminal.integrated.defaultProfile.linux": "bash",
            "workbench.colorTheme": "Default Dark Modern",
            "workbench.colorCustomizations": {"terminal.foreground": "#FFFFFF"},
            "workbench.startupEditor": "none",
            "workbench.welcomePage.walkthroughs.openOnInstall": False,
            "workbench.tips.enabled": False,
            "update.showReleaseNotes": False,
            "extensions.ignoreRecommendations": True,
            "task.allowAutomaticTasks": "on",
            "security.workspace.trust.enabled": False,
        },
    )
    write_defaults(
        workspace / ".vscode/settings.json",
        {
            "workbench.editorAssociations": {"**/START_HERE.md": "vscode.markdown.preview.editor"},
            "markdown.preview.fontSize": 16,
            "files.exclude": dict.fromkeys(HIDDEN, True),
        },
    )
    write_defaults(
        workspace / ".vscode/tasks.json",
        {
            "version": "2.0.0",
            "tasks": [
                {
                    "label": "AgentEats terminal",
                    "type": "shell",
                    "command": "bash",
                    "args": ["-l", "scripts/open-workshop-terminal.sh"],
                    "presentation": {
                        "echo": False,
                        "reveal": "always",
                        "focus": True,
                        "panel": "dedicated",
                        "showReuseMessage": False,
                        "clear": True,
                        "close": False,
                    },
                    "runOptions": {"runOn": "folderOpen"},
                    "isBackground": True,
                    "problemMatcher": [],
                }
            ],
        },
    )
    bundle.write_text(quiet_bundle)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor-root", type=Path, required=True)
    parser.add_argument("--participant-home", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    options = parser.parse_args()
    configure(options.editor_root, options.participant_home, options.workspace)
