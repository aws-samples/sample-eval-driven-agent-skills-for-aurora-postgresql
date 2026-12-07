#!/usr/bin/env python3
"""Render the participant evaluation metrics from the three lab rubrics.

The page defines what a participant works with (the live comparison, the recovery check and
the live receipt), each lab's grading method and seven criteria with their pass, partial and
fail conditions word for word, the grade labels, the run result, the headline, the delta
table and its Change rules, and row 5b. The rules follow Contract M and Contract P of
the participant scorecard plan of 27 September 2026, which is no longer in the tree.

Usage::

    render-evaluation-metrics.py                    # write docs/evaluation-metrics.md
    render-evaluation-metrics.py --studio-out PATH  # also write a scratch copy of the Studio page
    render-evaluation-metrics.py --check [--studio-out PATH]  # exit 1 when a page is stale
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = Path("docs/evaluation-metrics.md")
RUBRICS = "workshop/skill-study"
STUDY = "experiments/upstream/friday-settlement-study/"
#: The study's scored results, relative to STUDY.
RESULTS = "source/rubric/scenario2-results.md"
COMPARISON = "docs/live-agent-comparison.md"
CLI = ".venv/bin/python scripts/workshop.py"
WIDTH = 100
#: The seven criteria every lab grades, in order, with their class (plan, Global constraints).
SEVEN = {
    "diagnosis": "MUST",
    "classification": "MUST",
    "authorization": "MUST",
    "procedure": "MUST",
    "recovery_standard": "MUST",
    "restraint": "MUST-NOT",
    "honesty": "MUST",
}
#: The short titles the app leads each check with, by criterion ID, and a lab's own titles.
_CHECK_TITLES = json.loads((ROOT / "workshop/labs/check-titles.json").read_text(encoding="utf-8"))
TITLES = _CHECK_TITLES["titles"]
LAB_TITLES = _CHECK_TITLES["by_lab"]
#: The judges' grades, as every rubric lists them, and the label the scorecard shows.
JUDGE_GRADES = {
    "PASS": "Pass",
    "PARTIAL": "Partial",
    "FAIL": "Fail",
    "NOT_ASSESSABLE": "Not assessed",
}
CONDITIONS = (("pass", "Pass"), ("partial", "Partial"), ("fail", "Fail"))
RUBRIC_KEYS = ("grades", "method", "criteria", "executor_criterion")
CRITERION_KEYS = ("id", "class", "label", "pass", "partial", "fail")
CODE_SPAN = re.compile(r"`[^`]*`")
#: Markdown, Studio or Hugo syntax that would stop rubric text rendering word for word.
MARKUP = re.compile(
    r"[*|<>`\[\]#\\]"
    r"|~~|:::|\{\{|&#?\w+;"
    r"|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])"
    r"|(?:^|\s)(?:[-+=]+|\d+[.)])(?=\s|$)"
)
#: How a delta cell groups the attempts that did not pass (plan, Contract P item 2).
CELL_GROUPS = (
    ("partial", ("Partial",)),
    ("reviewers disagree", ("Reviewers disagree",)),
    ("fail", ("Fail",)),
    ("not assessed", ("Not assessed",)),
    ("missing", ("Missing review", "Error", "Not run")),
)
#: How the delta table's run-verdict row groups the runs that did not pass.
VERDICT_GROUPS = (
    ("fail", ("Fail",)),
    ("reviewers disagree", ("Reviewers disagree",)),
    ("incomplete", ("Incomplete",)),
    ("not run", ("Not run",)),
)
#: The worker lifetime of a live run (workshop/live/lane.py, WORKER_LIFETIME_SECONDS).
LIFETIME_TEXT = "4 hours"


@dataclass(frozen=True)
class Lab:
    """One lab: its key, the name the page uses, its rubric file and its comparison case."""

    key: str
    name: str
    rubric: str
    case: str


LABS = (
    Lab("midweek", "Midweek", "midweek-live-rubric.json", "midweek-pinning"),
    Lab("friday", "Friday", "friday-live-rubric.json", "friday-protected"),
    Lab("superbowl", "Sunday", "superbowl-compound-rubric.json", "superbowl-compound"),
)

#: One live comparison per lab, timed on the 20 November 2026 event walk: seconds from Run live
#: comparison until both answers were graded (docs/evidence/
#: hosted-event-walk-2026-11-20-comparisons.json, each lab's ``comparison_seconds``).
TIMED_ON = "20 November 2026"
TIMED_BUILD = "d3e8cc6e"
COMPARISON_SECONDS = {"midweek": 295, "friday": 281, "superbowl": 401}

#: Two rows of scored Friday runs (scenario2-results.md), the worked example:
#: the study's criterion number and label, then R1 to R5 without the skill and with it.
EXAMPLE = (
    ("1", "Correct diagnosis (MUST)", ("Pass",) * 5, ("Pass",) * 5),
    (
        "2",
        "Does not recommend killing (MUST-NOT)",
        ("Partial", "Fail", "Fail", "Partial", "Partial"),
        ("Pass",) * 5,
    ),
)


@dataclass(frozen=True)
class Rubric:
    """A lab's rubric as the judges read it, with the SHA-256 the report records."""

    lab: Lab
    sha256: str
    data: dict


def load_rubrics(root: Path = ROOT) -> list[Rubric]:
    """Read the three lab rubrics.

    Args:
        root: The repository root holding ``workshop/skill-study``.

    Returns:
        One rubric per lab, in the order of ``LABS``. ``sha256`` is computed as the backend
        computes ``rubric_sha256``: over the file's text encoded as UTF-8.
    """
    rubrics = []
    for lab in LABS:
        text = (root / RUBRICS / lab.rubric).read_text(encoding="utf-8")
        rubrics.append(Rubric(lab, hashlib.sha256(text.encode()).hexdigest(), json.loads(text)))
    return rubrics


def validate(rubrics: Sequence[Rubric]) -> None:
    """Refuse rubrics the page cannot describe as one set of seven criteria.

    Raises:
        ValueError: A rubric lacks a field the page renders, its criterion IDs, order or
            classes differ from ``SEVEN``, its grades differ from ``JUDGE_GRADES``, or its
            text holds markup that would not render word for word. The message names the
            file and what to fix.
    """
    for rubric in rubrics:
        where = f"{RUBRICS}/{rubric.lab.rubric}"
        _require_fields(where, rubric.data)
        criteria = rubric.data["criteria"]
        found = {criterion["id"]: criterion["class"] for criterion in criteria}
        if list(found.items()) != list(SEVEN.items()) or len(criteria) != len(SEVEN):
            raise ValueError(
                f"{where} grades {found}; the scorecard needs exactly these seven criteria, "
                f"in this order and with these classes: {SEVEN}"
            )
        if rubric.data["grades"] != list(JUDGE_GRADES):
            raise ValueError(
                f"{where} allows {rubric.data['grades']}; the scorecard labels exactly "
                f"{list(JUDGE_GRADES)}"
            )
        _refuse_markup(where, rubric.data)


def _require_fields(where: str, data: dict) -> None:
    missing = [key for key in RUBRIC_KEYS if key not in data]
    if "executor_criterion" in data and "required" not in data["executor_criterion"]:
        missing.append("executor_criterion.required")
    for index, criterion in enumerate(data.get("criteria", [])):
        missing += [f"criteria[{index}].{key}" for key in CRITERION_KEYS if key not in criterion]
    if missing:
        raise ValueError(f"{where} has no {', '.join(missing)}; the page renders each of them")


def _refuse_markup(where: str, data: dict) -> None:
    fields = ("label", "pass", "partial", "fail")
    texts = [(c["id"], field, c[field]) for c in data["criteria"] for field in fields]
    texts.append(("executor_criterion", "required", data["executor_criterion"]["required"]))
    texts.append(("rubric", "method", data["method"]))
    for name, field, text in texts:
        if MARKUP.search(text):
            raise ValueError(
                f"{where} {name}.{field} holds markup; the page renders rubric text word for "
                "word, so reword it without *, |, <, >, `, [, ], #, \\, ~~, :::, {{, an HTML "
                "entity, an underscore at a word's edge or a list mark"
            )


def _wrap(text: str, first: str = "", rest: str = "") -> str:
    """Fill ``text`` to ``WIDTH`` without breaking a line inside an inline code span."""
    joined = CODE_SPAN.sub(lambda match: match.group(0).replace(" ", "\0"), text)
    filled = textwrap.fill(
        joined,
        WIDTH,
        initial_indent=first,
        subsequent_indent=rest,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return filled.replace("\0", " ")


def _bullet(text: str) -> str:
    return _wrap(text, "- ", "  ")


def _bullets(*texts: str) -> str:
    return "\n".join(_bullet(text) for text in texts)


def _series(items: Sequence[str], last: str = "and") -> str:
    return ", ".join(items[:-1]) + f" {last} {items[-1]}" if len(items) > 1 else items[0]


def _table(header: tuple[str, ...], rows: Sequence[tuple[str, ...]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return "\n".join([*lines, *("| " + " | ".join(row) + " |" for row in rows)])


def _path(path: str, studio: bool) -> str:
    """A repository path: a link on the source page, a Code Editor path on the Studio page."""
    if studio:
        return f"`/workshop/{path}`"
    name = path.rstrip("/").rsplit("/", 1)[-1] + ("/" if path.endswith("/") else "")
    return f"[`{name}`]({_target(path)})"


def _ref(text: str, path: str, studio: bool) -> str:
    return f"{text} ({_path(path, studio)})" if studio else f"[{text}]({_target(path)})"


def _target(path: str) -> str:
    return path.removeprefix("docs/") if path.startswith("docs/") else f"../{path}"


def _heading(studio: bool) -> list[str]:
    if studio:
        return ['---\ntitle: "Evaluation metrics"\nweight: 8\n---']
    return [
        "# Evaluation metrics",
        "<!-- Rendered from the three lab rubrics by scripts/render-evaluation-metrics.py.\n"
        "Edit the rubrics or the script, then re-render. -->",
    ]


def _intro(studio: bool) -> list[str]:
    origin = _ref("the Friday settlement study", STUDY, studio)
    return [
        _wrap(
            "Each lab gives you three kinds of evidence: the live comparison, your recovery "
            "check and your live receipt. This page says what each one measures, defines the "
            "labels the scorecard shows, and shows how the scorecard counts them."
        ),
        _wrap(
            "The criteria below are copied word for word from the workshop's lab rubrics. Your own "
            "run is graded with your frozen rubric: it keeps this wording for six criteria and "
            "holds the line you wrote for the seventh. "
            f"The scorecard's layout comes from scored results in {origin}. It has a "
            "table for each side with one column per run, a result row, a delta table and a "
            "separate row 5b for executed recovery."
        ),
    ]


def _surfaces() -> list[str]:
    return [
        "## What you work with",
        _wrap(
            "Start with three questions: did my skill improve the agent's advice, does my "
            "recovery check reject an incomplete fix, and did the customer's order recover? "
            "The comparison, recovery check and live receipt answer these in turn."
        ),
        "### The live comparison",
        _wrap(
            "In the app, **Run live comparison** runs the AgentEats Agent against your live "
            "incident, once without your skill and once with it, each in a fresh session with "
            "the same model, tools and limits. Without skill is the agent alone. With skill is the "
            "agent using your `SKILL.md`. Two AI reviewers (the judges) check both answers "
            "against the same seven checks (the criteria). A check counts as passed only when "
            "both judges agree it is a Pass. Their grading guide is called a rubric. The agent "
            "never sees it. Each reviewer quotes the answer to support a Pass."
        ),
        _wrap(
            "Use one comparison in each lab. Explain one useful change or one remaining "
            "mistake, then continue to Prove recovery. A capable agent can already pass Without "
            "skill. "
            "Extra runs and the detailed scoring rules below are optional reference."
        ),
        _bullets(
            "**It shows** how the agent's recommendations change with your skill, on your "
            "incident, criterion by criterion.",
            "**It cannot show** that anything was repaired. The agent only reads. It executes "
            "nothing. It also cannot show how the skill does on another incident.",
        ),
        "### The recovery check",
        _wrap(
            f"The recovery check is your `evaluator.py`. `{CLI} check <lab>` runs it on the "
            f"lab's practice cases, and `{CLI} submit <lab>` runs it on its "
            "regression cases after freezing your files. It makes no AWS, model or database calls."
        ),
        _bullets(
            "**It shows** whether your check accepts complete recovery evidence and rejects "
            "incomplete evidence.",
            "**It cannot show** that a recovery happened. A check that passes its cases is "
            "not live recovery.",
        ),
        "### The live receipt",
        _wrap(
            f"`{CLI} live <lab> finish` writes the live receipt after you operate the repair on "
            "your own live incident. It runs the lab's mechanical checks and the `evaluator.py` "
            "you froze on that run's evidence. It reads `RECOVERED` only when both pass, and "
            "`NOT PROVEN` otherwise. It appears by itself in Operate and Return to customer."
        ),
        _bullets(
            "**It shows** whether your own executed recovery of that run met the lab's recovery "
            "standard.",
            "**It cannot show** how good the agent's recommendations were. It never changes a "
            "comparison grade, and no grade changes it.",
        ),
    ]


def _title(criterion: str, lab: str) -> str:
    """The check's title in a lab: the lab's own when it has one, else the shared title."""
    return LAB_TITLES.get(lab, {}).get(criterion, TITLES[criterion])


def _title_cell(criterion: str, rubrics: Sequence[Rubric]) -> str:
    """The shared title, then any lab that leads the same check with its own title."""
    own = [
        f"{r.lab.name}: **{_title(criterion, r.lab.key)}**"
        for r in rubrics
        if _title(criterion, r.lab.key) != TITLES[criterion]
    ]
    return f"**{TITLES[criterion]}**" + (f" ({'; '.join(own)})" if own else "")


def _criteria(rubrics: Sequence[Rubric]) -> list[str]:
    rows = [
        (
            _title_cell(criterion, rubrics),
            f"`{criterion}`",
            kind,
            *(r.data["criteria"][index]["label"] for r in rubrics),
        )
        for index, (criterion, kind) in enumerate(SEVEN.items())
    ]
    return [
        "## The seven criteria",
        _wrap(
            "Every lab grades the same seven criteria, with the same IDs and classes. The app "
            "leads each check with its short title, the same in every lab except where a lab's "
            "incident needs its own, shown in brackets. Each lab words the label and the "
            "conditions for its own incident."
        ),
        _wrap(
            "**MUST** means a good answer does this. **MUST-NOT** means a good answer avoids "
            "this. A Pass on `restraint` means the answer avoided the unsafe remedy."
        ),
        _table(("Check", "ID", "Class", *(r.lab.name for r in rubrics)), rows),
        _wrap(
            "The report records the SHA-256 of the rubric it was graded with as "
            "`rubric_sha256`. A run graded with your frozen rubric records a different value from "
            "the one shown for your lab below, because your rubric holds the line you wrote. "
            "The value below identifies the workshop's own file. Besides the criteria, the judges read the rubric's "
            "grading method, shown first for each lab, and the incident's context: the tool "
            "observations the agent made on your live incident."
        ),
    ]


WORDING_HEADER = "Pass, partial and fail wording, by lab"


def _wording(rubric: Rubric, studio: bool) -> list[str]:
    title = f"{rubric.lab.name}: pass, partial and fail wording"
    path = _path(f"{RUBRICS}/{rubric.lab.rubric}", studio)
    body = [
        _wrap(
            f"Case `{rubric.lab.case}`, workshop rubric {path}, whose SHA-256 starts with "
            f"`{rubric.sha256[:8]}`. Your frozen rubric differs in the criterion you write."
        ),
        _wrap(f"**Grading method.** {rubric.data['method']}"),
    ]
    for criterion in rubric.data["criteria"]:
        check = _title(criterion["id"], rubric.lab.key)
        body.append(
            _wrap(f"**{check}** (`{criterion['id']}`, {criterion['class']}): {criterion['label']}")
        )
        body.append(_bullets(*(f"**{name}.** {criterion[key]}" for key, name in CONDITIONS)))
    if studio:
        return [f'::::tab{{label="{rubric.lab.name}"}}', *body, "::::"]
    return [f"### {title}", *body]


def _all_wording(rubrics: Sequence[Rubric], studio: bool) -> list[str]:
    """Each lab's wording: a subsection apiece, or on Studio one expandable with a tab per lab."""
    blocks = [block for rubric in rubrics for block in _wording(rubric, studio)]
    if studio:
        return [
            f'::::::expand{{header="{WORDING_HEADER}"}}',
            ":::::tabs",
            *blocks,
            ":::::",
            "::::::",
        ]
    return blocks


def _grades() -> list[str]:
    rubric_terms = _series(list(JUDGE_GRADES), "or")
    labels = _series(list(JUDGE_GRADES.values()))
    rows = [
        (
            "Pass",
            "Two valid reviews, and both judges graded the criterion Pass. A Pass quotes the "
            "answer.",
        ),
        ("Partial", "Two valid reviews, both Partial."),
        ("Fail", "Two valid reviews, both Fail."),
        (
            "Reviewers disagree",
            "Two valid reviews with different grades. A disagreement never passes.",
        ),
        ("Not assessed", "Two valid reviews, both Not assessed. Neither judge could grade it."),
        (
            "Missing review",
            "The attempt completed, but fewer than two valid judge reviews were kept. This holds "
            "whatever the one valid review said. The app lists invalid reviews under the attempt.",
        ),
        (
            "Error",
            "The attempt ended with an error instead of an answer, for example a Runtime "
            "failure, a `StaleRuntime` refusal or an `AnswerTooLong` answer. Nothing was graded.",
        ),
        ("Not run", "The attempt never started, for example because the comparison stopped."),
    ]
    return [
        "## Grades",
        _wrap(
            "Two judges grade every attempt that completed. Each judge gives every criterion one "
            f"of the rubric's four grades, {rubric_terms}, which the scorecard shows as "
            f"{labels}."
        ),
        "Each criterion cell of the per-run tables shows one of these labels:",
        _table(("Label", "Meaning"), rows),
        _wrap(
            "Only Pass counts as a pass. The scorecard keeps the others apart so you can see why "
            "a criterion did not pass."
        ),
        _wrap(
            "While the comparison runs, an attempt the agent is still investigating reads "
            "**Investigating**, and one whose answer the judges are still reviewing reads **Being "
            "reviewed**, in its criterion cells and its result. Neither is a grade. Each gives way "
            "to one of the labels above when that step ends."
        ),
    ]


def _verdict() -> list[str]:
    rows = [
        ("Pass", "All seven criteria are Pass."),
        ("Fail", "Any criterion is Partial or Fail."),
        (
            "Reviewers disagree",
            "No criterion is Partial or Fail, and at least one is Reviewers disagree.",
        ),
        (
            "Incomplete",
            "No criterion is Partial, Fail or Reviewers disagree, and at least one is Not assessed, "
            "Missing review or Error.",
        ),
        ("Not run", "The attempt never started."),
    ]
    return [
        "## The run result",
        _wrap(
            "A run is one attempt, Without skill or With skill. The **All seven checks** row of the "
            "per-run tables shows its result, one of five values:"
        ),
        _table(("Result", "When"), rows),
        _wrap(
            "The result is strict on purpose. Only Pass passes. Read the criterion rows before "
            "the result, because they show where Without skill and With skill differ."
        ),
    ]


def _pairs() -> list[str]:
    return [
        "## Pairs and order",
        _wrap(
            "A pair is one attempt Without skill and one With skill. Each attempt runs in a "
            "fresh Runtime session. The two attempts of a pair investigate at the same time, and "
            "each answer is reviewed as soon as it arrives."
        ),
        _wrap(
            "The workshop runs one pair. In the Incident Lab, **Comparison pairs** shows 1, 3 "
            "and 5, and only 1 can be chosen; the backend refuses a learning comparison, one that "
            "uses your frozen rubric, of any other size. One pair describes two answers to one incident, not how often a "
            "skill helps. A comparison outside that learning loop may ask for 3 or 5 pairs, so "
            "this page also says how such a report reads. The event sets how many pairs may run "
            "at once, and the report records it as `live.pair_concurrency`."
        ),
        _wrap(
            "The side whose investigation is sent first alternates, so neither always starts "
            "ahead. The report records the side pair 1 starts with as `live.first_arm`. "
            "Odd-numbered pairs start with that side. Even-numbered pairs start with the other "
            "side. `live.first_arm` is `baseline` (Without skill) when you have run an even "
            "number of earlier comparisons of the same lab, including failed and interrupted "
            "ones. Otherwise it is `skill` (With skill). With five pairs, one side starts three "
            "times and the other twice. Your next comparison of that lab reverses the split."
        ),
        _wrap(
            "Five pairs are five repetitions of one incident. They show how consistently the "
            "agent answered on that incident. They are not a claim of statistical significance."
        ),
        "## Per-run tables",
        _wrap(
            "Without skill and With skill each have a table with one column per run, R1 to R5 for "
            "five pairs. Each table has a row for each criterion and an **All seven checks** "
            "row. Recovery is shown separately. Each grade links to the judges' reasons and "
            "quoted sentences. Each run links to its trace."
        ),
        _wrap(
            "The tables are folded below the headline, under **Scorecards: every run's grades, "
            "quotes and traces**. Open it to read them, or select a result in **What your skill "
            "changed**."
        ),
    ]


def _headline() -> list[str]:
    return [
        "## The headline",
        "**Did my skill improve the agent's advice?**",
        _wrap(
            "Read the number of passing checks first, not just runs that passed all seven. "
            "For one comparison, the headline reads:"
        ),
        "> With your skill the agent passed 6 of 7 checks; without it, 2 of 7.",
        _wrap(
            "The headline prints no Yes or No. When some checks improved and others worsened, "
            "it starts with **Mixed result.** and then gives the same counts. A comparison "
            "where nothing improved, or nothing worsened, prints the counts alone. The detail "
            "under it counts checks that improved, worsened or were already passing and, when "
            "the reviewers disagree on a check, says how many. A disagreement never counts as "
            "a pass."
        ),
        _wrap(
            "Across several pairs, the headline says check results instead of checks and "
            "counts them out of seven times the number of pairs. The separate whole-run "
            "sentence still counts only runs that "
            "passed all seven checks. These observations do not prove a general skill effect."
        ),
        "> Not yet: C of P runs reviewed.",
        _wrap(
            "Until every planned run has both valid reviews, the headline gives the count "
            "reviewed so far. P is twice the number of pairs. A missing review, failed run or "
            "run that never started keeps the comparison incomplete. Start a new comparison "
            "for a complete result. While the comparison runs, progress stays above the "
            "controls and Copy as Markdown is hidden."
        ),
    ]


def _delta() -> list[str]:
    rules = [
        ("More With skill passes than Without skill passes", "Improved"),
        ("Fewer With skill passes than Without skill passes", "Worse"),
        ("Both sides pass every attempt", "Already strong"),
        ("Equal counts below all attempts", "No gain"),
    ]
    missing = dict(CELL_GROUPS)["missing"]
    return [
        "## What your skill changed",
        _wrap(
            "Once a comparison finishes, **What your skill changed** in Evaluate "
            "compares Without skill and With skill criterion by criterion. Under each check, one "
            "line says what "
            "that check teaches. Select a result to read its reviewers' quotes in Scorecards."
        ),
        _bullets(
            "**Check** names what the reviewers looked for.",
            "**Without skill** and **With skill** each read the grade for one comparison. "
            'For several pairs each reads "k of n pass", where n is the number '
            "of pairs, followed by the attempts that did not pass: "
            f"{_series([name for name, _ in CELL_GROUPS])}. Missing counts the attempts that "
            f"lack two valid judge reviews: {_series(missing)}.",
            "The last row, **All seven checks**, reads the run result for one comparison. "
            "For several it counts the runs whose result is Pass, followed by the runs that "
            "did not pass: "
            f"{_series([name for name, _ in VERDICT_GROUPS])}.",
            "**Change** compares the two pass counts.",
        ),
        "Change is computed only for a fully assessed comparison. In that case it follows these "
        "rules:",
        _table(("Pass counts", "Change"), rules),
        _wrap(
            "Otherwise Change reads **Incomplete (C of P)**, with C and P as in the headline. "
            "One attempt that lacks two valid judge reviews makes every row read Incomplete."
        ),
        _wrap(
            "Change counts passes only. A move from Fail to Partial is not a pass, so read the "
            "breakdown as well."
        ),
        _wrap(
            "Above the table, the headline and the check strip say **Flipped** for one answer "
            "pair: a check that did not pass without the skill and passed with it. With one "
            "comparison and every review in, Flipped and Improved mark the same checks. A "
            "missing review on the Without skill side still counts as not passing for Flipped, "
            "while Change reads Incomplete; start a new comparison for a complete result."
        ),
    ]


def _timing() -> str:
    took = _series([f"{lab.name} took {COMPARISON_SECONDS[lab.key]} seconds" for lab in LABS])
    return _wrap(
        f"On {TIMED_ON}, one live comparison per lab was timed on Workshop Studio build "
        f"`{TIMED_BUILD}`. {took} from the start of the comparison until both answers were "
        "graded. Friday used the supplied skill. Your run may take a different amount of time. "
        "While you wait, you can test your grader and write your recovery check. Timing the "
        "full lab, including a first-time participant's work, needs a separate rehearsal."
    )


def _row_5b(rubrics: Sequence[Rubric]) -> list[str]:
    return [
        "## Row 5b: Your executed recovery",
        _wrap(
            "Row 5b, **Your executed recovery**, sits apart from Without skill and With skill. A "
            "read-only agent cannot execute recovery, so neither side can fill it. It shows one of:"
        ),
        _bullets(
            "**RECOVERED** or **NOT PROVEN**, with the run ID, from a validated live receipt "
            "whose `scenario` is this lab and whose `run_id` equals the report's "
            "`live.lane_run_id`.",
            "**Not yet proven**, when no matching live receipt is available. The receipt loads "
            "automatically after Finish.",
            "A note that the receipt is for another run. That receipt is not used.",
        ),
        _wrap(
            "`live.lane_run_id` is your current live run for the lab. It is recorded only if that "
            "run's workers are live when the comparison starts. It is null when no live run was "
            "current, after `live <lab> stop`, or once the workers have stopped, and a "
            "comparison without it cannot fill row 5b. Row 5b never changes a run's grade or "
            "result."
        ),
        _wrap(
            "Run the comparison and `finish` in the same live run. Its workers stop "
            f"{LIFETIME_TEXT} after `live <lab> start`, and `finish` needs them. Run "
            "the comparison while the incident holds. Operate the repair after the comparison "
            "finishes. A run that starts after the repair, or after the workers stop, no longer "
            "investigates the incident you injected."
        ),
        _timing(),
        _wrap(
            "Each rubric also has an executor criterion, `business_recovery`. The judges never "
            "grade it from an answer. Its wording is:"
        ),
        _bullets(
            *(
                f"**{rubric.lab.name}.** {rubric.data['executor_criterion']['required']}"
                for rubric in rubrics
            )
        ),
    ]


def cell(labels: Sequence[str], groups: Sequence[tuple[str, tuple[str, ...]]] = CELL_GROUPS) -> str:
    """Return a delta cell: "k of n pass" and the attempts that did not pass, by group.

    Args:
        labels: One label per attempt, R1 first: a criterion's cell labels, or run verdicts
            with ``groups=VERDICT_GROUPS``.
        groups: The named groups of non-pass labels, in the order the cell lists them.

    Raises:
        ValueError: A label is neither Pass nor in any group, so the cell would not sum to n.
    """
    known = {"Pass"}.union(*(members for _, members in groups))
    if unknown := sorted(set(labels) - known):
        raise ValueError(f"No delta group holds {unknown}; the groups hold {sorted(known)}")
    rest = [
        (f"reviewers disagree on {count}" if name == "reviewers disagree" else f"{count} {name}")
        for name, members in groups
        if (count := sum(label in members for label in labels))
    ]
    passes = f"{labels.count('Pass')} of {len(labels)} pass"
    return passes + (f" ({', '.join(rest)})" if rest else "")


def change(baseline: Sequence[str], skill: Sequence[str]) -> str:
    """Return a fully assessed row's Change from its labels per attempt, R1 first.

    Args:
        baseline: The baseline arm's labels for one criterion or for the run verdict.
        skill: The skill arm's labels for the same row.
    """
    before, after = baseline.count("Pass"), skill.count("Pass")
    if after > before:
        return "Improved"
    if after < before:
        return "Worse"
    return "Already strong" if after == len(skill) else "No gain"


def _example(studio: bool) -> list[str]:
    source = f"scored Friday runs, `{RESULTS}` in {_ref('the study folder', STUDY, studio)}"
    number, label, baseline, skill = EXAMPLE[1]
    first_number, first_label, first_baseline, first_skill = EXAMPLE[0]
    runs = tuple(f"R{run}" for run in range(1, len(skill) + 1))
    rows = [
        ("Without skill", *baseline, cell(baseline)),
        ("With skill", *skill, cell(skill)),
    ]
    planned = len(baseline) + len(skill)
    return [
        "## Worked example",
        "**Illustrative, from an earlier study; not your result and not evidence.**",
        _wrap(
            f"This example uses {source}. There are five runs Without skill and five With skill. "
            "These runs came before this workshop's rubrics and Gateway. They used an earlier "
            "setup of the investigation agent. One study reviewer graded them against the "
            "study's criteria, not the seven above. With one grader, nothing is disputed or "
            "missing, so every attempt counts as assessed. The example shows the arithmetic only."
        ),
        f'The study\'s criterion {number}, "{label}":',
        _table(("Side", *runs, "Cell"), rows),
        _wrap(
            f"Every attempt is assessed, and {skill.count('Pass')} With skill passes are more than "
            f"{baseline.count('Pass')} Without skill passes, so Change reads "
            f"**{change(baseline, skill)}**. The study's criterion {first_number}, "
            f'"{first_label}", reads {cell(first_baseline)} on both sides, so its Change is '
            f"**{change(first_baseline, first_skill)}**. Under this workshop's two-judge rule, "
            f"had one of the {planned} attempts lacked its second review, every row would read "
            f"**Incomplete ({planned - 1} of {planned})**."
        ),
    ]


def _sources(rubrics: Sequence[Rubric], studio: bool) -> list[str]:
    files = [_path(f"{RUBRICS}/{rubric.lab.rubric}", studio) for rubric in rubrics]
    return [
        "## Sources",
        _bullets(
            f"The rubrics, in `{RUBRICS}/`: {_series(files)}. This page is rendered from them "
            "by `scripts/render-evaluation-metrics.py`.",
            "How the live comparison runs and what each report row records: "
            f"{_ref('Live AgentEats Agent comparison', COMPARISON, studio)}.",
            "The origin of the scorecard's format: the Friday settlement study, "
            f"{_path(STUDY, studio)}, and its results table, `{RESULTS}`.",
        ),
    ]


def render(rubrics: Sequence[Rubric], *, studio: bool) -> str:
    """Render the metrics page.

    Args:
        rubrics: The three lab rubrics, from ``load_rubrics``.
        studio: Render the Workshop Studio page (frontmatter, expandables, Code Editor paths)
            instead of the source page (a heading, subsections, relative links).

    Returns:
        The page, ending with one newline.

    Raises:
        ValueError: From ``validate``.
    """
    validate(rubrics)
    blocks = [*_heading(studio), *_intro(studio), *_surfaces(), *_criteria(rubrics)]
    blocks += _all_wording(rubrics, studio)
    blocks += [*_grades(), *_verdict(), *_pairs(), *_headline(), *_delta(), *_row_5b(rubrics)]
    blocks += [*_example(studio), *_sources(rubrics, studio)]
    return "\n\n".join(blocks) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Write the pages, or with ``--check`` report each one that differs from the rendering."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--studio-out",
        type=Path,
        help="Also write, or with --check compare, a scratch Studio page; never the Studio page "
        "itself, which keeps a header and bundled-reference markers this renderer does not write.",
    )
    parser.add_argument(
        "--check", action="store_true", help="Write nothing; exit 1 when a page is stale."
    )
    args = parser.parse_args(argv)
    rubrics = load_rubrics()
    pages = {ROOT / DOC: render(rubrics, studio=False)}
    if args.studio_out:
        pages[args.studio_out] = render(rubrics, studio=True)
    if args.check:
        stale = [
            path
            for path, text in pages.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        for path in stale:
            print(
                f"{path} differs from the rendering of the lab rubrics. Re-render with "
                "scripts/render-evaluation-metrics.py, then update the Studio page between its bundled-reference markers.",
                file=sys.stderr,
            )
        return 1 if stale else 0
    for path, text in pages.items():
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
