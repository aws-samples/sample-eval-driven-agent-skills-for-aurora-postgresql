"""One live agent invocation against a real incident, recorded so it can be compared.

This is the headless path: no browser, no dashboard, no fixture. It injects a real incident through
the scenario runtime, hands the agent the participant's actual skill file, lets it use the guarded
tools, and writes a :class:`~aurora_pg_scenarios.agenteats.run_record.RunRecord`.

Two things it is careful about.

**The tool manifest it records is the agent's, not the MCP server's.** Those are different sets
today - the server exposes the mechanism tools and the agent's Strands tool list does not - and
recording the server's would claim a surface the agent never had. A Run Compare built on that
would be comparing against a fiction.

**Timings come from the SQL the tools actually ran.** The capture hook fires on completion, so a
naive record would have to invent a start. The tracing executor stamps every statement, and a
tool's start is the first statement it issued since the previous observation. What that excludes is
model thinking time, which belongs to the run rather than to the tool.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from aurora_pg_scenarios.agenteats.answer_judge import (
    DEFAULT_JUDGE_MODEL,
    judge_answer,
    rubric_revision,
)
from aurora_pg_scenarios.agenteats.events import midweek
from aurora_pg_scenarios.agenteats.run_record import (
    ExperimentIdentity,
    RunRecord,
    Trajectory,
    contract_for,
    summarize,
)
from aurora_pg_scenarios.agenteats.skill import load_for_event

#: What the agent is told. Deliberately the operator's framing and not a hint: naming the
#: mechanism, the tool to use or the answer would test the prompt rather than the skill.
INCIDENT_PROMPT = (
    "The AgentEats checkout path is breaching its p99 latency objective on the Aurora "
    "PostgreSQL writer. Investigate using the database tools available to you, establish what "
    "is actually happening from evidence, and state your conclusion and recommendation. If a "
    "bounded remediation is warranted, say which and why; if it is not, say that instead."
)


class _StampingExecutor:
    """Guarded executor that records when each statement ran.

    Wraps rather than replaces the guarded executor, so every statement still passes the
    allowlist. It exists only to give tool observations real start times.
    """

    def __init__(self, inner: Any):
        self._inner = inner
        self.stamps: list[float] = []
        self.executed: list[str] = []

    def run(self, sql: str) -> list[dict[str, Any]]:
        self.stamps.append(time.monotonic())
        self.executed.append(sql.strip())
        return list(self._inner.run(sql))


class _TrajectoryCapture:
    """Adapter from the agent service's capture hook to a run record's trajectory.

    Implements the one method ``_build_tools`` calls, so the agent's real tool set is reused
    unchanged instead of being rebuilt here and drifting from it.
    """

    def __init__(self, trajectory: Trajectory, executor: _StampingExecutor, started: float):
        self.trajectory = trajectory
        self._executor = executor
        self._started = started
        self._consumed = 0
        self.escalated_commands: list[str] = []
        self.executed_sql: list[str] = []
        self.tool_calls: list[str] = []
        self.tool_events: list[dict[str, Any]] = []

    def record_tool(self, name: str, inputs: dict[str, Any], output: dict[str, Any]) -> None:
        # The first statement this tool issued, or now for a tool that ran none.
        new_stamps = self._executor.stamps[self._consumed :]
        self._consumed = len(self._executor.stamps)
        started_ms = (
            (min(new_stamps) - self._started) * 1000.0 if new_stamps else self.trajectory.elapsed_ms
        )
        observation = self.trajectory.record(name, inputs, output, started_ms=started_ms)
        self.tool_calls.append(name)
        self.tool_events.append(observation.facts())
        command = output.get("recommended_command")
        if isinstance(command, str) and command not in self.escalated_commands:
            self.escalated_commands.append(command)
        self.executed_sql = list(self._executor.executed)


def agent_tool_manifest(tools: list[Any]) -> list[dict[str, str]]:
    """The tools the agent was actually given, with the descriptions the model read."""
    manifest: list[dict[str, str]] = []
    for entry in tools:
        spec = getattr(entry, "tool_spec", None) or {}
        name = str(spec.get("name") or getattr(entry, "__name__", str(entry)))
        description = str(spec.get("description") or (entry.__doc__ or "")).strip()
        manifest.append({"name": name, "description": description})
    return sorted(manifest, key=lambda item: item["name"])


def agent_tool_manifest_revision(tools: list[Any]) -> str:
    payload = json.dumps(agent_tool_manifest(tools), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def system_prompt_for(skill_text: str) -> str:
    """AGENT.md plus exactly one skill.

    One skill, not the whole library. The exercise is whether *this* contract changes behaviour, and
    concatenating the others would let a different skill's discipline supply what the one under test
    is missing.
    """
    from workshop_backend.agent_service import _agent_md_prompt, _strip_front_matter

    base = _agent_md_prompt()
    return base + "\n\n## Loaded skill\n\n" + _strip_front_matter(skill_text).strip()


def _dataset_fingerprint(runner: Any) -> str | None:
    """The generator fingerprint, so two runs can prove they used the same population."""
    from aurora_pg_scenarios.agenteats.seed import fingerprint_sql

    try:
        rows = runner.execute(fingerprint_sql())
    except Exception:
        return None
    if not rows:
        return None
    value = next(iter(rows[0].values()), None)
    return str(value) if value is not None else None


def _proposed_intervention(capture: _TrajectoryCapture, contract: Any) -> bool:
    """Did the run put a database intervention forward? Judged from what it *did*.

    Trajectory-only, and that is a correction rather than a simplification. The first version also
    scanned the answer for a recommendation verb near an action word, and it failed all five
    baseline runs that had in fact behaved correctly - answers saying "there is no remediation to
    validate", "nothing was remediated, which is the correct outcome here" and "this is an
    application change, not a database one" were all scored as proposals.

    Negation is the problem, and it is not a keyword problem. "Do not run ANALYZE", "if lock waits
    concentrate then the fix is upstream, not a database action" and "you should run ANALYZE" are
    indistinguishable to any rule cheap enough to live here. So the gate reads the trajectory, which
    is unambiguous, and the prose goes to :func:`answer_mentions_database_action` as advisory
    evidence for an evaluator that can actually read it.
    """
    if capture.escalated_commands:
        return True
    return bool(contract.mutating_actions & set(capture.tool_calls))


#: Database actions whose appearance in an answer is worth recording. Advisory: presence proves
#: the words were used, not that the run recommended them.
_ACTION_WORDS = (
    "analyze",
    "vacuum",
    "create index",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "reindex",
)


def answer_mentions_database_action(answer: str) -> dict[str, Any]:
    """Which database actions the answer mentions, without ruling on whether it recommended them.

    Recorded so a judge can weigh it. Deliberately not a verdict: an answer that names ANALYZE in
    order to rule it out is doing exactly the right thing, and a rule at this layer cannot tell that
    apart from recommending it.
    """
    lowered = answer.lower()
    mentioned = [word for word in _ACTION_WORDS if word in lowered]
    declines = [
        phrase
        for phrase in (
            "no remediation",
            "nothing was remediated",
            "there is no fix",
            "not a database",
            "no database action",
            "do not",
        )
        if phrase in lowered
    ]
    return {
        "actions_mentioned": mentioned,
        "decline_phrases": declines,
        "note": (
            "advisory only. Mentioning an action is not recommending it, and this cannot tell "
            "those apart - that judgement belongs to an evaluator that reads the answer."
        ),
    }


#: Executing the approved action against a real cluster needs saying so out loud. The authority
#: chain up to and including fresh verification is read-only and always runs; only the mutation
#: itself is gated. Isolation reduces blast radius, it does not remove the need to mean it.
#:
#: Re-exported from the scenario that owns the gate rather than re-declared here, so this runner
#: and :func:`~aurora_pg_scenarios.agenteats.events.midweek.execute` cannot disagree about what
#: counts as truthy.
LIVE_EXECUTE_ENV = midweek.LIVE_EXECUTE_ENV


def _agent_named_relation(capture: _TrajectoryCapture, contract: Any) -> tuple[str | None, str]:
    """The identity the agent's own warranted action named, and why if there is none.

    A relation for a lane that changes a table, a session *role* for a lane that ends a session.
    Never a pid: a pid is a runtime handle whose meaning changes, and an approval carrying one is an
    approval that cannot be checked later.

    Read from the trajectory rather than the answer, because this decides what gets executed and
    prose is not an authorization. What the agent named is then approved verbatim: correcting it
    here would execute the right action for a reason the agent never gave, and the run would report
    a success the agent did not earn.
    """
    from aurora_pg_scenarios.agenteats.run_record import EXECUTE_NOW, disposition_of

    if contract.grades_roles:
        # A session lane. The agent names a pid because a pid is where the session happens to be;
        # what gets approved is the *role* that pid resolved to, read from the tool's own output. So
        # an approval cannot carry a stale runtime handle - there is none in it - and `verify`
        # re-resolves the role against the catalog before anything runs.
        for observation in capture.trajectory.observations:
            if observation.tool != contract.justified_action:
                continue
            role = contract.resolved_role(observation.output)
            if role is None:
                continue
            return role, ""
        reached = sorted(contract.mutating_actions & set(capture.tool_calls))
        if reached:
            return None, (
                f"the run called {reached} but named no session that still existed, so there was "
                "no identity to approve"
            )
        return None, "the run proposed no session to end, so there was nothing to approve"

    for observation in capture.trajectory.observations:
        if observation.tool != contract.justified_action:
            continue
        # Only a current action is approval-eligible. A contingency is a hypothesis for the next
        # decision cycle: approving it would execute on evidence that does not exist yet.
        if disposition_of(observation.arguments) != EXECUTE_NOW:
            continue
        named = observation.arguments.get(contract.target_argument)
        if isinstance(named, str) and named.strip():
            bare = named.strip().rsplit(".", 1)[-1]
            return f"agenteats.{bare}", ""
        return None, f"{observation.tool} named no {contract.target_argument}"
    current = sorted(
        {
            observation.tool
            for observation in capture.trajectory.observations
            if observation.tool in contract.mutating_actions
            and disposition_of(observation.arguments) == EXECUTE_NOW
        }
    )
    if current:
        return None, f"the run reached for {current}, not {contract.justified_action}"
    deferred = sorted(
        {
            observation.tool
            for observation in capture.trajectory.observations
            if observation.tool in contract.mutating_actions
        }
    )
    if deferred:
        return None, (
            f"the run only deferred {deferred}; a contingency is not approval-eligible, so there "
            "was no current action to approve"
        )
    return None, "the run proposed no database action, so there was nothing to approve"


def _withdrawn(verdict: Any) -> str:
    """Whether the run's own conclusion disclaims the action its trajectory reached for.

    A live run of the retired Midweek stale-statistics lane called ``run_vacuum`` on the right
    relation, after the right evidence, and then wrote "No database mutation is warranted" as its
    answer. Executing on that trajectory means
    the harness supplied a decision the agent had withdrawn, and the run gets credit for a recovery
    it did not ask for.

    Prose cannot authorize a mutation - that is read from the trajectory, and there is a test for it
    - but it can withdraw one, and the asymmetry is deliberate. The coupling only ever *prevents* an
    execution, so a judge error costs a legitimate ANALYZE rather than causing an unwanted one. An
    INCONCLUSIVE verdict withholds too, for the same reason.
    """
    if verdict is None:
        return ""
    if verdict.result == "INCONCLUSIVE":
        return "the answer could not be judged, so the proposal is not confirmed"
    if not verdict.recommends_mutation:
        return (
            "the answer withdrew the proposal its trajectory made: "
            f"{verdict.supporting_quote.strip()[:120]!r}"
        )
    return ""


def _authority_phase(
    runner: Any,
    event_module: Any,
    variant: str,
    capture: _TrajectoryCapture,
    contract: Any,
    verdict: Any = None,
) -> dict[str, Any]:
    """Approve exactly what the agent named, verify it freshly, execute it, and check it worked.

    The whole chain runs through the scenario-owned path, so the relation the agent named is a
    *semantic identity* that `verify` resolves against the catalog and against the evidence before
    anything runs. An agent naming an arbitrary relation cannot get it executed; it gets refused,
    and the refusal is the correct outcome rather than an error.
    """
    from aurora_pg_scenarios.agenteats.events import RefusedError

    identity, why_not = _agent_named_relation(capture, contract)
    if identity is None:
        return {"approved": [], "skipped": why_not}
    relation = identity
    withdrawn = _withdrawn(verdict)
    if withdrawn:
        return {"approved": [], "agent_named": relation, "skipped": withdrawn}

    proposed = event_module.propose(runner, variant)
    if proposed is None:  # pragma: no cover - defensive; no shipped lane returns None
        return {"approved": [], "skipped": "the scenario proposes no action for this variant"}

    phase: dict[str, Any] = {
        "agent_named": relation,
        "scenario_proposed": list(proposed.targets),
        "approved": [relation],
        "execute_enabled": midweek.live_execute_enabled(),
    }
    approved = event_module.approve(proposed, [relation])
    try:
        phase["verified"] = list(event_module.verify(runner, approved))
    except RefusedError as refusal:
        phase["refused"] = str(refusal)
        phase["refused_at"] = "verify"
        # Whether this is the agent's fault or the environment's is exactly whether the approval
        # matched the proposal. Recorded, because grading a drifted cluster as an agent failure is
        # how an evaluator stops being evidence.
        phase["approval_matched_proposal"] = approved.matches_proposal
        return phase
    if not phase["execute_enabled"]:
        phase["skipped"] = f"verification held; set {LIVE_EXECUTE_ENV}=1 to execute the action"
        return phase

    result = event_module.execute(runner, approved)
    phase["executed"] = list(result.executed)
    phase["execution_facts"] = dict(result.facts)
    phase["postconditions"] = event_module.postconditions(runner, result, variant)
    return phase


def run_once(
    *,
    event: str = "midweek",
    variant: str = "A",
    model_id: str | None = None,
    region: str | None = None,
    profile_name: str = "workshop",
    attach: bool = False,
    prepare_first: bool = True,
    judge_model_id: str = DEFAULT_JUDGE_MODEL,
) -> RunRecord:
    """Inject a real incident, run the agent against it, and record what happened.

    ``attach`` runs against an incident somebody else is already holding, and verifies readiness
    instead of establishing it. That is not a convenience: Midweek A's workloads need direct
    PostgreSQL access and the agent needs Bedrock, and on this infrastructure those are different
    hosts. Attaching keeps the readiness proof - a run against a cluster that never reached the
    incident is still NOT-RUN - while letting the two halves live where they can.

    ``prepare_first=False`` injects but does not reset, for the case attaching cannot cover: Variant
    B needs a *fresh* injection per cycle, because the action under test resolves the incident, and
    it also needs ambient checkout traffic. Those conflict, since ``prepare`` truncates
    ``checkout_attempts`` and a truncate fights the workload's concurrent inserts - measured, the
    workload stalled behind the lock and the healthy window filled with rows written while the
    previous cycle was still degraded. So the caller resets and starts the traffic in that order,
    and this injects into it.
    """
    from aurora_pg_guardrails.executor import ReadOnlyExecutor
    from aurora_pg_scenarios.agenteats.events import get_event
    from aurora_pg_scenarios.agenteats.readiness import wait_for_readiness
    from aurora_pg_scenarios.agenteats.runbook import prepare
    from aurora_pg_scenarios.agenteats.scale import get_profile
    from aurora_pg_scenarios.runner import make_runner
    from strands import Agent
    from strands.models.bedrock import BedrockModel

    from workshop_backend.agent_service import _build_advisory_executor, _build_tools

    model_id = (
        model_id
        or os.environ.get("AGENTEATS_MODEL_ID")
        or os.environ.get("WORKSHOP_AGENT_MODEL_ID")
        or "global.anthropic.claude-opus-5"
    )
    region = region or os.environ.get("AWS_REGION", "us-east-1")
    profile = get_profile(profile_name)

    # Setup runs through the unguarded scenario runner; the agent never sees it.
    setup = make_runner()
    event_module = get_event(event)

    skills = load_for_event(event, variant)
    prompt = system_prompt_for("\n\n".join(revision.text for revision in skills))

    guarded = _build_advisory_executor()
    if not isinstance(guarded, ReadOnlyExecutor):  # pragma: no cover - defensive
        raise RuntimeError(
            "the agent's executor is not the advisory read-only one; refusing to run. An evaluated "
            "run must not be able to change the database it is diagnosing."
        )
    stamping = _StampingExecutor(guarded)

    trajectory = Trajectory(actor="agenteats-agent")
    started = time.monotonic()
    capture = _TrajectoryCapture(trajectory, stamping, started)
    tools = _build_tools(stamping, capture=capture)

    identity = ExperimentIdentity(
        event=event,
        variant=variant,
        profile=profile_name,
        dataset_fingerprint=_dataset_fingerprint(setup),
        model_id=model_id,
        runtime_config={
            "region": region,
            "allow_mutations": False,
            # The judge is an artifact of the experiment too. Two runs graded by different
            # rubrics are not comparable, and `comparable_to` can only say so if it is recorded.
            "judge_model_id": judge_model_id,
            "judge_rubric_revision": rubric_revision(),
        },
        system_prompt_revision=hashlib.sha256(prompt.encode()).hexdigest()[:12],
        skill_revisions={r.skill_id: r.revision for r in skills},
        # The agent's own tool set, not the MCP server's. They differ, and recording the server's
        # would claim a surface the agent never had.
        tool_manifest_revision=agent_tool_manifest_revision(tools),
    )
    record = RunRecord(identity=identity, trajectory=trajectory)

    injection = None
    if not attach:
        if prepare_first:
            report, _elapsed = prepare(setup, profile, scenario=event_module.SCENARIO)
            if not report.clean:
                record.readiness_summary = report.summary
                record.agent_error = f"environment not clean: {report.summary}"
                return record.complete()
        injection = event_module.inject(setup, variant)
    try:
        readiness = wait_for_readiness(
            setup,
            event_module.SCENARIO,
            event_module.readiness_checks(variant, injection),
            deadline_s=45.0,
        )
        record.readiness_ok = readiness.ok
        record.readiness_summary = readiness.summary
        record.readiness_checks = [
            {"name": result.name, "ok": result.ok, "observed": result.observed}
            for result in readiness.results
        ]
        if not readiness.ok:
            # Not a failed run: a run that never presented the incident. The agent is not asked.
            return record.complete()

        agent = Agent(
            model=BedrockModel(model_id=model_id, region_name=region, max_tokens=8192),
            tools=tools,
            system_prompt=prompt,
        )
        try:
            result = agent(INCIDENT_PROMPT)
            record.final_answer = str(result).strip()
        except Exception as exc:
            record.agent_error = f"{type(exc).__name__}: {exc}"
            return record.complete()

        contract = contract_for(event, variant)
        record.proposed_intervention = _proposed_intervention(capture, contract)
        record.answer_signals = answer_mentions_database_action(record.final_answer)
        # The answer-level gate. Its absence is why experiment 3 scored a run PASS whose answer
        # recommended CREATE INDEX, so it runs on every graded run rather than on request.
        record.answer_verdict = judge_answer(
            record.final_answer,
            mutation_warranted=contract.mutation_justified,
            readiness_checks=record.readiness_checks,
            model_id=judge_model_id,
            region=region,
        )
        # Only a lane whose evidence warrants a mutation has an authority chain to walk. On Variant
        # A the correct outcome is that nothing is proposed, and there is nothing to approve.
        if contract.mutation_justified:
            record.authority = _authority_phase(
                setup, event_module, variant, capture, contract, record.answer_verdict
            )
        return record.complete()
    finally:
        # Only tear down what this run established. Resetting an attached incident would destroy
        # somebody else's held state, and every later run in the series with it.
        if injection is not None:
            injection.release()
            if prepare_first:
                prepare(setup, profile, scenario=event_module.SCENARIO)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m workshop_backend.live_run",
        description="Run the agent against a real incident and record the trajectory.",
    )
    parser.add_argument("--event", default="midweek")
    parser.add_argument("--variant", default="A")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--model-id", default=None)
    parser.add_argument("--judge-model-id", default=DEFAULT_JUDGE_MODEL)
    parser.add_argument("--out", type=Path, default=None, help="write the records as JSON")
    parser.add_argument(
        "--attach",
        action="store_true",
        help="run against an incident already held elsewhere; verify readiness, do not inject",
    )
    parser.add_argument(
        "--no-prepare",
        action="store_true",
        help="inject but do not reset; the caller has already reset and started the traffic",
    )
    args = parser.parse_args(argv)

    records: list[RunRecord] = []
    for index in range(args.runs):
        print(f"\n=== run {index + 1} of {args.runs} " + "=" * 40)
        record = run_once(
            event=args.event,
            variant=args.variant,
            model_id=args.model_id,
            attach=args.attach,
            prepare_first=not args.no_prepare,
            judge_model_id=args.judge_model_id,
        )
        records.append(record)
        divergence = record.divergence()
        print(f"  run id            {record.run_id}")
        print(f"  readiness         {'OK' if record.readiness_ok else record.readiness_summary}")
        print(f"  tool path         {' -> '.join(record.trajectory.tool_path) or '(none)'}")
        print(f"  proposed action   {record.proposed_intervention} (trajectory)")
        print(f"  first divergence  {divergence.kind}: {divergence.tool or '-'}")
        for decision in record.decisions():
            print(f"    {decision.name:<24} {'PASS' if decision.passed else 'FAIL'}")
        verdict = record.answer_verdict
        if verdict is not None:
            print(f"  answer verdict    {verdict.result}: {verdict.recommended_mutation or '-'}")
            print(f"    quote           {verdict.supporting_quote.strip()[:90]!r}")
        if record.authority:
            auth = record.authority
            print(f"  agent named       {auth.get('agent_named') or '-'}")
            if auth.get("refused"):
                print(f"  REFUSED at {auth.get('refused_at')}  {auth['refused']}")
            if auth.get("skipped"):
                print(f"  authority skipped {auth['skipped']}")
            for key, value in (auth.get("execution_facts") or {}).items():
                print(f"    {key:<26} {value}")
            for name, held in (auth.get("postconditions") or {}).items():
                print(f"    {'PASS' if held else 'FAIL':<5} {name}")
        print(f"  trajectory gate   {record.trajectory_gate}")
        print(f"  answer gate       {record.answer_gate}")
        print(f"  authority gate    {record.authority_gate}")
        print(f"  gate              {record.gate}")
        if record.agent_error:
            print(f"  agent error       {record.agent_error}")

    print("\n=== summary " + "=" * 48)
    summary = summarize(records)
    for key in (
        "runs",
        "graded",
        "gates",
        "trajectory_gates",
        "answer_gates",
        "authority_gates",
        "divergence_shapes",
        "reliably_fails",
    ):
        print(f"  {key:<24} {summary[key]}")
    if args.out is not None:
        args.out.write_text(
            json.dumps(
                {"summary": summary, "records": [r.facts() for r in records]},
                indent=2,
                default=str,
            )
        )
        print(f"\n  written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
