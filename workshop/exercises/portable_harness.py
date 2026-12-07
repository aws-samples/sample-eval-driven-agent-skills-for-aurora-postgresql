"""Portable Python 3.11+ harness. Standard library only; no workshop host required.

Run from an exported kit: python harness.py --help. Adapter commands are explicitly
chosen by the operator and receive JSON on stdin. They must print one JSON object.
The harness never grants permission to repair a database.
"""

from __future__ import annotations

import sys

MINIMUM_PYTHON = (3, 11)

if sys.version_info < MINIMUM_PYTHON:
    found = ".".join(str(part) for part in sys.version_info[:3])
    needed = ".".join(str(part) for part in MINIMUM_PYTHON)
    sys.stderr.write(f"harness.py needs Python {needed} or later, but this is Python {found}.\n")
    raise SystemExit(2)

import argparse  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import shlex  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
from datetime import UTC, datetime  # noqa: E402
from pathlib import Path  # noqa: E402
from uuid import uuid4  # noqa: E402

from authored import run_authored  # noqa: E402
from kit_scrub import scrub  # noqa: E402

GRADES = {"PASS", "PARTIAL", "FAIL", "NOT_ASSESSABLE"}
STDERR_TAIL_BYTES = 2048
STDERR_SCRUB_CHARS = 8192
STDERR_CUT_GUARD = 512
STDERR_CUT_SKIP = 1024
SHOWN_ARM = {"baseline": "Without skill", "skill": "With skill"}


def read(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _whole_start(window):
    """The window without its first, possibly cut, line or word.

    The cut can fall inside a secret, and the scrub recognises a shape only when it is whole, so
    the remainder of a cut secret would pass as plain text. The partial first line is dropped
    when it ends within ``STDERR_CUT_GUARD`` characters, else the first word; a window with
    neither drops its first ``STDERR_CUT_GUARD`` characters.
    """
    head = window[:STDERR_CUT_GUARD]
    for separator in ("\n", " ", "\t"):
        position = head.find(separator)
        if position >= 0:
            return window[position + 1 :]
    return window[STDERR_CUT_GUARD:]


def stderr_tail(text):
    """The last ``STDERR_TAIL_BYTES`` of an adapter's error output, private shapes removed.

    The scrub is quadratic on a long unbroken line (about 0.7 s for 8 KiB, 18 s for 40 KiB), so
    only the last ``STDERR_SCRUB_CHARS`` characters of the output are scrubbed. A cut window may
    begin between a credential's name and its value, and the value alone is not recognised. The
    scrub only shortens text, so its first ``STDERR_CUT_SKIP`` characters cover at least the first
    ``STDERR_CUT_SKIP`` of the window and are never shown. A value longer than that whose name
    falls before the cut can still show its end.
    """
    text = text.strip()
    cut = len(text) > STDERR_SCRUB_CHARS
    if cut:
        text = _whole_start(text[-STDERR_SCRUB_CHARS:])
    scrubbed = scrub(text)
    if cut:
        scrubbed = scrubbed[STDERR_CUT_SKIP:]
    return scrubbed.encode()[-STDERR_TAIL_BYTES:].decode(errors="ignore").strip()


def call(command, payload, timeout):
    """Bound each invocation and kill its process group on timeout, retaining an error.

    An adapter that fails keeps the end of what it wrote to standard error in the error, so the
    participant can read why: a missing Region, no access to the model, a throttled call.
    """
    # A failing adapter may fill stderr without reading stdin. A private, rewound file lets
    # the parent drain both output pipes without blocking on an input write.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as adapter_input:
        json.dump(payload, adapter_input)
        adapter_input.seek(0)
        process = subprocess.Popen(  # noqa: S603 - explicit operator-selected argv; never a shell
            command,
            stdin=adapter_input,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    try:
        output, errors = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ValueError("Adapter timed out; its outcome remains unknown") from None
    if process.returncode != 0:
        said = stderr_tail(errors)
        raise ValueError(
            f"Adapter exited with status {process.returncode}" + (f":\n{said}" if said else "")
        )
    if len(output.encode()) > 2_097_152:
        raise ValueError("Adapter response exceeds 2 MiB")
    value = json.loads(output)
    if not isinstance(value, dict):
        raise ValueError("Adapter must return one JSON object")
    return value


def validate_review(value, rubric, answer):
    criteria = value.get("criteria")
    expected = {c["id"] for c in rubric["criteria"]}
    if (
        not isinstance(criteria, list)
        or len(criteria) != len(expected)
        or any(not isinstance(c, dict) for c in criteria)
        or {c.get("id") for c in criteria} != expected
    ):
        raise ValueError("Reviewer must grade every criterion exactly once")
    for row in criteria:
        quotes = row.get("quotes")
        if (
            row.get("grade") not in GRADES
            or not isinstance(row.get("reason"), str)
            or not row["reason"].strip()
            or not isinstance(quotes, list)
            or any(not isinstance(q, str) or not q.strip() or q not in answer for q in quotes)
            or (row["grade"] == "PASS" and not quotes)
        ):
            raise ValueError("Keep valid grades, reasons and exact supporting quotes")
    return criteria


def persist(path, result):
    temporary = path.with_name(f".{path.name}.pending")
    temporary.write_text(json.dumps(result, indent=2) + "\n")
    temporary.replace(path)


def run(args, result, output):
    rubric = read(args.rubric)
    skill = Path(args.skill).read_text()
    config = read(args.config)
    cases = read(args.cases)
    if not cases or len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Use nonempty cases with distinct IDs")
    result.update(
        rubric_sha256=sha(args.rubric),
        skill_sha256=sha(args.skill),
        cases_sha256=sha(args.cases),
        config_sha256=sha(args.config),
        agent_command=shlex.split(args.agent),
        reviewer_command=shlex.split(args.reviewer),
        scope="Operator-supplied adapters on fixed development evidence; no live recovery proof",
    )
    for trial in range(args.trials):
        for case in cases:
            pair = []
            for arm in ("baseline", "skill") if trial % 2 == 0 else ("skill", "baseline"):
                row = {"case": case["id"], "trial": trial + 1, "arm": arm, "status": "RUNNING"}
                result["rows"].append(row)
                persist(output, result)
                try:
                    # Neither rubric nor reference answers reach the agent adapter.
                    reply = call(
                        shlex.split(args.agent),
                        {
                            "case": case,
                            "skill": skill if arm == "skill" else "",
                            "config": config,
                            "session_id": uuid4().hex,
                        },
                        args.timeout,
                    )
                    answer = reply.get("answer")
                    observed = reply.get("configuration")
                    row.update(
                        answer=answer, configuration=observed, reviews=[], review_attempts=[]
                    )
                    if (
                        not isinstance(answer, str)
                        or not answer.strip()
                        or len(answer) > 100_000
                        or not isinstance(observed, dict)
                        or set(observed) != {"model", "tools", "limits"}
                        or observed != config
                    ):
                        raise ValueError(
                            "Agent must return answer and configuration (model, tools, limits)"
                        )
                    for index in range(2):
                        review = call(
                            shlex.split(args.reviewer),
                            {
                                "case": case,
                                "answer": answer,
                                "rubric": rubric,
                                "reviewer_index": index + 1,
                            },
                            args.timeout,
                        )
                        row["review_attempts"].append(review)
                        row["reviews"].append(validate_review(review, rubric, answer))
                        persist(output, result)
                    votes = [{c["id"]: c["grade"] for c in r} for r in row["reviews"]]
                    row["grades"] = {
                        key: votes[0][key] if votes[0][key] == votes[1][key] else "DISPUTED"
                        for key in votes[0]
                    }
                    row["status"] = "COMPLETE"
                    pair.append(row)
                except (ValueError, OSError, KeyError, TypeError) as error:
                    row.update(status="ERROR", error=str(error) or type(error).__name__)
                persist(output, result)
            matched = len(pair) == 2 and pair[0]["configuration"] == pair[1]["configuration"]
            for row in result["rows"]:
                if row["case"] == case["id"] and row["trial"] == trial + 1:
                    row["matched_configuration"] = matched
    result["all_attempts_complete"] = all(
        r["status"] == "COMPLETE" and r["matched_configuration"] for r in result["rows"]
    )
    result["passes_by_arm"] = {
        arm: {
            criterion["id"]: sum(
                row.get("matched_configuration") is True
                and row.get("grades", {}).get(criterion["id"]) == "PASS"
                for row in result["rows"]
                if row["arm"] == arm
            )
            for criterion in rubric["criteria"]
        }
        for arm in ("baseline", "skill")
    }
    return result["all_attempts_complete"]


def check(args, result, output):
    result.update(cases_sha256=sha(args.cases), grader_sha256=sha(args.grader))
    for case in read(args.cases):
        row = {"id": case["id"], "expected": case["expected"], "actual": None}
        try:
            value = run_authored(Path(args.grader), args.function, case["evidence"], 10)
            if type(value.get("returned")) is not bool:
                raise ValueError(f"Recovery check did not return a boolean: {value}")
            row["actual"] = value["returned"]
        except (ValueError, OSError, KeyError, TypeError) as error:
            row["error"] = str(error)
        row["passed"] = type(row["expected"]) is bool and row["actual"] is row["expected"]
        result["rows"].append(row)
        persist(output, result)
    return bool(result["rows"]) and all(r["passed"] for r in result["rows"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    business = commands.add_parser("check", help="Run business-evidence cases without AWS")
    business.add_argument("--grader", default="grader.py")
    business.add_argument("--function", default="confirmed")
    business.add_argument("--cases", default="business-cases.json")
    agent = commands.add_parser("run", help="Compare fresh agent answers through your adapters")
    agent.add_argument("--agent", required=True)
    agent.add_argument("--reviewer", required=True)
    agent.add_argument("--skill", default="SKILL.md")
    agent.add_argument("--rubric", default="rubric.json")
    agent.add_argument("--config", default="agent-config.json")
    agent.add_argument("--cases", default="agent-cases.json")
    agent.add_argument("--trials", type=int, choices=range(1, 6), default=1)
    agent.add_argument("--timeout", type=int, choices=range(1, 901), default=900)
    for sub in (business, agent):
        sub.add_argument("--output", type=Path, default=Path(f"result-{uuid4().hex[:12]}.json"))
    args = parser.parse_args()
    result = {
        "schema_version": "portable-agent-testing-v1",
        "action": args.action,
        "created_at": datetime.now(UTC).isoformat(),
        "rows": [],
        "production_qualified": False,
        "customer_recovery_confirmed": False,
    }
    with args.output.open("x") as handle:
        json.dump(result, handle)
    try:
        passed = (check if args.action == "check" else run)(args, result, args.output)
    except (ValueError, OSError, KeyError, TypeError) as error:
        result["error"] = str(error)
        passed = False
    result["completed_successfully"] = passed
    persist(args.output, result)
    agreed = ""
    if args.action == "check" and result["rows"]:
        count = sum(row["passed"] for row in result["rows"])
        agreed = f" {count} of {len(result['rows'])} cases agreed."
    print(
        f"Saved {args.output}.{agreed}{run_summary(args, result)} "
        "No production qualification or customer recovery is inferred."
    )
    return 0 if passed else 1


def run_summary(args, result):
    """A sentence on how a `run` went, on every path: runs complete, runs that errored, and the
    first error, whose last line says what the adapter reported."""
    if args.action != "run":
        return ""
    rows = result["rows"]
    done = sum(row["status"] == "COMPLETE" for row in rows)
    failed = [row for row in rows if row["status"] == "ERROR"]
    text = f" {done} of {len(rows)} runs complete, {len(failed)} errored."
    if failed:
        first = failed[0]
        lines = str(first.get("error", "")).strip().splitlines()
        last = (lines[-1] if lines else "the error has no message")[:300]
        label = f"case {first['case']}, {SHOWN_ARM[first['arm']]}"
        text += f" First error ({label}): {last} The whole text is in the file."
    elif "error" in result:
        text += f" The run stopped: {result['error']}"
    return text


if __name__ == "__main__":
    raise SystemExit(main())
