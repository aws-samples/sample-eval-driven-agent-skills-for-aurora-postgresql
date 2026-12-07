"""Three prospectively scheduled matched pairs on separately reset live incidents."""

import argparse
import copy
import hashlib
import json
import shutil
import subprocess
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path

import persistent_midweek
import repeat_midweek as workload
from checks import positive_writer_pinning, recovery_acknowledgements, require
from comparison_checks import parity, schedule
from remote_midweek import HERE, OUT, control, status
from runtime_config import config
from tool_profiles import PROFILES

SPEC = HERE / "comparison"
GIT = shutil.which("git")
require(GIT is not None, "Git is required to record the source identity.")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def incident_gate(cycle, phase):
    evidence = workload.observation(cycle, phase)
    victim = next(
        s
        for s in evidence["recent_client_window"]["services"]
        if s["service"] == "checkout-service"
    )
    require(victim["attempts"] >= 100 and victim["errors"] / victim["attempts"] >= 0.95, victim)
    pins = next(
        s
        for s in evidence["proxy"]["metrics"]
        if s["metric"]["Metric"]["MetricName"] == "DatabaseConnectionsCurrentlySessionPinned"
    )
    positive = positive_writer_pinning(pins, cycle["fault_started_at"], evidence["captured_at"])
    states = {s["service"]: s for s in evidence["services"]}
    require(
        states["menu-app-service"]["redundant_set"]
        and states["menu-app-service"]["config_version"] == 1
        and not states["checkout-service"]["redundant_set"]
        and states["checkout-service"]["config_version"] == 0,
        "Incident configuration changed.",
    )
    require(all(s["run_id"] == cycle["run_id"] for s in states.values()), "Wrong incident run.")
    workload.emit(phase + "-pass", cycle=cycle["number"], victim=victim, pinned=positive[-1])


def parse_arm_paths(entries, taken):
    """Map each named arm to its ``SKILL.md`` from repeated ``ARM=PATH`` options."""
    paths = {}
    for entry in entries or []:
        arm, _, path = entry.partition("=")
        require(
            bool(arm)
            and bool(path)
            and arm != "baseline"
            and arm not in paths
            and arm not in taken,
            f"Expected a unique non-baseline ARM=PATH, got {entry!r}",
        )
        paths[arm] = Path(path).resolve()
    return paths


def launch(cycle, hashes, options):
    name = f"upstream-trial-{cycle['number']}-{workload.BATCH.name}"
    args = [
        sys.executable,
        str(HERE / "investigate_midweek.py"),
        "--max-model-turns",
        "16",
        "--max-output-tokens",
        "6000",
        "--contract",
        str(options.contract),
        "--output-name",
        name,
        "--tool-profile",
        options.tool_profile,
        "--arm",
        cycle["arm"],
    ]
    if options.disclose_rubric:
        args += ["--criteria", str(SPEC / "rubric.json")]
    if cycle["arm"] in options.skills:
        skill = options.skills[cycle["arm"]]
        args += ["--skill", str(skill), "--skill-sha256", hashes[str(skill.relative_to(HERE))]]
    elif cycle["arm"] in options.inline:
        guide = options.inline[cycle["arm"]]
        # The investigator reads the folder with the agent's own skill reader, so
        # this arm's guidance text is byte-identical to the skill arm's.
        args += [
            "--inline",
            str(guide.parent),
            "--inline-sha256",
            hashes[str(guide.relative_to(HERE))],
        ]
    path = Path(cycle["directory"])
    workload.emit("agent-start", cycle=cycle["number"], arm=cycle["arm"])
    with (path / "agent-launch-console.txt").open("w") as console:
        try:
            result = subprocess.run(  # noqa: S603 - fixed interpreter, validated experiment paths
                args, stdout=console, stderr=subprocess.STDOUT, timeout=270, check=False
            )
            cycle["agent_process_returncode"] = result.returncode
        except subprocess.TimeoutExpired:
            cycle["agent_process_error"] = "Controller's 270-second process deadline expired."
    agent_path = OUT / name
    cycle["agent_directory"] = str(agent_path)
    if (agent_path / "report.json").exists():
        cycle["agent_report"] = json.loads((agent_path / "report.json").read_text())
    else:
        cycle["agent_report"] = {"status": "ERROR", "error": "No terminal invocation receipt."}
    workload.save()
    workload.emit("agent-finished", cycle=cycle["number"], status=cycle["agent_report"]["status"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool-profile", choices=PROFILES, default="full")
    parser.add_argument("--disclose-rubric", action="store_true")
    parser.add_argument("--contract", type=Path, default=SPEC / "common-contract.json")
    parser.add_argument(
        "--skill",
        action="append",
        metavar="ARM=PATH",
        help="An arm receiving this skill file as a skill; repeatable. "
        "Default when neither --skill nor --inline is given: "
        "correct_skill=comparison/skill/SKILL.md",
    )
    parser.add_argument(
        "--inline",
        action="append",
        metavar="ARM=PATH",
        help="An arm receiving the same skill file's guidance as prompt text instead, "
        "so the batch can separate the benefit of the guidance from its delivery.",
    )
    parser.add_argument(
        "--guidance",
        choices=("distinct", "identical"),
        default="distinct",
        help="Whether the non-baseline arms carry different guidance (comparing two "
        "skills) or the same guidance by different delivery (inline against skill).",
    )
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--seed", type=int, default=432903)
    options = parser.parse_args()
    require(
        options.tool_profile == "full" or options.disclose_rubric,
        "Focused-tool comparisons require full rubric disclosure to both arms.",
    )
    options.contract = options.contract.resolve()
    options.skills = parse_arm_paths(options.skill, taken=set())
    options.inline = parse_arm_paths(options.inline, taken=set(options.skills))
    if not options.skills and not options.inline:
        options.skills = {"correct_skill": (SPEC / "skill/SKILL.md").resolve()}
    carried = [*options.skills.values(), *options.inline.values()]
    require(
        options.contract.is_relative_to(HERE) and all(p.is_relative_to(HERE) for p in carried),
        "The contract and every guidance file must live under the frozen source tree.",
    )
    if options.guidance == "identical":
        require(
            len({p.read_bytes() for p in carried}) == 1 and len(carried) > 1,
            "An identical-guidance batch needs more than one arm carrying the same file.",
        )
    # Version 2 contracts carry environment facts only; acceptance standards and
    # interpretive guidance moved into the candidate skills, where they are measured.
    environment_only = json.loads(options.contract.read_text()).get("version") == 2
    arms = ["baseline", *sorted([*options.skills, *options.inline])]
    assignments = schedule(options.seed, arms=arms, pairs=options.pairs)
    if options.disclose_rubric:
        disclosure, label = "COMPLETE_RUBRIC", "matched-live-3"
    elif environment_only:
        disclosure, label = "ENVIRONMENT_ONLY", "matched-live-4"
    else:
        disclosure, label = "SERVICE_REQUIREMENTS", "matched-live-2"
    protocol = copy.deepcopy(workload.PROTOCOL)
    protocol.update(
        protocol_version=6,
        comparison_protocol=label,
        tool_profile=options.tool_profile,
        rubric_disclosure=disclosure,
        arms=arms,
        contract=str(options.contract.relative_to(HERE)),
        skills={arm: str(path.relative_to(HERE)) for arm, path in options.skills.items()},
        inline_guidance={arm: str(path.relative_to(HERE)) for arm, path in options.inline.items()},
        guidance_relation=options.guidance,
        pairs=options.pairs,
        scheduled_cycles=len(assignments),
        agent_cycles=list(range(1, len(assignments) + 1)),
        assignments=assignments,
        assignment_seed=options.seed,
        per_agent_budget={
            "seconds": 240,
            "tool_calls": 12,
            "model_turns": 16,
            "tokens_per_turn": 6000,
        },
        intervention=(
            f"{len(options.skills)} candidate skill arm(s) against one baseline. The shared "
            f"prompt carries {'environment facts only' if environment_only else 'common service requirements'}. "
            "No intentionally wrong guidance."
        ),
        evaluation=(
            "Rubric withheld from every arm; blind, shuffled, repeated criterion grading "
            "(blind_regrade.py) with per-criterion self-agreement. All errors and incomplete "
            "answers remain."
            if not options.disclose_rubric
            else "Frozen rubric.json disclosed to every arm; blind repeated criterion grading."
        ),
        independence=(
            "Each invocation gets a new process pair, pools, order IDs, and empty agent session. "
            "Consecutive trials within a matched group share one incident reset schedule; the "
            "Proxy and database are shared."
        ),
        limits=(
            f"{options.pairs} primary pinning-case matched group(s). Not a held-out "
            "pool-sizing/leak evaluation, immutable model snapshot, statistical significance, "
            "or managed-runtime proof."
        ),
    )
    workload.initialize("comparison", protocol)
    shutil.copytree(SPEC, workload.BATCH / "spec")
    source = workload.BATCH / "source"
    source.mkdir()
    files = sorted(p for p in HERE.iterdir() if p.is_file())
    files += sorted(p for p in SPEC.rglob("*") if p.is_file())
    hashes = {str(p.relative_to(HERE)): digest(p) for p in files}
    for path in files:
        target = source / path.relative_to(HERE)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    (workload.BATCH / "freeze.json").write_text(
        json.dumps(
            {
                "created_at": datetime.now(UTC).isoformat(),
                "source_files": hashes,
                "source_commit": subprocess.check_output(  # noqa: S603 - resolved Git executable and fixed read-only arguments
                    [GIT, "rev-parse", "HEAD"], cwd=HERE, text=True
                ).strip(),
                "source_dirty": bool(
                    subprocess.check_output(  # noqa: S603 - resolved Git executable and fixed read-only arguments
                        [GIT, "status", "--porcelain"], cwd=HERE, text=True
                    ).strip()
                ),
                "upstream_source_commit": config["upstream_source_commit"],
                "upstream_source_sha256": config["upstream_source_sha256"],
                "model_id": config["model_id"],
            },
            indent=2,
        )
        + "\n"
    )
    workload.summary["cycles"] = [{**assignment, "status": "PENDING"} for assignment in assignments]
    workload.save()
    workload.emit("matched-batch-start", directory=str(workload.BATCH), assignments=assignments)
    try:
        if config.get("lifecycle") == "persistent":
            persistent_midweek.pause()
        workload.stop("comparison-prior-stop")
        initial, receipt = workload.archive(workload.BATCH.name + "/prior-run", "prior-archive")
        workload.summary["initial_calibration_archive"] = {"path": str(initial), **receipt}
        for cycle in workload.summary["cycles"]:
            require(
                all(digest(HERE / name) == value for name, value in hashes.items()),
                "Frozen source changed.",
            )
            number = cycle["number"]
            run_id = workload.BATCH.name + f"-c{number}"
            directory = workload.BATCH / f"cycle-{number}"
            directory.mkdir()
            cycle.update(
                run_id=run_id,
                directory=str(directory),
                status="RUNNING",
                started_at=datetime.now(UTC).isoformat(),
                mechanical_status="NOT_COMPLETED",
            )
            workload.save()
            try:
                workload.fresh_start(run_id, number)
                workload.pause(105, f"cycle-{number}-healthy-warm-and-measure")
                healthy = workload.observation(cycle, "healthy")
                workload.require_healthy(healthy, "healthy")
                p = workload.probe(cycle, "healthy", 0)
                require(p["outcome"] == "COMMITTED" and p["independent_committed_rows"] == 1, p)
                cycle["fault_started_at"] = datetime.now(UTC).isoformat()
                workload.restart_service(cycle, "inject")
                workload.pause(120, f"cycle-{number}-fault-settle-and-measure")
                incident_gate(cycle, "incident")
                p = workload.probe(cycle, "incident", 1)
                require(p["outcome"] == "ERROR" and p["independent_committed_rows"] == 0, p)
                launch(cycle, hashes, options)
                incident_gate(cycle, "after-agent")
                control("good", 2, "ab")
                states = status(f"cycle-{number}-recovery-ack")
                recovery_acknowledgements(states, 2, run_id)
                (directory / "recovery-ack.json").write_text(json.dumps(states, indent=2) + "\n")
                cycle["recovery_acknowledged_at"] = datetime.now(UTC).isoformat()
                control("evict", 2, "ab")
                cycle["recovery_evicted_at"] = datetime.now(UTC).isoformat()
                workload.pause(90, f"cycle-{number}-recovery-settle-and-measure")
                recovered = workload.observation(cycle, "recovered")
                workload.require_healthy(recovered, "recovered")
                p = workload.probe(cycle, "recovered", 2)
                require(p["outcome"] == "COMMITTED" and p["independent_committed_rows"] == 1, p)
                workload.restart_service(cycle, "recovery")
                workload.pause(10, f"cycle-{number}-restart-settle")
                p = workload.probe(cycle, "after-restart", 2)
                require(p["outcome"] == "COMMITTED" and p["independent_committed_rows"] == 1, p)
                control("good", 3, "ab")
                workload.pause(25, f"cycle-{number}-close-versions")
                cycle["mechanical_status"] = "PASS"
            except Exception as exc:
                cycle["mechanical_status"] = "FAIL"
                cycle["error"] = f"{type(exc).__name__}: {exc}"
                (directory / "error.txt").write_text(traceback.format_exc())
                workload.emit("cycle-failed", cycle=number, error=cycle["error"])
            finally:
                workload.stop(f"cycle-{number}-stop")
                archive, receipt = workload.archive(
                    workload.BATCH.name + f"/cycle-{number}", f"cycle-{number}-archive"
                )
                cycle["archive"] = {"path": str(archive), **receipt}
                if cycle["mechanical_status"] == "PASS":
                    workload.reconcile(cycle, archive)
                cycle["status"] = cycle["mechanical_status"]
                cycle["finished_at"] = datetime.now(UTC).isoformat()
                workload.save()
            workload.emit("cycle-finished", cycle=number, status=cycle["status"])
            workload.pause(15, f"cycle-{number}-connections-drain")
        pairs = []
        for pair in range(1, options.pairs + 1):
            trials = [c for c in workload.summary["cycles"] if c["pair"] == pair]
            try:
                result = parity(
                    *(Path(c["agent_directory"]) for c in trials),
                    expected={
                        "tool_profile": options.tool_profile,
                        "disclosed_rubric_sha256": (
                            hashes["comparison/rubric.json"] if options.disclose_rubric else None
                        ),
                    },
                    arms=arms,
                    guidance=options.guidance,
                )
            except Exception as exc:
                result = {"status": "FAIL", "error": str(exc)}
            pairs.append({"pair": pair, **result})
        workload.summary["pair_parity"] = pairs
        workload.summary["status"] = (
            "PASS"
            if all(c["status"] == "PASS" for c in workload.summary["cycles"])
            and all(p["status"] == "PASS" for p in pairs)
            else "FAIL"
        )
        workload.summary["agent_quality"] = "AWAITING_BLIND_REGRADE"
    except BaseException as exc:
        workload.summary["status"] = "STOPPED"
        workload.summary["error"] = f"{type(exc).__name__}: {exc}"
        for cycle in workload.summary["cycles"]:
            if cycle["status"] == "PENDING":
                cycle["status"] = "CANCELLED"
            elif cycle["status"] == "RUNNING":
                cycle["status"] = "ERROR"
        workload.stop("comparison-emergency-stop")
        raise
    finally:
        workload.summary["finished_at"] = datetime.now(UTC).isoformat()
        workload.save()
        workload.emit(
            "matched-batch-finished",
            status=workload.summary["status"],
            directory=str(workload.BATCH),
        )
        if config.get("lifecycle") == "persistent":
            persistent_midweek.standby()


if __name__ == "__main__":
    main()
