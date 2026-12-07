"""Every copy of the lab-to-folder map names each lab's folder under ``labs/``.

A lab's participant folder in ``my-work/`` has the name of its folder under ``labs/``. The
lanes (``lane.LAB_FOLDER``) and the backend (``live_comparison.LANE_LAB_FOLDER``) each keep a
copy, because neither can import the other; the manifests are the source.
"""

import json
import re
import sys
from pathlib import Path

from workshop_backend import live_comparison
from workshop_backend.lab_names import shown_lab

ROOT = Path(__file__).resolve().parents[3]
for folder in ("workshop/live", "workshop/labs"):
    sys.path.insert(0, str(ROOT / folder))
import lab_manifest  # noqa: E402
import lane  # noqa: E402


def _manifest_folders() -> dict[str, str]:
    return {
        json.loads(path.read_text(encoding="utf-8"))["lab"]: path.parent.name
        for path in (ROOT / "labs").glob("*/lab.json")
    }


def test_the_lanes_and_the_backend_name_each_labs_folder():
    folders = _manifest_folders()
    assert set(folders) == set(lane.LAB_ENVIRONMENT)
    assert lane.LAB_FOLDER == live_comparison.LANE_LAB_FOLDER == folders
    for lab, name in folders.items():
        assert lab_manifest.lab_folder(ROOT, lab) == ROOT / "labs" / name


def test_the_lab_folder_sits_in_the_workspace(tmp_path):
    assert lane.lab_dir(tmp_path, "friday") == tmp_path / "02-friday-frenzy"


GUIDES = (
    "START_HERE.md",
    "docs/README.md",
    "labs/README.md",
    *(f"labs/{name}/README.md" for name in lane.LAB_FOLDER.values()),
    *(f"labs/{name}/live-operations.md" for name in lane.LAB_FOLDER.values()),
)


def test_every_participant_guide_link_resolves():
    for guide in GUIDES:
        path = ROOT / guide
        for target in re.findall(r"\]\(([^)#\s]+)", path.read_text(encoding="utf-8")):
            if not target.startswith(("http://", "https://")):
                assert (path.parent / target).exists(), f"{guide} links {target}"


def test_each_lab_readme_lists_its_folder_and_names_your_work():
    start_here = (ROOT / "START_HERE.md").read_text(encoding="utf-8")
    for lab, name in lane.LAB_FOLDER.items():
        folder = ROOT / "labs" / name
        readme = (folder / "README.md").read_text(encoding="utf-8")
        manifest = lab_manifest.load_manifest(ROOT, lab)
        for entry in folder.iterdir():
            if entry.name != "README.md":
                label = f"`{entry.name}/`" if entry.is_dir() else f"[{entry.name}]"
                assert label in readme, (name, entry.name)
        assert f"`my-work/{name}/`" in readme
        for section in manifest["authored_sections"]:
            assert f"**{section}**" in readme, (name, section)
        assert f"`{shown_lab(lab)}`" in readme, (name, "the name participants type")
        assert f"(labs/{name}/README.md)" in start_here


def test_each_lab_readme_carries_its_scenario_card_verbatim():
    scenarios = json.loads((ROOT / "experiments/scenarios/scenarios.json").read_text())
    for scenario in scenarios["scenarios"]:
        card = scenario["scenario_card"]
        readme = (ROOT / "labs" / lane.LAB_FOLDER[scenario["id"]] / "README.md").read_text()
        block = readme[readme.index("## Scenario card") : readme.index("## In this folder")]
        flat = " ".join(block.split())
        for key, label in (
            ("customer", "Customer"),
            ("symptom", "Symptom"),
            ("tempting_fix", "The tempting fix"),
            ("carries_over", "Carries over"),
        ):
            assert f"**{label}:** {card[key]}" in flat, (scenario["id"], label)
        for sentence in (*card["whats_going_on"], *card["done_when"]):
            assert f"- {sentence}" in flat, (scenario["id"], sentence)
        for number, step in enumerate(card["path"], start=1):
            assert f"{number}. **{step['task']}:** {step['action']}" in flat, scenario["id"]
        assert f"**Time box:** {card['time_box_minutes']} minutes" in flat, scenario["id"]
        blast = f"**Blast radius:** {card['blast_radius']} {card['blast_radius_detail']}"
        assert blast in flat, scenario["id"]
