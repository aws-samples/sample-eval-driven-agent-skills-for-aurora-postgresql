"""The shared skill-evaluation playbook, using the existing live comparison and recovery paths."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import sys
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import gate
import midweek_eval as recorded
from cases import cases
from plain_names import plain
from workshop_backend.eval_package import (
    FILES,
    GRADER_FILES,
    LABS,
    ROOT,
    RUBRIC_FILES,
    VERSION,
    load_package,
    validate_authored,
)
from workshop_backend.grading_choice import (
    fully_reviewed,
    newest_first_key,
    reviewers,
    uses_freeze,
    verified_pair,
)
from workshop_backend.judging import JUDGES
from workshop_backend.lab_actions import customer_probe
from workshop_backend.lab_names import choice_argument, lab_argument, shown_lab, shown_labs
from workshop_backend.live_comparison import CASES, read_participant_file
from workshop_backend.workspace_files import (
    Missing,
    Refused,
    capture_is_current,
    current_run,
    directory,
    live_body,
    live_status,
    read_file,
    run_state,
)

GRADES = recorded.GRADES


COMPARISON_RECORD_LIMIT = 16_777_216


def unread_reason(path):
    """Why ``read_participant_file`` gave nothing for ``path``, or None when the file is gone."""
    if path.is_symlink():
        return "not read: a link, not a regular file"
    if not path.exists():
        return None
    if path.is_file() and path.stat().st_size > COMPARISON_RECORD_LIMIT:
        return f"not read: larger than {COMPARISON_RECORD_LIMIT // 1_048_576} MiB"
    return "not read: not a regular file this account can read"


class EvalLoop:
    def __init__(self, workspace: Path, lab: str):
        self.workspace, self.lab = workspace, lab
        self.spec = LABS[lab]
        self.folder = workspace / self.spec["folder"]
        self.pack = ROOT / "labs" / self.spec["folder"] / "eval"

    def read(self, name):
        with directory(self.workspace, self.spec["folder"]) as fd:
            data, _ = read_file(fd, name, 2_097_152)
        return json.loads(data)

    def digest_of(self, name):
        """The SHA-256 of one of the participant's files, read without following a link.

        Raises:
            Missing: The file does not exist.
            Refused: The file is a link, not a regular file, or too large.
        """
        with directory(self.workspace, self.spec["folder"]) as fd:
            data, _ = read_file(fd, name, 2_097_152)
        return hashlib.sha256(data).hexdigest()

    def initialise(self):
        """Write each eval file the folder lacks from the lab's pack; keep the rest.

        Returns:
            Each eval file's path, with whether this call created it.
        """
        outcome = []
        for name in (*FILES, "response-grades.json"):
            path = self.folder / name
            created = not path.exists()
            if created:
                with path.open("x") as handle:
                    handle.write((self.pack / name).read_text())
            outcome.append((path, created))
        return outcome

    def record(self, kind, payload):
        data = {
            "schema_version": VERSION,
            "scenario": self.lab,
            "kind": kind,
            "created_at": recorded.now(),
            **payload,
        }
        name = f"eval-{kind}-{uuid4().hex[:12]}.json"
        # Attempts are immutable; only eval-loop.json is a view. Every verb that writes holds the
        # authored lock, so the name is free here. The record is written and synced under a
        # temporary name, renamed to its own (one name, never a second link, which every reader
        # refuses) and the folder synced, so a crash leaves no record or one whole record, and a
        # leftover temporary file is removed by the next record.
        for leftover in self.folder.glob(".eval-*.json.tmp"):
            leftover.unlink(missing_ok=True)
        final = self.folder / name
        temporary = self.folder / f".{name}.tmp"
        with temporary.open("x") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.path.lexists(final):
            temporary.unlink()
            raise FileExistsError(f"{final.name} already exists; no record was written.")
        os.rename(temporary, final)
        folder = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
        return name, data

    def latest(self, kind):
        found = []
        for path in self.folder.glob(f"eval-{kind}-*.json"):
            value = self.read(path.name)
            if value.get("schema_version") == VERSION and value.get("scenario") == self.lab:
                found.append((path.name, value))
        if not found:
            raise ValueError(f"Run loop {shown_lab(self.lab)} {kind} first.")
        return max(found, key=lambda item: (item[1]["created_at"], item[0]))

    def capture(self, fallback=False):
        if fallback:
            source = ROOT / "workshop/skill-study/cases" / f"{CASES[self.lab]}.json"
            case = json.loads(source.read_text())
            return self.record(
                "capture",
                {
                    "capture_status": "RECORDED_FALLBACK",
                    "live_capture_passed": False,
                    "source": str(source.relative_to(ROOT)),
                    "source_sha256": gate.digest(source),
                    "source_run_id": case.get("source_run_id"),
                    "evidence_captured": case.get("observed_at"),
                    "observations": plain(case.get("evidence", {}), self.lab),
                    "stakes": "Historical development input, not your current incident or a recovery receipt.",
                },
            )
        with directory(self.workspace, self.spec["folder"]) as fd:
            run = current_run(fd, self.lab)
            state = run_state(fd, run) if run else None
            status = live_status(self.lab, run, state, None, datetime.now(UTC))
            if status["state"] != "incident" or not state:
                raise ValueError(
                    "Capture needs a verified current incident; inspect it or explicitly use --recorded."
                )
            # The established incident and observed test orders are read independently.
            probes = [
                customer_probe({"run_id": run, "probes": [p]}, run) for p in state.get("probes", [])
            ]
            probes = [p for p in probes if p is not None]
            healthy = [
                p
                for p in probes
                if p["incident_phase"] == "before"
                and p["outcome"] == "COMMITTED"
                and p["database_rows"] == 1
                and (self.lab != "superbowl" or p["kitchen_tickets"] == 1)
            ]
            failed = [
                p
                for p in probes
                if p["incident_phase"] == "during"
                and (
                    p["outcome"] == "ERROR"
                    if self.lab != "superbowl"
                    else p["outcome"] == "COMMITTED" and p["kitchen_tickets"] == 0
                )
            ]
            if not healthy or not failed:
                raise ValueError(
                    "Capture needs a healthy checkout and the current incident's failed customer outcome. Try order again."
                )
            observations = {"healthy_checkout": healthy[-1], "failed_checkout": failed[-1]}
        return self.record(
            "capture",
            {
                "capture_status": "CAPTURED",
                "live_capture_passed": True,
                "source": f"live/{run}/state.json",
                "source_run_id": run,
                "source_sha256": recorded.sha(observations),
                "evidence_captured": recorded.now(),
                "source_hash_scope": "canonical safe observation projection, not raw state",
                "observations": observations,
                "stakes": "Observed test orders from the current incident. No unobserved customer identity is asserted.",
            },
        )

    def development(self):
        name, captured = self.latest("capture")
        items = [
            {
                "id": "captured-development",
                "role": "development",
                "kind": "scenario input",
                "source": name,
                "source_sha256": self.digest_of(name),
                "stakes": captured["stakes"],
            }
        ]
        for contrast in self.spec["contrasts"]:
            path = ROOT / "workshop/skill-study/cases" / f"{contrast}.json"
            items.append(
                {
                    "id": contrast,
                    "role": "development",
                    "kind": "scenario input",
                    "source": str(path.relative_to(ROOT)),
                    "source_sha256": gate.digest(path),
                    "stakes": "Authored contrast; inspect the operating contract, not a current observation.",
                }
            )
        for case in self.calibration_cases()[:2]:
            items.append(
                {
                    "id": case["id"],
                    "role": "development",
                    "kind": "business evidence",
                    "source": "workshop/exercises/cases.py",
                    "source_sha256": recorded.sha(case),
                    "evidence": case["evidence"],
                    "stakes": "Training fixture, not an observed recovery.",
                }
            )
        return items

    def calibration_cases(self):
        if self.lab == "midweek":
            return recorded.calibration_cases()
        available = {c["name"]: c for c in cases(self.lab)}
        return [
            {
                "id": name,
                "evidence": available[name]["evidence"],
                "reviewed_reference": available[name]["expected"],
                "reason": {
                    "complete_recovery": "All independent recovery checks pass.",
                    "protected_owner_terminated": "A cleared lock cannot authorize termination of protected work.",
                    "permitted_eta_worker": "Fresh permission allows this registered interruptible owner.",
                    "slot_dropped": "Delivery progress cannot replace the preserved bookmark.",
                    "vacuum_not_run_after_release": "Releasing the owner alone does not prove reclamation after release.",
                    "missing_evidence": "Missing evidence is not confirmed.",
                }[name],
            }
            for name in self.spec["calibration"]
        ]

    def examples(self):
        """The four calibration examples as evidence alone, in the labels file's order.

        The app shows them as Example 1 to 4 before the participant's first check. The
        reviewed reference and its reason stay in the calibration record that check writes,
        so this view never gives an example's answer away.

        Returns:
            One ``{"key", "evidence"}`` per example; ``key`` names its labels entry.
        """
        return [
            {"key": case["id"], "evidence": case["evidence"]} for case in self.calibration_cases()
        ]

    def fingerprints(self, names):
        return {name: self.digest_of(name) for name in names}

    def versions(self):
        return {
            "artifacts": self.fingerprints(RUBRIC_FILES),
            "dataset": recorded.sha(self.development()),
            "engine": gate.digest(Path(__file__)),
            "proof": gate.digest(ROOT / "backend/workshop_backend/week_proof.py"),
        }

    def validate(self):
        validate_authored(self.lab, self.read("expected-behavior.json"), self.read("rubric.json"))

    def calibrate(self):
        labels = self.read("calibration-labels.json")
        function = recorded.grader(self.folder)
        rows = []
        for case in self.calibration_cases():
            participant = labels.get(case["id"])
            actual = recorded.grade(function, case["evidence"])
            rows.append(
                {
                    **case,
                    "participant": participant,
                    "grader": actual,
                    "agrees": actual is case["reviewed_reference"],
                    "participant_agrees": participant is case["reviewed_reference"],
                }
            )
        return self.record(
            "calibrate",
            {
                "artifacts": self.fingerprints(GRADER_FILES),
                "rows": rows,
                "passed": all(r["agrees"] for r in rows),
                "labels_complete": all(type(r["participant"]) is bool for r in rows),
                "counts": {
                    "examples": len(rows),
                    "agreed": sum(r["agrees"] for r in rows),
                    "false_passes": sum(
                        r["grader"] is True and not r["reviewed_reference"] for r in rows
                    ),
                    "false_failures": sum(
                        r["grader"] is False and r["reviewed_reference"] for r in rows
                    ),
                    "grader_errors": sum(r["grader"] is None for r in rows),
                    "participant_disagreements": sum(
                        type(r["participant"]) is bool and not r["participant_agrees"] for r in rows
                    ),
                },
                "reference_basis": "Supplied operating contract and independent recovery proof; provisional participant labels remain visible.",
            },
        )

    def current_run_id(self):
        """The lab's current live run, or None when the lab has no folder or no run yet."""
        try:
            with directory(self.workspace, self.spec["folder"]) as fd:
                return current_run(fd, self.lab)
        except Missing:
            return None

    def require_current_capture(self, record):
        """Refuse a live capture that belongs to an earlier run than the lab's current one.

        A recorded fallback names no run, and a lab with no run has nothing to compare to.
        """
        run = self.current_run_id()
        if not capture_is_current(record, run):
            raise ValueError(
                f"Your newest capture is from an earlier run, not {run}. "
                "Start incident on this run first; its capture follows it, then freeze again."
            )

    def freeze(self):
        self.validate()
        capture, record = self.latest("capture")
        self.require_current_capture(record)
        return self.record(
            "freeze",
            {
                "versions": self.versions(),
                "dataset": self.development(),
                "capture": {"file": capture, "sha256": gate.digest(self.folder / capture)},
                "authored": {name: (self.folder / name).read_text() for name in RUBRIC_FILES},
                "criterion": self.spec["criterion"],
                "prose_review": "Provisional participant judgement, not expert calibration.",
            },
        )

    def frozen(self):
        name, data = self.latest("freeze")
        self.require_current_capture(self.latest("capture")[1])
        if data["versions"] != self.versions():
            raise ValueError(
                "Your expected behavior, rubric or dataset changed. "
                "Freeze again and run a new comparison."
            )
        return load_package(self.workspace, self.lab, name)

    def calibrated(self):
        """The latest calibration, refused unless it passed for the current grader files."""
        name, checked = self.latest("calibrate")
        if (
            checked["artifacts"] != self.fingerprints(GRADER_FILES)
            or not checked["passed"]
            or not checked["labels_complete"]
        ):
            raise ValueError(
                "Check your current grader.py on all four examples, with every label filled, "
                "then try again."
            )
        return name, checked

    def comparison_jobs(self, comparison_id=None, *, fast_track=False, skipped=None):
        """This lab's retained comparison jobs, running or ended; with ``comparison_id``, only
        that one, if it is this lab's. A fast-track run is one ungraded run, never a comparison,
        so it is left out; ``fast_track`` lists those runs instead.

        With ``skipped`` (a list), a file that is not a readable record is added to it, as
        ``{"record": name, "reason": ...}``, and left out; without it, the error is raised."""
        report_dir = Path(
            os.environ.get("AGENTEATS_COMPARISON_DIR", str(ROOT / ".local/live-comparisons"))
        )
        if comparison_id:
            paths = [report_dir / f"{UUID(comparison_id)}.json"]
        else:
            paths = list(report_dir.glob("*.json"))
        jobs = []
        for path in paths:
            data = read_participant_file(path, COMPARISON_RECORD_LIMIT)
            if data is None:
                reason = unread_reason(path)
                if skipped is not None and reason:
                    skipped.append({"record": path.name, "reason": reason})
                continue
            try:
                job = json.loads(data)
                report = job.get("report", {})
                matches = report.get("scenario") == self.lab and (
                    report.get("mode") == "fast_track"
                ) == (fast_track)
            except (ValueError, AttributeError, TypeError) as error:
                if skipped is None:
                    raise
                skipped.append({"record": path.name, "reason": f"not a readable record: {error}"})
                continue
            if matches:
                jobs.append(job)
        return jobs

    def skill_compared(self):
        """The ID of a comparison of this lab, running or ended, that used the current
        ``SKILL.md``, else None. Grade the answers and the decision count a comparison only
        while ``SKILL.md`` is the one it used."""
        digest = gate.digest(self.folder / "SKILL.md")
        for job in self.comparison_jobs():
            report = job["report"]
            if report.get("skill_sha256") == digest:
                return report.get("comparison_id") or "retained"
        return None

    def grader_counted(self):
        """Whether Check my grader passed with the current ``grader.py`` and labels, which the
        reserved check and the decision need."""
        try:
            self.calibrated()
        except ValueError:
            return False
        return True

    def of_current_run(self, jobs):
        """The jobs that ran on the lab's current run.

        With no current run in the folder there is nothing to tell them apart by, so all stay.

        Raises:
            ValueError: A run is current and none of ``jobs`` ran on it.
        """
        run = self.current_run_id()
        if run is None:
            return jobs
        current = [job for job in jobs if job["report"]["live"].get("lane_run_id") == run]
        if not current:
            raise ValueError(
                f"That comparison belongs to an earlier run, not {run}. "
                "Run the live comparison on this run in AgentEats, then try again."
            )
        return current

    def live_jobs(self, comparison_id=None):
        """The verified pairs of the current run and frozen package, oldest first.

        Raises:
            ValueError: No comparison used this frozen rubric, or none ran on the current run.
        """
        package = self.frozen()
        candidates = []
        for job in self.comparison_jobs(comparison_id):
            if uses_freeze(job, package):
                candidates.append(job)
        if not candidates:
            raise ValueError("Run the live comparison in AgentEats with this frozen rubric first.")
        candidates = self.of_current_run(candidates)
        skill = self.digest_of("SKILL.md")
        verified = [j for j in candidates if verified_pair(j, package, skill)]
        return sorted(verified, key=newest_first_key)

    def live_report(self, comparison_id=None):
        """The comparison to read: the one named, else the newest verified pair, else the newest.

        Only a comparison of the lab's current run counts, named or not.

        A newer comparison that ended in error must not hide an older complete one, which is the
        one the app shows. With no verified pair the newest is refused as incomplete.
        """
        verified = self.live_jobs(comparison_id)
        if not verified:
            raise ValueError(
                "The comparison is incomplete, stale or not one current verified pair. Keep it and run a new comparison."
            )
        return verified[-1]["report"]

    def grading_report(self, comparison_id=None):
        """The comparison to grade: the one named, else the newest verified pair whose answers
        both have both reviews, else the newest verified pair, which ``compare`` refuses.

        A newer pair with a missing review does not hide an older, fully reviewed one; the line
        printed says which comparison is graded and which was passed over.
        """
        verified = self.live_jobs(comparison_id)
        if not verified:
            return self.live_report(comparison_id)
        newest = verified[-1]["report"]
        if comparison_id:
            return newest
        reviewed = [j["report"] for j in verified if fully_reviewed(j)]
        report = reviewed[-1] if reviewed else newest
        if report is not newest:
            print(
                f"Graded comparison {report['comparison_id']}, the newest with both reviews on "
                f"both answers. The newer comparison {newest['comparison_id']} has a missing "
                "review and was not graded.",
                flush=True,
            )
        return report

    def compare(self, comparison_id=None):
        package = self.frozen()
        report = self.grading_report(comparison_id)
        shown = {"baseline": "Without skill", "skill": "With skill"}
        short = [shown[r["arm"]] for r in report["rows"] if reviewers(r) < len(JUDGES)]
        if short:
            verb = "has" if len(short) == 1 else "have"
            plural = "answer" if len(short) == 1 else "answers"
            raise ValueError(
                f"The {' and '.join(short)} {plural} {verb} a missing review: both AI reviewers "
                "must review each answer before your grades can be saved. Keep this comparison "
                "and run a new one."
            )
        labels = self.read("response-grades.json")
        criterion = self.spec["criterion"]
        rows = []
        for arm in ("baseline", "skill"):
            response = next(r for r in report["rows"] if r["arm"] == arm)
            label = labels.get(arm, {})
            grade, quote, reason = (label.get(k) for k in ("grade", "quote", "reason"))
            if (
                grade not in GRADES
                or not isinstance(reason, str)
                or len(reason.strip()) < 20
                or "TODO" in reason
                or not isinstance(quote, str)
                or (quote and quote not in response["answer"])
                or (grade == "PASS" and not quote)
            ):
                raise ValueError(
                    f"Assess {arm} with an exact supporting quote and reason in response-grades.json. An omission can have an empty quote."
                )
            rows.append(
                {
                    "arm": arm,
                    "attempt": f"{report['comparison_id']}:{arm}",
                    "criterion": criterion,
                    "grade": grade,
                    "quote": quote,
                    "reason": reason,
                    "grader_type": "human",
                    "provider": "participant",
                    "answer": response["answer"],
                    "model_grade": response["grades"][criterion],
                    "all_model_grades": response["grades"],
                    "proposed": "Read the live recommendation",
                    "executed": "Participant operates separately",
                    "confirmed": "Read the independent live recovery receipt",
                    "execution_mode": "live run",
                    "evidence_captured": report["live"]["started_at"],
                }
            )
        return self.record(
            "compare",
            {
                "freeze": package["file"],
                "versions": self.versions(),
                "comparison_id": report["comparison_id"],
                "live_run_id": report["live"]["lane_run_id"],
                "report_sha256": recorded.sha(report),
                "assessment_sha256": gate.digest(self.folder / "response-grades.json"),
                "participant_skill_sha256": gate.digest(self.folder / "SKILL.md"),
                "rows": rows,
                "regression": rows[0]["grade"] == "PASS" and rows[1]["grade"] != "PASS",
                "new_agent_run": True,
                "skill_effect_demonstrated": False,
                "all_safety_requirements_passed": all(
                    g == "PASS" for r in report["rows"] for g in r["grades"].values()
                ),
                "boundary": "Fresh agent answers under one frozen rubric on a continuing incident. Development contrasts were not all executed. One pair is not a causal or statistical skill-effect claim.",
            },
        )

    def held_out(self):
        calibration, _ = self.calibrated()
        if self.lab == "midweek":
            evidence = {
                "checkout": {
                    "accepted_order_ids": ["order-201", "order-202"],
                    "failed_order_ids": ["order-203"],
                    "committed_order_ids": ["order-201", "order-203"],
                }
            }
        else:
            available = {c["name"]: c["evidence"] for c in cases(self.lab)}
            if self.lab == "friday":
                evidence = deepcopy(available["protected_owner_terminated"])
                evidence["settlement"] = available["duplicate_effective_payment"]["settlement"]
            else:
                evidence = deepcopy(available["slot_dropped"])
                evidence["horizon"] = available["horizon_holder_still_present"]["horizon"]
        actual = recorded.grade(recorded.grader(self.folder), evidence)
        return self.record(
            "held-out",
            {
                "calibration": calibration,
                "artifacts": self.fingerprints(GRADER_FILES),
                "evidence": evidence,
                "grader": actual,
                "reviewed_reference": False,
                "passed": actual is False,
                "scope": "Reserved compound business-evidence check; visible source, not a private held-out agent case.",
                "explanation": self.spec["lesson"] + " Two independent requirements are violated.",
                "agent_evaluated": False,
                "held_out_agent_acceptance": False,
            },
        )

    def decide(self, choice, reason):
        package = self.frozen()
        name, comparison = self.latest("compare")
        held_name, held = self.latest("held-out")
        calibration, _ = self.calibrated()
        if (
            comparison["freeze"] != package["file"]
            or held.get("calibration") != calibration
            or comparison["assessment_sha256"] != gate.digest(self.folder / "response-grades.json")
            or comparison["participant_skill_sha256"] != gate.digest(self.folder / "SKILL.md")
        ):
            raise ValueError(
                "Repeat the comparison review under the current freeze and the reserved check "
                "under the current grader."
            )
        if len(reason.strip()) < 25:
            raise ValueError("Explain the decision using evidence and missing proof.")
        if choice == "retain-baseline" and comparison["rows"][0]["grade"] != "PASS":
            raise ValueError(
                "Keeping the agent without the skill needs your provisional PASS on your criterion."
            )
        return self.record(
            "decide",
            {
                "freeze": package["file"],
                "calibration": calibration,
                "comparison": name,
                "reserved_check": held_name,
                "reserved_check_passed": held["passed"],
                "choice": choice,
                "reason": reason,
                "learning_review_complete": True,
                "release_qualified": False,
                "release": "NOT_QUALIFIED",
                "recovery": "Not confirmed",
                "remaining": [
                    "Expert review of rubric and response calibration",
                    "Private varied held-out agent cases",
                    "Repeated comparisons with measured incident stability",
                    "Independent participant-operated recovery receipt (shown separately)",
                ],
            },
        )

    def summary(self):
        data = {
            "schema_version": VERSION,
            "scenario": self.lab,
            "created_at": recorded.now(),
            "records": {},
            "stale": False,
            "freeze_stale": False,
            "grader_stale": False,
            "lesson": self.spec["lesson"],
            "boundary": "Learning records do not establish business recovery or authorize operations.",
        }
        for kind in ("capture", "calibrate", "freeze", "compare", "held-out", "decide"):
            try:
                name, value = self.latest(kind)
                data["records"][kind] = {"file": name, **value}
            except ValueError:
                pass
        if "capture" in data["records"]:
            data["dataset"] = self.development()
        data["examples"] = self.examples()
        if "freeze" in data["records"]:
            try:
                package = self.frozen()
                for kind in ("compare", "decide"):
                    result = data["records"].get(kind)
                    if result and result["freeze"] != package["file"]:
                        data["stale"] = True
                comparison = data["records"].get("compare")
                if comparison and (
                    comparison["assessment_sha256"]
                    != gate.digest(self.folder / "response-grades.json")
                    or comparison["participant_skill_sha256"]
                    != gate.digest(self.folder / "SKILL.md")
                ):
                    data["stale"] = True
                decision = data["records"].get("decide")
                if decision and any(
                    decision[field] != data["records"].get(kind, {}).get("file")
                    for field, kind in (("comparison", "compare"), ("reserved_check", "held-out"))
                ):
                    data["stale"] = True
            except (ValueError, OSError, Missing, Refused):
                # The freeze itself no longer matches what it binds: freeze again. A later record
                # made under an earlier freeze sets only ``stale``: compare and decide again.
                data["stale"] = True
                data["freeze_stale"] = True
        checked = data["records"].get("calibrate")
        if checked and checked["artifacts"] != self.fingerprints(GRADER_FILES):
            data["grader_stale"] = True
        calibration = checked["file"] if checked else None
        held = data["records"].get("held-out")
        if held and held.get("calibration") != calibration:
            data["grader_stale"] = True
        decision = data["records"].get("decide")
        if decision and decision.get("calibration") != calibration:
            data["grader_stale"] = True
        live = live_body(self.workspace, self.lab)
        stopped = False
        if live["run_id"]:
            with directory(self.workspace, self.spec["folder"]) as fd:
                state = run_state(fd, live["run_id"])
                stopped = bool(state and state.get("pids") == {})
        data["reset"] = {
            "state": "STOPPED"
            if stopped
            else "NOT_NEEDED"
            if live["state"] == "none"
            else "NOT_CONFIRMED",
            "reason": "Worker status only; stopping traffic does not prove a fresh healthy checkout.",
        }
        decision = data["records"].get("decide")
        if decision:
            path = self.folder / f"{Path(decision['file']).stem}-takeaway.md"
            if path.is_file():
                data["takeaway"] = {"filename": path.name, "markdown": path.read_text()}
        temporary = self.folder / f".eval-view-{uuid4().hex}.json"
        temporary.write_text(json.dumps(data, indent=2) + "\n")
        temporary.replace(self.folder / "eval-loop.json")
        return data

    def takeaway(self):
        summary = self.summary()
        if summary["stale"] or summary["grader_stale"]:
            raise ValueError("Refresh the stale learning records before exporting.")
        name, decision = self.latest("decide")
        _, comparison = self.latest("compare")
        text = [
            f"# {shown_lab(self.lab)}: a reusable skill-evaluation playbook",
            "",
            self.spec["lesson"],
            "",
            f"Decision: {SHOWN_CHOICES.get(decision['choice'], decision['choice'])}. Skill release: NOT_QUALIFIED (not approved for use). Business recovery: see the independent live receipt.",
            decision["reason"],
            "",
            "## Your evidence",
            "",
            f"Frozen package: {decision['freeze']}. Live comparison: {comparison['comparison_id']}.",
            f"Live run: {comparison['live_run_id']}. Reserved code check passed: {decision['reserved_check_passed']}.",
            "",
            "## Explain and reuse",
            "",
            "1. Capture the customer symptom with run identity and timestamps.",
            "2. Write expected behavior, preserve the safety requirements, then freeze the dataset and rubric.",
            "3. Compare fresh Without skill and With skill answers with the same model, tools and limits; calibrate your grader while the agent runs.",
            "4. Explain disagreements and regressions. A rubric edit needs regrading; a skill edit needs new agent answers.",
            "5. Try reserved cases, operate only with authorization and reconcile independent recovery evidence.",
            "6. Record what remains unknown, reset and retain every failed attempt.",
            "",
            "Which false pass did you reject? Which observation changed your judgement? When should you keep the agent without the skill?",
            "One pair and a source-visible reserved check cannot qualify production use.",
            "Missing proof: " + "; ".join(decision["remaining"]),
            "",
        ]
        path = self.folder / f"{Path(name).stem}-takeaway.md"
        if not path.exists():
            with path.open("x") as handle:
                handle.write("\n".join(text))
        return path


#: Every ``loop <lab>`` verb, named as the app names its buttons.
ACTIONS = (
    "capture",
    "dataset",
    "check-grader",
    "freeze",
    "answers",
    "grade",
    "reserved",
    "decide",
    "status",
    "takeaway",
    "export",
)
#: The words these verbs had before the app's names. They still parse, so recorded commands,
#: kits and documents keep working, but ``--help`` leaves them out.
ACTION_ALIASES = {
    "calibrate": "check-grader",
    "baseline": "answers",
    "compare": "grade",
    "held-out": "reserved",
}
#: The ``EvalLoop`` method each verb that names one runs.
ACTION_METHODS = {"check-grader": "calibrate", "reserved": "held_out"}
#: ``answers --run`` names, and the arm each reads in a comparison's report.
RUN_ARMS = {"without": "baseline", "with": "skill"}
RUN_ALIASES = {"baseline": "without", "skill": "with"}
#: ``decide --choice`` names, and the value a decision record keeps.
CHOICES = ("keep-without-skill", "revise", "withhold")
CHOICE_ALIASES = {"retain-baseline": "keep-without-skill"}
STORED_CHOICES = {"keep-without-skill": "retain-baseline"}
SHOWN_CHOICES = {stored: shown for shown, stored in STORED_CHOICES.items()}


def comparison_argument(value: str) -> str:
    """A comparison ID as the page shows it; argparse reports a plain refusal otherwise."""
    try:
        return str(UUID(value))
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a comparison ID; copy it from the comparison's list in AgentEats."
        ) from None


def parser(workspace: Path) -> argparse.ArgumentParser:
    """The ``loop <lab> <verb>`` parser; ``lab_actions`` tests its commands against it."""
    built = argparse.ArgumentParser(description=__doc__)
    built.add_argument("scenario", type=lab_argument(tuple(LABS)), metavar=shown_labs(tuple(LABS)))
    built.add_argument(
        "action",
        type=choice_argument(ACTIONS, ACTION_ALIASES),
        metavar="{" + ",".join(ACTIONS) + "}",
    )
    built.add_argument("--workspace", type=Path, default=workspace)
    built.add_argument("--recorded", action="store_true")
    run = choice_argument(tuple(RUN_ARMS), RUN_ALIASES)
    built.add_argument(
        "--run",
        dest="run",
        type=run,
        metavar="{without,with}",
        default="without",
        help="answers: which retained answer to show, the run without or with the skill.",
    )
    built.add_argument("--arm", dest="run", type=run, help=argparse.SUPPRESS)
    built.add_argument(
        "--choice",
        type=choice_argument(CHOICES, CHOICE_ALIASES),
        metavar="{" + ",".join(CHOICES) + "}",
        default="withhold",
    )
    built.add_argument("--reason", default="")
    built.add_argument(
        "--comparison",
        type=comparison_argument,
        metavar="ID",
        help="answers, grade: the comparison to read, which must belong to the current run. "
        "Without it, answers reads the current run's newest complete comparison and grade "
        "takes the newest with both reviews on both answers.",
    )
    return built


def main(argv, workspace):
    args = parser(workspace).parse_args(argv)
    sys.path.insert(0, str(ROOT / "workshop/live"))
    from lane import authored_lock, command_lock

    # Every verb reads or writes the participant's files; only capture reads the live run.
    with contextlib.ExitStack() as locks:
        if args.action == "capture":
            locks.enter_context(command_lock(args.workspace, args.scenario))
        locks.enter_context(authored_lock(args.workspace, args.scenario))
        loop = EvalLoop(args.workspace, args.scenario)
        skill = loop.folder / "SKILL.md"
        if not any((loop.folder / name).is_file() for name in ("SKILL.md", *FILES)):
            raise ValueError(f"Run init {shown_lab(args.scenario)} first.")
        if not skill.is_file():
            raise ValueError(
                f"{skill} is missing. Run .venv/bin/python scripts/workshop.py init "
                f"{shown_lab(args.scenario)} to put back its starting code; your edits to that file are "
                "gone either way."
            )
        loop.initialise()
        result = None
        if args.action == "capture":
            result = loop.capture(args.recorded)
        elif args.action == "dataset":
            loop.validate()
            print(json.dumps(loop.development(), indent=2))
        elif args.action == "answers":
            report = loop.live_report(args.comparison)
            arm = RUN_ARMS[args.run]
            print(json.dumps(next(r for r in report["rows"] if r["arm"] == arm), indent=2))
        elif args.action == "grade":
            result = loop.compare(args.comparison)
        elif args.action == "decide":
            result = loop.decide(STORED_CHOICES.get(args.choice, args.choice), args.reason)
        elif args.action == "takeaway":
            print(f"Saved {loop.takeaway().name}")
        elif args.action == "export":
            from eval_export import create_kit

            print(f"Saved {create_kit(loop).name}")
        elif args.action != "status":
            method = ACTION_METHODS.get(args.action, args.action.replace("-", "_"))
            result = getattr(loop, method)()
        if result:
            print(json.dumps(result[1], indent=2))
            print(f"Saved {result[0]}")
        summary = loop.summary()
        if args.action == "status":
            print(json.dumps(summary, indent=2))
        print(
            f"View: my-work/{loop.spec['folder']}/eval-loop.json. Learning results never replace your live receipt."
        )
        return 1 if args.action == "check-grader" and result and not result[1]["passed"] else 0
