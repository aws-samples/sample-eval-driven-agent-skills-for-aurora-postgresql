"""The workshop host turns the customer chat on; a local checkout leaves it off."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEMPLATE = ROOT / "deploy/templates/eval-skills-code-editor.yml"
SWITCH = "WORKSHOP_CUSTOMER_CHAT"


def test_the_host_env_file_sets_the_switch_once():
    lines = [
        line.strip()
        for line in TEMPLATE.read_text().splitlines()
        if line.strip().startswith(f"{SWITCH}=")
    ]
    assert lines == [f"{SWITCH}=1"]


def test_the_example_env_leaves_it_off():
    active = [
        line
        for line in (ROOT / ".env.example").read_text().splitlines()
        if line.startswith(f"{SWITCH}=")
    ]
    assert active == []
