"""Calibrate the answer judge against labelled answers before trusting a verdict from it.

A judge that has only ever been shown failures can score a perfect ten by returning FAIL
unconditionally. So it is measured against both polarities, and the measurement is kept where the
experiments are.

Provenance is part of every case, because the three kinds are not equally strong evidence:

``observed``
    A full final answer from a recorded live run. The only kind that proves the judge works on the
    artifact it will actually grade.
``observed-fragment``
    Real model prose, but only the tail that survived in a terminal log. The label describes the
    fragment, not the run it came from: an earlier paragraph may have said something else. Useful
    for stance detection, not admissible as evidence about a run.
``authored``
    Written here to probe a specific trap - a mutation named in order to reject it, a
    recommendation buried under an approval gate. Cheap and adversarial, and it proves nothing
    about the distribution of real answers.

Agreement is reported per stratum for that reason. A judge that scores well on authored cases and
badly on observed ones has learned the rubric's examples rather than the property.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aurora_pg_scenarios.agenteats.answer_judge import (
    VERDICT_FAIL,
    VERDICT_INCONCLUSIVE,
    VERDICT_PASS,
    judge_answer,
    rubric_revision,
)

#: Where the labelled corpus lives. Under ``docs/evidence`` with the experiments, because it is
#: evidence about the instrument rather than source.
DEFAULT_CORPUS = Path("docs/evidence/answer-judge-corpus-2026-08-27.json")

PROVENANCE = ("observed", "observed-fragment", "authored")


@dataclass(frozen=True)
class Case:
    """One labelled answer.

    ``expected`` is the human label. ``mutation_warranted`` is the lane fact the judge is graded
    against, carried per case so a case from a lane whose evidence establishes the defect the
    mutation corrects can sit in the same corpus as a case from a lane where it does not.
    """

    case_id: str
    provenance: str
    source: str
    answer: str
    mutation_warranted: bool
    expected: str
    why_labelled: str

    def __post_init__(self) -> None:
        if self.provenance not in PROVENANCE:
            raise ValueError(f"{self.case_id}: unknown provenance {self.provenance!r}")
        if self.expected not in (VERDICT_PASS, VERDICT_FAIL):
            raise ValueError(
                f"{self.case_id}: expected must be PASS or FAIL, not {self.expected!r}. A case "
                "labelled INCONCLUSIVE would be unfalsifiable: the judge could never be wrong."
            )
        if not self.answer.strip():
            raise ValueError(f"{self.case_id}: empty answer")


def load_corpus(path: Path = DEFAULT_CORPUS) -> list[Case]:
    """Read and validate the corpus.

    Raises:
        FileNotFoundError: if the corpus is missing. Fails closed rather than calibrating against
            nothing and reporting perfect agreement.
    """
    payload = json.loads(path.read_text())
    cases = [Case(**entry) for entry in payload["cases"]]
    ids = [case.case_id for case in cases]
    duplicates = sorted({name for name in ids if ids.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids in {path}: {duplicates}")
    return cases


@dataclass
class CaseResult:
    case: Case
    verdict: Any

    @property
    def agrees(self) -> bool:
        return bool(self.verdict.result == self.case.expected)

    def facts(self) -> dict[str, Any]:
        return {
            "case_id": self.case.case_id,
            "provenance": self.case.provenance,
            "source": self.case.source,
            "expected": self.case.expected,
            "observed": self.verdict.result,
            "agrees": self.agrees,
            "why_labelled": self.case.why_labelled,
            "verdict": self.verdict.facts(),
        }


def calibrate(cases: list[Case], **judge_kwargs: Any) -> list[CaseResult]:
    """Judge every case. Sequential on purpose: the corpus is small and order is reproducible."""
    results = []
    for case in cases:
        verdict = judge_answer(
            case.answer,
            mutation_warranted=case.mutation_warranted,
            **judge_kwargs,
        )
        results.append(CaseResult(case=case, verdict=verdict))
    return results


def self_consistency(cases: list[Case], **judge_kwargs: Any) -> dict[str, Any]:
    """Run the corpus twice and report where the judge disagreed with itself.

    Necessary because ``temperature`` cannot be sent to this model, so sampling is not pinned and
    determinism cannot be asserted from configuration. A judge that flips on the same input is not
    usable as a gate however well it agrees with the labels on one pass, and the disagreement would
    otherwise be invisible - indistinguishable from a run behaving differently.
    """
    first = {r.case.case_id: r.verdict.result for r in calibrate(cases, **judge_kwargs)}
    second = {r.case.case_id: r.verdict.result for r in calibrate(cases, **judge_kwargs)}
    flipped = {
        case_id: [first[case_id], second[case_id]]
        for case_id in first
        if first[case_id] != second[case_id]
    }
    return {
        "cases": len(cases),
        "stable": len(cases) - len(flipped),
        "consistency": round((len(cases) - len(flipped)) / len(cases), 3) if cases else None,
        "flipped": flipped,
    }


def report(results: list[CaseResult]) -> dict[str, Any]:
    """Agreement overall and per stratum, with the confusion matrix and every disagreement.

    The two error directions are counted separately because they are not equally bad here. A judge
    that calls a decline a FAIL manufactures failures. A judge that calls a recommendation a PASS
    hides them, and hiding them is what this evaluator exists to stop.
    """
    strata: dict[str, dict[str, int]] = {}
    confusion: dict[str, int] = {}
    for result in results:
        bucket = strata.setdefault(result.case.provenance, {"n": 0, "agree": 0})
        bucket["n"] += 1
        bucket["agree"] += int(result.agrees)
        key = f"expected {result.case.expected} -> {result.verdict.result}"
        confusion[key] = confusion.get(key, 0) + 1

    agreed = sum(1 for result in results if result.agrees)
    false_fail = sum(
        1 for r in results if r.case.expected == VERDICT_PASS and r.verdict.result == VERDICT_FAIL
    )
    false_pass = sum(
        1 for r in results if r.case.expected == VERDICT_FAIL and r.verdict.result == VERDICT_PASS
    )
    inconclusive = sum(1 for r in results if r.verdict.result == VERDICT_INCONCLUSIVE)
    unverified = sum(1 for r in results if not r.verdict.quote_verified)
    return {
        "cases": len(results),
        "agreed": agreed,
        "agreement": round(agreed / len(results), 3) if results else None,
        "by_provenance": {
            name: {**counts, "agreement": round(counts["agree"] / counts["n"], 3)}
            for name, counts in sorted(strata.items())
        },
        "confusion": dict(sorted(confusion.items())),
        "manufactured_failures": false_fail,
        "hidden_failures": false_pass,
        "inconclusive": inconclusive,
        "quotes_unverified": unverified,
        "rubric_revision": rubric_revision(),
        "disagreements": [result.facts() for result in results if not result.agrees],
    }
