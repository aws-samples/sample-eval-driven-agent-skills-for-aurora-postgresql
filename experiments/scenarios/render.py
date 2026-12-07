"""Render canonical intros, notebook headers and the spec from one JSON source."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELDS = (
    ("chapter_intro", "Where this chapter begins"),
    ("chapter_handoff", "Carry the story forward"),
    ("customer_symptom", "Customer symptom"),
    ("incident_trigger", "Incident trigger"),
    ("customer_impact", "Customer impact"),
    ("lab_question", "This lab asks"),
    ("cause_summary", "What is actually wrong"),
    ("tempting_response", "Tempting generic answer"),
    ("why_that_fails", "Why that answer fails"),
    ("recovery_summary", "Correct recovery"),
    ("in_plain_words", "In plain words"),
    ("who_is_hurt", "Who is hurt"),
    ("the_moment", "The moment"),
    ("what_is_actually_happening", "What is actually happening"),
    ("what_sousql_sees_first", "What the agent sees first"),
    ("decision_that_needs_context", "The decision that needs context"),
    ("correct_outcome_and_proof", "Correct outcome and proof"),
    ("participant_contribution", "Participant contribution"),
    ("participant_task", "Your participant exercise"),
    ("participant_steps", "Exercise steps"),
    ("participant_deliverables", "What you hand back"),
    ("participant_done", "Done when"),
    ("primary_injector", "Primary injector"),
    ("contrast_or_held_out_cases", "Contrast or held-out cases"),
    ("required_observations", "Required observations"),
    ("executable_recovery", "Executable recovery"),
    ("business_assertions", "Business assertions"),
    ("spike_dependencies", "Spike dependencies"),
)


#: The participant's six tasks, in the order a card's path lists them.
CARD_TASKS = (
    "Customer impact",
    "Write skill",
    "Evaluate",
    "Prove recovery",
    "Operate",
    "Return to customer",
)


def card_block(card: dict) -> list[str]:
    """Render a scenario card: the participant's one-glance summary of the lab.

    Args:
        card: A scenario's ``scenario_card``.

    Returns:
        Markdown lines: a heading, then each field in the order every surface shows them.
    """
    lines = [
        "### Scenario card",
        "",
        f"- **Customer:** {card['customer']}",
        f"- **Symptom:** {card['symptom']}",
        "- **What's going on:**",
        *[f"  - {sentence}" for sentence in card["whats_going_on"]],
        f"- **The tempting fix:** {card['tempting_fix']}",
        "- **Your path:**",
        *[
            f"  {number}. **{step['task']}:** {step['action']}"
            for number, step in enumerate(card["path"], start=1)
        ],
        "- **Done when:**",
        *[f"  - {condition}" for condition in card["done_when"]],
        f"- **Time box:** {card['time_box_minutes']} minutes",
        f"- **Blast radius:** {card['blast_radius']} {card['blast_radius_detail']}",
        f"- **Carries over:** {card['carries_over']}",
        "",
    ]
    return lines


def block(scenario: dict) -> str:
    lines = [
        f"## {scenario['number']} {scenario['title']}",
        "",
        f"**{scenario['tagline']}**",
        "",
        *card_block(scenario["scenario_card"]),
    ]
    for key, label in FIELDS:
        value = scenario[key]
        if isinstance(value, list):
            lines.extend([f"**{label}.**", "", *[f"- {item}" for item in value], ""])
        else:
            lines.extend([f"**{label}.** {value}", ""])
    scene = scenario["map_scene"]
    lines.extend(
        [
            "### Authored customer map",
            "",
            f"**Lead customer:** `{scene['lead_person_id']}`.",
            "",
            scene["summary"],
            "",
        ]
    )
    for customer in scene["customers"]:
        lines.append(f"- `{customer['person_id']}`: **{customer['status']}.** {customer['story']}")
    lines.extend(["", scene["takeaway"], ""])
    lines.extend(phases_block(scene))
    lines.extend([f"**Place in the AgentEats story.** {scenario['story_connection']}", ""])
    return "\n".join(lines)


def phases_block(scene: dict) -> list[str]:
    """Render the customer map's before, during and after phases as one table.

    Args:
        scene: A scenario's ``map_scene`` with ``customers`` and ``phases``.

    Returns:
        Markdown lines: a heading, the evidence rule for the after phase, and a table
        with one row per customer.
    """

    def cell(row: dict) -> str:
        flags = [flag for flag in ("affected", "resolved") if row[flag]]
        return "; ".join([row["status"], *flags])

    lines = [
        "#### Customer map phases",
        "",
        "The app shows the after phase only from the participant's imported live receipt with "
        "`recovered: true`, and names its run; without one the map keeps the during statuses.",
        "",
        "| Customer | Before | During | After |",
        "| --- | --- | --- | --- |",
    ]
    for index, customer in enumerate(scene["customers"]):
        cells = [cell(scene["phases"][phase][index]) for phase in ("before", "during", "after")]
        lines.append(f"| `{customer['person_id']}` | {' | '.join(cells)} |")
    return [*lines, ""]


def journey_block(journey: dict) -> str:
    lines = [
        f"## {journey['title']}",
        "",
        journey["premise"],
        "",
        journey["customer_arc"],
        "",
        journey["scenario_note"],
        "",
        journey["opening"],
        "",
        "```mermaid",
        "flowchart LR",
    ]
    for node in journey["service_map"]["nodes"]:
        lines.append(f"    {node['id']}[{json.dumps(node['label'])}]")
    for edge in journey["service_map"]["edges"]:
        label = f"|{edge['label']}|" if edge.get("label") else ""
        lines.append(f"    {edge['from']} -->{label} {edge['to']}")
    lines.extend(
        [
            "```",
            "",
            "| Lab | The service promise | What the participant adds | What carries forward |",
            "| --- | --- | --- | --- |",
        ]
    )
    for stage in journey["progression"]:
        lines.append(
            f"| {stage['day']} | {stage['question']} | {stage['new_layer']} | {stage['carry_forward']} |"
        )
    lines.extend(["", journey["continuity"], "", "### One lab loop", ""])
    lines.extend(f"{i}. {step}" for i, step in enumerate(journey["shared_lab_loop"], 1))
    lines.extend(["", "### Storefront, Incident Lab and Code Editor", ""])
    lines.extend(f"- {item}" for item in journey["experience_contract"])
    lines.extend(
        [
            "",
            "### Target agent workflow",
            "",
            journey["agent_workflow"],
            "",
            "### Optional extensions",
            "",
            journey["optional_extensions"],
            "",
        ]
    )
    return "\n".join(lines)


def document(data: bytes) -> str:
    """Render the shared scenario reference from the raw bytes of scenarios.json.

    Args:
        data: The exact bytes of ``scenarios.json``; the header records their SHA-256.

    Returns:
        The full Markdown document written to ``docs/scenarios.md``.
    """
    contract = json.loads(data)
    return (
        header(data, contract)
        + journey_block(contract["journey"])
        + "\n"
        + "\n".join(block(scenario) for scenario in contract["scenarios"])
    )


def header(data: bytes, contract: dict) -> str:
    """Return the generated-file banner, title and validation note."""
    return (
        "<!-- Generated from experiments/scenarios/scenarios.json; "
        f"sha256={hashlib.sha256(data).hexdigest()} -->\n\n"
        "# Workshop scenarios\n\n"
        f"> {contract['validation_note']}\n\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--docs-out", type=Path, help="Also write the shared scenario reference.")
    args = parser.parse_args()
    data = (ROOT / "scenarios.json").read_bytes()
    contract = json.loads(data)
    scenarios = contract["scenarios"]
    args.out.mkdir(parents=True, exist_ok=True)
    rendered = document(data)
    # All three deliverables use the exact same block, including field order.
    for name in ("intro-source.md", "notebook-headers.md", "scenario-spec.md"):
        (args.out / name).write_text(rendered)
    if args.docs_out:
        args.docs_out.parent.mkdir(parents=True, exist_ok=True)
        args.docs_out.write_text(rendered)
    for scenario in scenarios:
        (args.out / f"{scenario['id']}.md").write_text(header(data, contract) + block(scenario))
    print(f"Rendered {len(scenarios)} canonical blocks to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
