"""Offline checks for matched conditions and accountable rubric reviews."""

import hashlib
import json
import random

from checks import require

BASELINE_ARM = "baseline"
DEFAULT_ARMS = (BASELINE_ARM, "correct_skill")
ARMS = frozenset(DEFAULT_ARMS)
MATCHED_FIELDS = (
    "source_commit",
    "source_sha256",
    "model_id",
    "model_config",
    "max_seconds",
    "max_tool_calls",
    "max_model_turns",
    "max_output_tokens_per_turn",
    "adapter_source_sha256",
    "runner_sha256",
    "sql_guard",
    "contract_sha256",
    "base_system_prompt_sha256",
)
ADDITIONAL_MATCHED_FIELDS = (
    "tool_profile",
    "tool_profile_source_sha256",
    "disclosed_rubric_sha256",
    # The shared prompt prefix, before any arm's guidance is appended. An inline
    # arm's prompt.txt necessarily differs from the others, so this is what makes
    # "the arms saw the same task" checkable.
    "base_prompt_sha256",
)


def schedule(seed=432903, arms=DEFAULT_ARMS, pairs=3):
    """Assign every arm once per matched group, in a seeded random order within each group.

    The default arguments reproduce the version 1 schedule exactly, so receipts
    from the September 16 batches remain replayable.
    """
    require(
        BASELINE_ARM in arms and len(set(arms)) == len(arms) >= 2,
        "Arms need the baseline and at least one distinct skill arm.",
    )
    rng = random.Random(seed)  # noqa: S311 - reproducible experimental assignment
    result = []
    for pair in range(1, pairs + 1):
        order = sorted(arms)
        rng.shuffle(order)
        for arm in order:
            result.append({"number": len(result) + 1, "pair": pair, "arm": arm})
    return result


def parity(*directories, expected=None, arms=DEFAULT_ARMS, guidance="distinct"):
    """Only the selected guidance may differ in effective agent configuration.

    Args:
        directories: One trial directory per arm in the matched group.
        expected: Protocol conditions every arm must report.
        arms: The arm labels this group must contain exactly once each.
        guidance: ``"distinct"`` when each non-baseline arm carries different
            guidance (comparing two skills), or ``"identical"`` when they carry
            the same guidance by different delivery (comparing inline against a
            skill). Declaring it wrong is how a batch silently compares an
            artifact against itself, so it is required rather than inferred.
    """
    require(guidance in ("distinct", "identical"), "guidance is 'distinct' or 'identical'.")
    reports = [json.loads((p / "report.json").read_text()) for p in directories]
    require(
        len(reports) == len(arms) and {r["arm"] for r in reports} == set(arms),
        "A matched group needs exactly one invocation of each arm.",
    )
    for field, value in (expected or {}).items():
        require(
            all(field in report and report[field] == value for report in reports),
            f"Invocation differs from the declared protocol: {field}",
        )
    fields = list(MATCHED_FIELDS)
    # Historical receipts predate explicit tool profiles and rubric disclosure.
    # New receipts may not silently omit a condition present in another arm.
    fields.extend(field for field in ADDITIONAL_MATCHED_FIELDS if any(field in r for r in reports))
    first = directories[0]
    for field in fields:
        require(all(field in r for r in reports), f"Missing matched field: {field}")
        require(
            all(r[field] == reports[0][field] for r in reports), f"Unmatched condition: {field}"
        )
    shared_files = ["tool-manifest.json", "common-contract.json"]
    # An inline arm appends its guidance to the prompt, so prompt.txt can only be
    # required identical when no arm delivers guidance that way; base_prompt_sha256
    # covers the shared prefix in every case.
    deliveries = {r["arm"]: r.get("guidance_delivery", "legacy") for r in reports}
    if "inline" not in deliveries.values():
        shared_files.append("prompt.txt")
    for name in shared_files:
        require(
            all((p / name).read_bytes() == (first / name).read_bytes() for p in directories),
            f"Unmatched {name}",
        )
    if any((p / "review-contract.json").exists() for p in directories):
        require(
            all((p / "review-contract.json").exists() for p in directories),
            "Rubric disclosure is missing from one arm.",
        )
        require(
            all(
                (p / "review-contract.json").read_bytes()
                == (first / "review-contract.json").read_bytes()
                for p in directories
            ),
            "Unmatched review-contract.json",
        )
    # Two arms carrying the same artifact under different names would compare it
    # against itself and report a tie as evidence; two arms meant to isolate the
    # delivery mechanism must instead carry byte-identical guidance. Either way
    # the batch declares which it intends and the group is checked against it.
    carrying = [r for r in reports if r["arm"] != BASELINE_ARM]
    if any("guidance_body_sha256" in r for r in carrying):
        require(
            all("guidance_body_sha256" in r for r in carrying),
            "Every non-baseline arm must record the guidance it carried.",
        )
        bodies = {r["guidance_body_sha256"] for r in carrying}
        if guidance == "identical":
            require(len(bodies) == 1, "These arms must carry byte-identical guidance.")
            require(
                len({r["guidance_delivery"] for r in carrying}) == len(carrying),
                "Arms carrying identical guidance must differ in delivery.",
            )
        else:
            require(len(bodies) == len(carrying), "These arms must carry distinct guidance.")
    else:
        skill_hashes = {r["arm"]: r["effective_skill_sha256"] for r in carrying}
        require(
            len(set(skill_hashes.values())) == len(skill_hashes),
            "Skill arms must carry distinct effective skills.",
        )
    for path, report in zip(directories, reports, strict=True):
        if "tool_profile" in report:
            require(
                all(field in report for field in ADDITIONAL_MATCHED_FIELDS),
                "An explicit tool profile requires complete configuration evidence.",
            )
            disclosure = path / "review-contract.json"
            rubric_hash = report["disclosed_rubric_sha256"]
            require(
                bool(rubric_hash) == disclosure.exists(), "Rubric disclosure evidence is missing."
            )
            if rubric_hash:
                require(
                    hashlib.sha256(disclosure.read_bytes()).hexdigest() == rubric_hash,
                    "Disclosed rubric evidence changed.",
                )
        loaded = (path / "effective-skill.txt").read_bytes()
        # An inline arm carries guidance without loading a skill, so the expected
        # state is keyed on declared delivery. Inferring delivery from the loaded
        # file instead would make this check vacuous: it would compare a value to
        # itself and accept a baseline that carried a skill.
        delivery = report.get("guidance_delivery")
        if delivery is None:
            require(bool(loaded) == (report["arm"] != BASELINE_ARM), "Wrong effective skill arm.")
        else:
            require(
                bool(loaded) == (delivery == "skill"),
                f"Arm {report['arm']} reports {delivery} delivery but its loaded skill disagrees.",
            )
        require(
            hashlib.sha256(loaded).hexdigest() == report["effective_skill_sha256"],
            "Effective skill evidence changed.",
        )
    return {"status": "PASS", "matched_fields": fields}


def review_result(review, rubric, answer, completed):
    """Require complete criteria, rationale and genuine quotations; never auto-grade prose."""
    expected = {c["id"] for c in rubric["criteria"]}
    actual = [c["id"] for c in review["criteria"]]
    require(
        len(actual) == len(expected) and set(actual) == expected, "Missing or duplicate criteria."
    )
    for criterion in review["criteria"]:
        require(criterion["grade"] in rubric["grades"], "Unknown rubric grade.")
        require(bool(criterion["reason"].strip()), "A grade needs a rationale.")
        require(bool(criterion["trace_references"]), "A grade needs supporting trace references.")
        for quote in criterion["answer_quotes"]:
            require(
                bool(quote) and quote in answer, "Review quotation is not in the retained answer."
            )
        if criterion["grade"] == "PASS":
            require(
                bool(criterion["answer_quotes"]), "A passing judgment needs an answer quotation."
            )
    return {
        "full_pass": completed and all(c["grade"] == "PASS" for c in review["criteria"]),
        "passed_criteria": sum(c["grade"] == "PASS" for c in review["criteria"]),
        "review_method": rubric["method"],
    }
