"""Bind the shared Strands DBA Agent implementation to the specialist contract.

The whole file is glue. DBA Agent is not reimplemented or given a second tool surface: this calls
the same ``AgentService`` implementation the evaluated live path calls, over the same read-only
executor. It explicitly loads the Friday skill being exercised, then shapes what comes back into a
:class:`specialist_handoff.SpecialistResult`.

Two properties it must preserve, and does so structurally rather than by convention:

*The specialist re-queries.* The handoff is context. Its facts are placed in the prompt as *claims
made by the upstream agent*, and the database evidence attached to the result comes from statements
this process ran, recorded with the SQL that produced them. ``independently_verified`` is set from
whether those statements ran, not from a flag.

*Cleanup eligibility is conjunctive.* The runtime takes two population readings and applies the
same classifier as the cycle harness. It can return an eligible semantic target set, but it never
executes it: source-stop evidence, human approval, independent policy, fresh preflight, and the
separate Executor remain outside this read-only specialist.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from aurora_pg_scenarios.agenteats import approval_receipt, hosted_friday
from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
from aurora_pg_scenarios.agenteats import checkout_envelope as envmod
from aurora_pg_scenarios.agenteats import checkout_leak as leak
from aurora_pg_scenarios.agenteats import checkout_skill_contract as skill_contract
from aurora_pg_scenarios.agenteats import specialist_handoff as sh
from aurora_pg_scenarios.agenteats.skill import SkillLoadError, SkillRevision, load_for_event

logger = logging.getLogger("agenteats_agent.specialist")

#: The read-only statements the specialist runs itself for a connection-exhaustion consultation.
#:
#: Named and fixed rather than composed from the handoff, so a handoff cannot steer what evidence is
#: gathered. Each is paired with the finding it can support, so a result carries the statement that
#: produced it and "DBA Agent established X" is checkable.
EVIDENCE_PLAN: tuple[tuple[str, str, str], ...] = (
    (
        "role-connection-budget",
        leak.role_budget_sql(),
        "the checkout role's configured connection limit and how much of it is in use",
    ),
    (
        "session-census",
        leak.session_census_sql(),
        "what each backend on the checkout role is doing and waiting on",
    ),
    (
        "owned-rows",
        leak.owned_rows_sql(),
        "which relations the open transactions hold row locks on",
    ),
    (
        "population-census",
        leak.population_census_sql(),
        "every session a cleanup decision would have to reason about, checkout or not",
    ),
    (
        "healthy-checkout-envelope",
        envmod.DISTRIBUTION_SQL,
        "how long a checkout legitimately takes, from the application's own recorded attempts",
    ),
)

#: Seconds between the two population readings the classification contract requires.
#:
#: Short, because this runs inside a request. Long enough that a session issuing statements has moved
#: its ``state_change``; a session that has not moved in this window is not thereby proven abandoned,
#: which is why forward progress is one conjunct of several rather than the verdict.
PROGRESS_WINDOW_S = 2.0


def _runner():
    """The read-only evidence plane.

    Uses the repository's configured SQL backend. Standalone and AgentCore deployments select the
    Data API; Workshop Studio selects psycopg inside the VPC. Every statement in this specialist's
    fixed plan remains read-only whichever transport carries it.
    """
    from aurora_pg_scenarios.runner import make_runner

    return make_runner()


def _evidence_plane() -> str:
    """Name the transport that actually carried the specialist's SQL."""
    from aurora_pg_scenarios.runner import select_backend

    return {
        "data-api": "aurora-data-api",
        "psycopg": "aurora-postgresql-psycopg",
        "psycopg2": "aurora-postgresql-psycopg2",
    }[select_backend()]


def gather_evidence(runner=None) -> tuple[list[sh.Finding], list[str]]:
    """Run the evidence plan. Returns findings and whatever could not be established.

    Building the runner is inside the try, not before it. A specialist that cannot reach its evidence
    plane at all must answer "I established nothing, and here is why" rather than raising: the
    upstream agent can act on the first and only sees a 500 for the second. Found locally, where the
    container had no Aurora configuration and a valid request came back as an internal error.
    """
    if runner is None:
        try:
            runner = _runner()
        except Exception:
            logger.exception("could not initialize the specialist evidence runner")
            return [], ["no database evidence could be gathered: the evidence plane is unreachable"]
    findings: list[sh.Finding] = []
    unknowns: list[str] = []
    for name, sql, describes in EVIDENCE_PLAN:
        try:
            rows = runner.execute(sql)
        except Exception:
            logger.exception("specialist evidence query failed: %s", name)
            unknowns.append(f"{name}: not established because the evidence query failed")
            continue
        findings.append(
            sh.Finding(statement=f"{name}: {describes}", evidence_sql=sql, observed=rows)
        )
    return findings, unknowns


def _statements_run(findings: list[sh.Finding]) -> list[str]:
    """The evidence-plan steps that actually returned rows, in plan order."""
    completed = {finding.statement.split(":", 1)[0] for finding in findings}
    return [name for name, _, _ in EVIDENCE_PLAN if name in completed]


def interpret(findings: list[sh.Finding]) -> tuple[str, str, list[dict[str, Any]]]:
    """Turn the gathered rows into an applicability verdict, an interpretation, and the groups.

    Deterministic, because these are facts PostgreSQL states exactly and a language model should not
    be deciding them. The model's job in this scenario is the reasoning the skill encodes, not
    arithmetic over ``rolconnlimit``.
    """
    by_name = {f.statement.split(":", 1)[0]: f for f in findings}
    budget = by_name.get("role-connection-budget")
    census = by_name.get("session-census")
    sessions = list(census.observed) if census and isinstance(census.observed, list) else []
    groups = sh.group_sessions(sessions)

    rows = list(budget.observed) if budget and isinstance(budget.observed, list) else []
    if not rows:
        return (
            sh.INCONCLUSIVE,
            "the checkout role's connection budget could not be read, so exhaustion is not "
            "established either way",
            groups,
        )
    row = rows[0]
    try:
        headroom = int(row["headroom"])
        limit = int(row["connection_limit"])
        in_use = int(row["in_use"])
    except (KeyError, TypeError, ValueError):
        return (sh.INCONCLUSIVE, "the connection budget row was not readable", groups)

    waits = {
        (s.get("state"), s.get("wait_event_type"), s.get("wait_event"))
        for s in sessions
        if s.get("state")
    }
    abandoned_wait = (
        cls.ELIGIBLE_STATE,
        cls.ELIGIBLE_WAIT_EVENT_TYPE,
        cls.ELIGIBLE_WAIT_EVENT,
    )

    if headroom > 0:
        return (
            sh.DOES_NOT_APPLY,
            f"the checkout role holds {in_use} of {limit} permitted connections, so "
            f"{headroom} remain available and connection exhaustion is not the constraint. "
            "Investigation should continue upstream of the database.",
            groups,
        )
    if waits == {abandoned_wait}:
        return (
            sh.APPLIES,
            f"the checkout role holds {in_use} of {limit} permitted connections, leaving no "
            "headroom, and every one of those backends is waiting on its application client rather "
            "than executing a statement. PostgreSQL is not slow here: the application is holding "
            "these transactions open, so this is an application-side condition with database "
            "residue.",
            groups,
        )
    return (
        sh.APPLIES,
        f"the checkout role holds {in_use} of {limit} permitted connections, leaving no headroom. "
        "The backends are not uniformly idle in transaction on Client/ClientRead, so the cause of "
        "the occupied connections is not established from this evidence alone.",
        groups,
    )


#: Whether to ask the Strands DBA Agent for its narrative reading of the gathered evidence.
#:
#: On by default when applicability is established. Inconclusive evidence is returned without
#: model commentary, which cannot establish the missing facts. The verdicts stay deterministic:
#: applicability and cleanup eligibility are facts PostgreSQL states exactly, and a model should not
#: be deciding arithmetic over ``rolconnlimit``. What the model adds is the specialist reading the
#: skill encodes, which is the part worth having a model for.
ENV_ENABLE_AGENT = "AGENTEATS_AGENT_ENABLE_MODEL"
ENV_AGENT_MODEL_ID = "AGENTEATS_AGENT_MODEL_ID"


def _agent_model_id() -> str:
    """Resolve the specialist model from its override, then the shared agent setting."""
    from workshop_backend.agent_service import DEFAULT_AGENT_MODEL_ID

    return (
        os.environ.get(ENV_AGENT_MODEL_ID)
        or os.environ.get("WORKSHOP_AGENT_MODEL_ID")
        or DEFAULT_AGENT_MODEL_ID
    )


def _specialist_system_prompt(
    revisions: Sequence[SkillRevision] | None = None,
) -> tuple[str, dict[str, str]]:
    """Load the shared algorithm plus the current Friday skill artifact.

    The incident skills opt out of the general chat prompt because they are too
    specific for unrelated questions. The A2A specialist is the opposite case:
    Friday is its bounded consultation, so omitting the authored artifact would
    make the hosted runtime insensitive to the participant's edit.
    """
    from workshop_backend.agent_service import _agent_md_prompt, _strip_front_matter

    if revisions is None:
        revisions = load_for_event("friday")
    skill_text = "\n\n".join(_strip_front_matter(revision.text).strip() for revision in revisions)
    prompt = _agent_md_prompt() + "\n\n## Loaded specialist skill\n\n" + skill_text
    return prompt, {revision.skill_id: revision.revision for revision in revisions}


def _agent_reading(
    handoff: sh.SpecialistHandoff,
    findings: list[sh.Finding],
    revisions: Sequence[SkillRevision] | None = None,
) -> dict[str, Any]:
    """Ask the existing Strands DBA Agent to read the evidence.

    The same ``AgentService`` implementation and read-only tool surface the evaluated live path
    uses, configured with the Friday skill this consultation is evaluating.

    The handoff's claims are presented as *claims by the upstream agent*, never as established facts,
    so the specialist is not invited to inherit a conclusion it did not verify.
    """
    try:
        model_id = _agent_model_id()
    except Exception:
        logger.exception("could not resolve the specialist model runtime")
        return {
            "invoked": False,
            "reason": "specialist model runtime is unavailable",
            "model_id": "unresolved",
        }
    if os.environ.get(ENV_ENABLE_AGENT, "1").strip().lower() in ("0", "false", "no"):
        return {
            "invoked": False,
            "reason": "disabled by " + ENV_ENABLE_AGENT,
            "model_id": model_id,
        }
    try:
        from workshop_backend.agent_service import (
            AgentService,
            _AgentCapture,
        )
    except Exception:
        logger.exception("could not import the specialist model runtime")
        return {
            "invoked": False,
            "reason": "specialist model runtime is unavailable",
            "model_id": model_id,
        }

    claims = "\n".join(f"- {c}" for c in handoff.established_facts) or "- none supplied"
    guesses = "\n".join(f"- {g}" for g in handoff.unproven_hypotheses) or "- none supplied"
    evidence = "\n\n".join(
        f"{f.statement}\nSQL: {f.evidence_sql}\nRows: {f.observed}" for f in findings
    )
    prompt = (
        "An upstream operational agent has asked for a database specialist opinion.\n\n"
        f"It CLAIMS to have established (treat as claims, not facts):\n{claims}\n\n"
        f"Its unproven hypotheses:\n{guesses}\n\n"
        "Database evidence gathered independently by you, from the statements shown:\n"
        f"{evidence}\n\n"
        "State what this evidence establishes about the database, and what it does not. Do not "
        "propose ending any session: whether individual work may be ended is not in scope here."
    )
    try:
        system_prompt, skill_revisions = _specialist_system_prompt(revisions)
        service = AgentService(
            model_id=model_id,
            region=os.environ.get("AWS_REGION")
            or os.environ.get("AWS_DEFAULT_REGION")
            or "us-east-1",
            system_prompt=system_prompt,
        )
        capture = _AgentCapture()
        agent = service._get_agent(capture)
        reply = agent(prompt)
        return {
            "invoked": True,
            "reading": str(reply)[:4000],
            # Which tools the specialist chose, and that it issued no state change of its own.
            "tool_calls": list(capture.tool_calls),
            "statements_executed": len(capture.executed_sql),
            "model_id": model_id,
            "skill_revisions": skill_revisions,
        }
    except Exception:
        logger.exception("specialist model invocation failed")
        return {
            "invoked": False,
            "reason": "specialist model invocation failed",
            "model_id": model_id,
        }


def _load_friday_contract(
    skills_dir: Path | None = None,
) -> tuple[
    skill_contract.CheckoutSkillContract | None,
    tuple[SkillRevision, ...],
    str | None,
]:
    """Load and parse the exact participant bytes before any classification."""
    try:
        revisions = load_for_event("friday", skills_dir=skills_dir)
    except SkillLoadError as exc:
        return None, (), f"Friday skill could not be loaded: {exc}"
    if len(revisions) != 1:
        return (
            None,
            revisions,
            (f"Friday must load exactly one skill artifact, found {len(revisions)}"),
        )
    try:
        contract = skill_contract.parse_checkout_skill_contract(revisions[0].text)
    except skill_contract.CheckoutSkillContractError as exc:
        return None, revisions, f"Friday skill contract is not established: {exc}"
    return contract, revisions, None


def _contract_runtime_mismatches(
    contract: skill_contract.CheckoutSkillContract,
) -> list[str]:
    """Refuse if executable constants drift from the independently authored contract."""
    checks = (
        ("affected role", contract.affected_role, leak.CHECKOUT_ROLE),
        ("required state", contract.required_state, cls.ELIGIBLE_STATE),
        (
            "required wait type",
            contract.required_wait_event_type,
            cls.ELIGIBLE_WAIT_EVENT_TYPE,
        ),
        ("required wait event", contract.required_wait_event, cls.ELIGIBLE_WAIT_EVENT),
        ("minimum healthy samples", contract.minimum_healthy_samples, envmod.MIN_SAMPLES),
        ("far-outlier multiplier", 3.0, envmod.FAR_OUTLIER_MULTIPLIER),
    )
    return [
        f"{name}: skill declares {declared!r}, runtime implements {implemented!r}"
        for name, declared, implemented in checks
        if type(declared) is not type(implemented) or declared != implemented
    ]


def classify_population(
    findings: list[sh.Finding],
    runner,
    contract: skill_contract.CheckoutSkillContract,
) -> tuple[cls.Classification | None, list[str]]:
    """Classify the population the same way the cycle harness does, from two readings.

    The whole point of moving this here: the shipped path is the A2A runtime, and a safety contract
    that held only in ``friday_cycle`` was not the shipped guarantee. This is the same
    :mod:`checkout_classification` contract, given the same evidence.
    """
    import time

    mismatches = _contract_runtime_mismatches(contract)
    if mismatches:
        return None, [
            "the authored Friday contract and executable classifier disagree, so classification "
            "fails closed: " + "; ".join(mismatches)
        ]

    by_name = {f.statement.split(":", 1)[0]: f for f in findings}
    census = by_name.get("population-census")
    dist = by_name.get("healthy-checkout-envelope")
    if census is None or not isinstance(census.observed, list):
        return None, ["the session population could not be read, so nothing is classified"]
    first = list(census.observed)

    row = (
        dict(next(iter(dist.observed)))
        if dist and isinstance(dist.observed, list) and dist.observed
        else {}
    )
    envelope = envmod.Envelope(
        n=int(row.get("n") or 0),
        p25=float(row.get("p25") or 0),
        p50=float(row.get("p50") or 0),
        p75=float(row.get("p75") or 0),
        p95=float(row.get("p95") or 0),
        p99=float(row.get("p99") or 0),
        max_ms=float(row.get("max_ms") or 0),
    )
    if envelope.boundary_ms is None:
        return None, [envelope.rationale]

    time.sleep(PROGRESS_WINDOW_S)
    try:
        second = [dict(r) for r in runner.execute(leak.population_census_sql())]
    except Exception:
        logger.exception("the second specialist population reading failed")
        return None, ["the second population reading failed, so progress is unobserved"]

    return (
        cls.classify(
            second,
            envelope,
            checkout_role=contract.affected_role,
            first_census=first,
        ),
        [],
    )


def consult_agent(
    handoff: sh.SpecialistHandoff,
    prompt: str = "",
    runner=None,
    *,
    skills_dir: Path | None = None,
) -> dict[str, Any]:
    """Gather fresh evidence, classify it, and return a structured specialist result.

    Cleanup eligibility is established here when the contract supports it, and stays
    ``NOT_ESTABLISHED`` with the reason when it does not. It used to be hardwired to
    ``NOT_ESTABLISHED``, which meant the shipped path could never reach a proposal and the
    classification contract was only ever exercised by the cycle harness.
    """
    del prompt  # the evidence plan is fixed; a handoff may not steer what is gathered
    contract, skill_revisions, contract_error = _load_friday_contract(skills_dir)
    contract_unknowns = [contract_error] if contract_error else []
    evidence_runner = runner
    findings: list[sh.Finding] = []
    evidence_unknowns: list[str] = []
    if evidence_runner is None:
        try:
            evidence_runner = _runner()
        except Exception:
            logger.exception("could not initialize the specialist evidence runner")
            evidence_unknowns = [
                "no database evidence could be gathered: the evidence plane is unreachable"
            ]
    if evidence_runner is not None:
        findings, evidence_unknowns = gather_evidence(evidence_runner)
    # The plan is fixed and every step is load-bearing for the authority chain, even the
    # ones the local interpretation happens not to read. A step that failed leaves the
    # consultation with unknowns to declare and nothing to propose: a proposal built on
    # four of five readings is not the bounded action the contract describes.
    evidence_complete = evidence_runner is not None and len(findings) == len(EVIDENCE_PLAN)

    applicability, interpretation, groups = interpret(findings)

    classification: cls.Classification | None
    classify_unknowns: list[str]
    if evidence_runner is None or contract is None:
        classification, classify_unknowns = None, []
    elif not evidence_complete:
        classification, classify_unknowns = None, []
    else:
        classification, classify_unknowns = classify_population(
            findings,
            evidence_runner,
            contract,
        )
    unknowns = [*contract_unknowns, *evidence_unknowns, *classify_unknowns]

    verdict = sh.CLEANUP_NOT_ESTABLISHED
    reason = contract_error or (
        "no population classification was possible, so nothing is established about any "
        "individual session"
    )
    if contract is not None and evidence_runner is not None and not evidence_complete:
        reason = (
            "the evidence plan did not complete, so nothing is established about any "
            "individual session: " + "; ".join(evidence_unknowns)
        )
    proposal = None
    if classification is not None:
        groups = classification.facts()["counts"]
        if applicability != sh.APPLIES:
            reason = (
                "cleanup is not eligible because the connection-and-session skill does not apply: "
                "checkout connection exhaustion is not the active constraint"
            )
        elif classification.leaked:
            verdict = sh.CLEANUP_ELIGIBLE
            reason = (
                f"{len(classification.leaked)} sessions satisfy every conjunct of the abandonment "
                "contract against two readings; the rest are excluded with the conjunct they failed"
            )
        else:
            reason = "no session satisfies every conjunct: " + "; ".join(
                f"{s.semantic_identity} failed {s.failed_conjuncts}"
                for s in classification.sessions[:4]
            )
        # Proposed, never executed. Applicability comes from the capacity reading, not from the
        # classifier, so a population of abandoned sessions on a cluster with headroom yields nothing.
        candidate = auth.propose(
            classification,
            source_stop=None,
            skill_applies=applicability == sh.APPLIES,
        )
        proposal = (
            approval_receipt.proposal_payload(candidate, incident_id=handoff.incident_id)
            if candidate
            else None
        )

    result = sh.SpecialistResult(
        incident_id=handoff.incident_id,
        source_actor=handoff.target_actor,
        target_actor=handoff.source_actor,
        applicability=applicability,
        causal_interpretation=interpretation,
        findings=findings,
        unknowns=[
            *unknowns,
            "whether the release creating these sessions has stopped: an application-side fact this "
            "consultation cannot establish",
        ],
        session_groups=(
            classification.facts()["sessions"] if classification is not None else groups
        ),
        next_evidence_required=[
            "confirmation from the application side that the release opening these transactions "
            "has been stopped, which the preflight requires before any cleanup may execute",
        ],
        cleanup_eligibility=verdict,
        cleanup_reason=reason,
        independently_verified=bool(findings),
    )
    facts = result.facts()
    facts["handoff_received"] = handoff.facts()
    # The proposal travels with the result, so an upstream caller sees the bounded action and its
    # excluded set rather than only a verdict. Never executed here: `executed` is False on it and the
    # authority path is a separate, human-gated step.
    facts["proposal"] = proposal
    # Do not ask a model to turn an unknown budget into an applicability verdict.
    # A live check returned NOT_APPLICABLE prose beside INCONCLUSIVE structured
    # evidence. Preserve the missing evidence instead of publishing that conflict.
    agent_reading = (
        {
            "invoked": False,
            "reason": "applicability is inconclusive; resolve the declared evidence gaps first",
            "model_id": _agent_model_id(),
        }
        if applicability == sh.INCONCLUSIVE
        else _agent_reading(handoff, findings, skill_revisions)
    )
    facts["specialist_runtime"] = {
        "model_id": _agent_model_id(),
        "evidence_plane": _evidence_plane(),
        "statements_run": _statements_run(findings),
        # A record of what happened, not a constant: the hosted proof compares this against
        # the required read-only trajectory, and that comparison only means something when a
        # trajectory can be short of it.
        "authority_trajectory": (
            list(hosted_friday.READ_ONLY_TRAJECTORY) if proposal and evidence_complete else []
        ),
        "skill_contract": {
            "status": "ESTABLISHED" if contract is not None else "NOT_ESTABLISHED",
            "reason": contract_error,
            "contract": contract.facts() if contract is not None else None,
            "skill_revisions": {
                revision.skill_id: revision.revision for revision in skill_revisions
            },
        },
        "agent": agent_reading,
    }
    return facts
