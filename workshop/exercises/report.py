"""Export unsigned participant practice for the browser, without publishing evidence."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from urllib.parse import urlsplit
from uuid import uuid4

from gate import json_text, write_json

#: The most a report may hold, both as the file AgentEats loads and in the compact form the
#: return link carries (base64 of 24,000 bytes is the app's 32,000-character fragment limit).
MAX_BYTES = 24_000


def app_origin(value):
    url = urlsplit(value)
    secure = url.scheme == "https"
    loopback = url.scheme == "http" and url.hostname in {"127.0.0.1", "localhost", "::1"}
    if (
        not (secure or loopback)
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or any(char.isspace() for char in value)
    ):
        raise ValueError(
            "Use your HTTPS AgentEats URL or a local loopback URL, without credentials or query parameters."
        )
    return f"{url.scheme}://{url.netloc}"


def export_report(folder, scenario, artifacts, engine, case_bank, app_url=None):
    origin = app_origin(app_url) if app_url else None
    results = []
    for path in sorted(folder.glob("result-*.json")):
        row = json.loads(path.read_text())
        if row.get("scenario") != scenario or row.get("evidence_kind") != "authored_practice":
            raise ValueError(f"Unexpected result in {path.name}; inspect it before exporting.")
        results.append((path, row))
    matching = [
        (path, row)
        for path, row in results
        if row.get("artifacts") == artifacts and row.get("engine") == engine
    ]
    if not matching:
        raise ValueError("No checks match your current files. Run submit first.")
    suites = []
    for suite in ("practice", "regression"):
        candidates = [(path, row) for path, row in matching if row.get("suite") == suite]
        if not candidates:
            continue
        path, row = max(candidates, key=lambda item: item[1]["completed_at"])
        expected = {case["name"] for case in case_bank if case["suite"] == suite}
        outcomes = row.get("outcomes", [])
        if (
            len(outcomes) != len(expected)
            or {case["case"] for case in outcomes} != expected
            or any(type(case["passed"]) is not bool for case in outcomes)
            or row.get("passed") is not all(case["passed"] for case in outcomes)
            or any(
                row.get(key) is not False
                for key in ("agent_invoked", "live_recovery", "skill_semantics_evaluated")
            )
        ):
            raise ValueError(f"Inconsistent result {path.name}; run check again.")
        if suite == "regression":
            freeze = folder / str(row.get("freeze", ""))
            if freeze.parent != folder or not freeze.name.startswith("freeze-"):
                raise ValueError("Invalid regression freeze; run submit again.")
            if json.loads(freeze.read_text()) != {
                "scenario": scenario,
                "artifacts": artifacts,
                "engine": engine,
            }:
                raise ValueError("Regression freeze differs from current files; run submit again.")
        suites.append(
            {
                "suite": suite,
                "completed_at": row["completed_at"],
                "result_file": path.name,
                "freeze": row.get("freeze"),
                "passed": row["passed"],
                "outcomes": [{"case": case["case"], "passed": case["passed"]} for case in outcomes],
            }
        )
    report = {
        "schema_version": 1,
        "evidence_kind": "authored_practice",
        "scenario": scenario,
        "exported_at": datetime.now(UTC).isoformat(),
        "artifacts": artifacts,
        "suites": suites,
        "history": {
            "results": len(results),
            "failed": sum(row.get("passed") is False for _, row in results),
        },
        "agent_invoked": False,
        "skill_semantics_evaluated": False,
        "live_recovery": False,
    }
    encoded = json.dumps(report, separators=(",", ":")).encode()
    text = json_text(report)
    if len(encoded) > MAX_BYTES or len(text.encode()) > MAX_BYTES:
        raise ValueError(f"Report is larger than the {MAX_BYTES:,} bytes AgentEats loads.")
    target = folder / f"report-{uuid4().hex[:12]}.json"
    write_json(target, report)
    print(f"REPORT {target}")
    print("Your own practice results. This report is not live recovery evidence.")
    if origin:
        fragment = base64.urlsafe_b64encode(encoded).decode().rstrip("=")
        print("Return to AgentEats (open the entire link in your app browser):")
        print(f"{origin}/lab/{scenario}#exercise={fragment}")
    else:
        print(
            "In AgentEats, Submit shows this report in its card by itself. "
            "Or add --app-url to print a return link."
        )
    return 0
