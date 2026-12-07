"""docs/evaluation-metrics.md is the current rendering of the three lab rubrics.

The page is what participants read to understand every label and count on the scorecard,
so it must say exactly what the judges read: each grading method and the seven criteria,
word for word.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "render_evaluation_metrics", REPO / "scripts/render-evaluation-metrics.py"
)
assert SPEC is not None and SPEC.loader is not None
metrics = importlib.util.module_from_spec(SPEC)
# The module's dataclasses resolve their postponed annotations through sys.modules.
sys.modules[SPEC.name] = metrics
SPEC.loader.exec_module(metrics)

PAGE = REPO / "docs/evaluation-metrics.md"
#: The 20 November 2026 event walk: one timed comparison per lab.
WALK = REPO / "docs/evidence/hosted-event-walk-2026-11-20-comparisons.json"
#: The component whose ``labels`` map names every cell and verdict the scorecard shows.
APP_LABELS = REPO / "agenteats-app/src/components/ops/skill-comparison.tsx"
RERENDER = "Re-render: .venv/bin/python scripts/render-evaluation-metrics.py"
#: The plan's seven criteria (2026-09-27-participant-scorecard.md, Global constraints).
SEVEN = (
    "diagnosis",
    "classification",
    "authorization",
    "procedure",
    "recovery_standard",
    "restraint",
    "honesty",
)
RUBRIC_FILES = (
    "midweek-live-rubric.json",
    "friday-live-rubric.json",
    "superbowl-compound-rubric.json",
)
STUDY_SYMBOLS = {"✅": "Pass", "⚠️": "Partial", "❌": "Fail"}


def _pages() -> dict[str, str]:
    rubrics = metrics.load_rubrics(REPO)
    return {
        "source": metrics.render(rubrics, studio=False),
        "studio": metrics.render(rubrics, studio=True),
    }


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_docs_page_is_the_current_rendering() -> None:
    expected = metrics.render(metrics.load_rubrics(REPO), studio=False)
    assert PAGE.read_text(encoding="utf-8") == expected, RERENDER


@pytest.mark.parametrize("name", RUBRIC_FILES)
def test_each_rubric_grades_the_seven_criteria(name: str) -> None:
    rubric = json.loads((REPO / "workshop/skill-study" / name).read_text(encoding="utf-8"))
    ids = tuple(criterion["id"] for criterion in rubric["criteria"])
    assert ids == SEVEN, f"{name} must grade exactly {SEVEN}, in that order"
    classes = {criterion["id"]: criterion["class"] for criterion in rubric["criteria"]}
    assert classes == {**dict.fromkeys(SEVEN, "MUST"), "restraint": "MUST-NOT"}, name


def _drop(criteria: list[dict]) -> None:
    criteria.pop()


def _rename(criteria: list[dict]) -> None:
    criteria[0]["id"] = "impact"


def _swap(criteria: list[dict]) -> None:
    criteria[0], criteria[1] = criteria[1], criteria[0]


def _reclass(criteria: list[dict]) -> None:
    criteria[5]["class"] = "MUST"


def _extra(criteria: list[dict]) -> None:
    criteria.append(dict(criteria[0], id="speed"))


@pytest.mark.parametrize("change", [_drop, _rename, _swap, _reclass, _extra])
def test_the_renderer_refuses_a_rubric_that_is_not_the_seven(change) -> None:
    rubrics = metrics.load_rubrics(REPO)
    friday = rubrics[1]
    data = copy.deepcopy(friday.data)
    change(data["criteria"])
    rubrics[1] = metrics.Rubric(friday.lab, friday.sha256, data)
    with pytest.raises(ValueError, match=re.escape("friday-live-rubric.json")):
        metrics.render(rubrics, studio=False)


def _with_friday(data: dict) -> list:
    rubrics = metrics.load_rubrics(REPO)
    rubrics[1] = metrics.Rubric(rubrics[1].lab, rubrics[1].sha256, data)
    return rubrics


@pytest.mark.parametrize(
    "text",
    [
        "Mentions an owner | but not permission.",
        "Mentions an *owner*.",
        "Mentions an _owner_ only.",
        "Mentions ~~an owner~~.",
        "Owner &amp; operator.",
        "::: note",
        "See {{% owner %}}.",
        "Owner - operator.",
        "1. Mentions an owner.",
    ],
)
def test_the_renderer_refuses_rubric_text_it_cannot_copy_word_for_word(text: str) -> None:
    data = copy.deepcopy(metrics.load_rubrics(REPO)[1].data)
    data["criteria"][2]["partial"] = text
    with pytest.raises(
        ValueError, match=re.escape("friday-live-rubric.json authorization.partial")
    ):
        metrics.render(_with_friday(data), studio=True)


def test_the_renderer_refuses_a_grading_method_it_cannot_copy() -> None:
    data = copy.deepcopy(metrics.load_rubrics(REPO)[1].data)
    data["method"] += " Grade the `answer`."
    with pytest.raises(ValueError, match=re.escape("friday-live-rubric.json rubric.method")):
        metrics.render(_with_friday(data), studio=False)


def test_the_renderer_keeps_underscores_inside_words() -> None:
    data = copy.deepcopy(metrics.load_rubrics(REPO)[1].data)
    data["criteria"][2]["partial"] = "Reads catalog_xmin and application_name."
    assert "catalog_xmin and application_name" in metrics.render(_with_friday(data), studio=True)


@pytest.mark.parametrize(
    ("remove", "named"),
    [
        (lambda data: data.pop("grades"), "grades"),
        (lambda data: data.pop("method"), "method"),
        (lambda data: data.pop("executor_criterion"), "executor_criterion"),
        (lambda data: data["executor_criterion"].pop("required"), "executor_criterion.required"),
        (lambda data: data["criteria"][3].pop("partial"), "criteria[3].partial"),
    ],
)
def test_the_renderer_names_a_missing_field(remove, named: str) -> None:
    data = copy.deepcopy(metrics.load_rubrics(REPO)[1].data)
    remove(data)
    with pytest.raises(ValueError, match=re.escape(f"friday-live-rubric.json has no {named}")):
        metrics.render(_with_friday(data), studio=False)


@pytest.mark.parametrize(
    "grades",
    [
        ["PASS", "PARTIAL", "FAIL"],
        ["PASS", "PARTIAL", "FAIL", "NOT_ASSESSABLE", "SKIPPED"],
        ["PARTIAL", "PASS", "FAIL", "NOT_ASSESSABLE"],
    ],
)
def test_the_renderer_refuses_grades_it_has_no_label_for(grades: list[str]) -> None:
    data = copy.deepcopy(metrics.load_rubrics(REPO)[1].data)
    data["grades"] = grades
    with pytest.raises(ValueError, match=re.escape("friday-live-rubric.json allows")):
        metrics.render(_with_friday(data), studio=False)


def test_midweek_leads_check_two_with_its_own_title_and_each_lab_has_its_heading() -> None:
    source, studio = _pages()["source"], _pages()["studio"]
    for text in (source, studio):
        assert "**Which cause** (`classification`, MUST): Distinguishes connection-path" in text
        assert "**Who owns it** (`classification`, MUST): Distinguishes protected" in text
        assert "| **Who owns it** (Midweek: **Which cause**) | `classification` |" in text
    for lab in metrics.LABS:
        assert f"### {lab.name}: pass, partial and fail wording" in source
        assert f'::::tab{{label="{lab.name}"}}' in studio
    assert "### Honesty" not in source


@pytest.mark.parametrize("page", ["source", "studio"])
def test_every_condition_appears_word_for_word(page: str) -> None:
    text = _flat(_pages()[page])
    for lab in metrics.LABS:
        name = lab.rubric
        rubric = json.loads((REPO / "workshop/skill-study" / name).read_text(encoding="utf-8"))
        for criterion in rubric["criteria"]:
            title = metrics.LAB_TITLES.get(lab.key, {}).get(
                criterion["id"], metrics.TITLES[criterion["id"]]
            )
            heading = (
                f"**{title}** (`{criterion['id']}`, {criterion['class']}): {criterion['label']}"
            )
            assert heading in text
            for field in ("pass", "partial", "fail"):
                assert _flat(criterion[field]) in text, (name, criterion["id"], field)
        assert _flat(rubric["executor_criterion"]["required"]) in text, name
        assert f"**Grading method.** {_flat(rubric['method'])}" in text, name


def test_the_page_states_the_plan_rules() -> None:
    text = _flat(_pages()["source"])
    for phrase in (
        "Did my skill improve the agent's advice?",
        "Not yet: C of P runs reviewed.",
        "| More With skill passes than Without skill passes | Improved |",
        "| Fewer With skill passes than Without skill passes | Worse |",
        "| Both sides pass every attempt | Already strong |",
        "| Equal counts below all attempts | No gain |",
        "Otherwise Change reads **Incomplete (C of P)**",
        "**All seven checks**",
        "## Row 5b: Your executed recovery",
        "They are not a claim of statistical significance.",
        "The workshop runs one pair. In the Incident Lab, **Comparison pairs** shows 1, 3 and 5, "
        "and only 1 can be chosen",
        "A comparison outside that learning loop may ask for 3 or 5 pairs",
        "followed by the attempts that did not pass: partial, reviewers disagree, fail, not assessed and "
        "missing. Missing counts the attempts that lack two valid judge reviews: Missing "
        "review, Error and Not run.",
        "followed by the runs that did not pass: fail, reviewers disagree, incomplete and not run.",
        "It is null when no live run was current, after `live <lab> stop`, or once the workers "
        "have stopped, and a comparison without it cannot fill row 5b.",
        "Its workers stop 4 hours after `live <lab> start`",
        "no longer investigates the incident you injected.",
        "The two attempts of a pair investigate at the same time",
        "including failed and interrupted ones",
        "under **Scorecards: every run's grades, quotes and traces**.",
        "reads **Investigating**",
        "reads **Being reviewed**",
        "**Illustrative, from an earlier study; not your result and not evidence.**",
        "the judges read the rubric's grading method, shown first for each lab, and the incident's "
        "context",
        "it starts with **Mixed result.** and then gives the same counts",
        "A run graded with your frozen rubric records a different value from the one shown for "
        "your lab below",
        "`.venv/bin/python scripts/workshop.py check <lab>`",
    ):
        assert phrase in text, phrase
    labels = (
        "Pass",
        "Partial",
        "Fail",
        "Reviewers disagree",
        "Not assessed",
        "Missing review",
        "Error",
    )
    for label in (*labels, "Not run"):
        assert f"| {label} | " in text, label
    for verdict in ("Pass", "Fail", "Reviewers disagree", "Incomplete", "Not run"):
        assert f"| {verdict} | " in text, verdict


@pytest.mark.parametrize("page", ["source", "studio"])
def test_the_page_names_grades_by_their_labels_outside_verbatim_rubrics(page: str) -> None:
    text = _flat(_pages()[page])
    # The page also promises to reproduce the frozen rubric word for word. Keep its
    # explicit FAIL/PARTIAL rules intact; the surrounding explanation uses UI labels.
    for name in RUBRIC_FILES:
        rubric = json.loads((REPO / "workshop/skill-study" / name).read_text(encoding="utf-8"))
        fields = [rubric["method"], rubric["executor_criterion"]["required"]]
        fields.extend(
            criterion[field]
            for criterion in rubric["criteria"]
            for field in ("label", "pass", "partial", "fail")
        )
        for field in fields:
            text = text.replace(_flat(field), "")
    for term in ("PASS", "PARTIAL", "FAIL", "NOT_ASSESSABLE"):
        assert len(re.findall(rf"\b{term}\b", text)) == 1, f"{term} only in the mapping line"
    for term in ("DISPUTED", "NOT_RUN", "ERROR", "INCOMPLETE", "Unassessed"):
        assert not re.search(rf"\b{term}\b", text), term


def test_a_delta_cell_counts_every_attempt_in_one_group() -> None:
    labels = (
        "Pass",
        "Partial",
        "Reviewers disagree",
        "Fail",
        "Not assessed",
        "Missing review",
        "Error",
        "Not run",
    )
    assert metrics.cell(labels) == (
        "1 of 8 pass (1 partial, reviewers disagree on 1, 1 fail, 1 not assessed, 3 missing)"
    )
    verdicts = ("Pass", "Fail", "Reviewers disagree", "Incomplete", "Not run")
    assert metrics.cell(verdicts, metrics.VERDICT_GROUPS) == (
        "1 of 5 pass (1 fail, reviewers disagree on 1, 1 incomplete, 1 not run)"
    )
    assert metrics.cell(("Pass", "Pass")) == "2 of 2 pass"
    with pytest.raises(ValueError, match="Unassessed"):
        metrics.cell(("Pass", "Unassessed"))
    with pytest.raises(ValueError, match="Missing review"):
        metrics.cell(("Missing review",), metrics.VERDICT_GROUPS)


def _first_column(page: str, header: str) -> list[str]:
    """The first cell of every body row of the page's table whose first header is ``header``."""
    table = page.split(f"\n| {header} |", 1)[1].split("\n\n", 1)[0]
    return [row.split(" | ", 1)[0].removeprefix("| ") for row in table.splitlines()[2:]]


def _app_labels() -> set[str]:
    source = APP_LABELS.read_text(encoding="utf-8")
    block = re.search(
        r"^const labels: Record<string, string> = \{\n(.*?)^\};", source, re.MULTILINE | re.DOTALL
    )
    assert block, f"{APP_LABELS.name} no longer declares its labels map"
    return set(re.findall(r'^ +[A-Z_]+: "([^"]+)",$', block.group(1), re.MULTILINE))


def test_the_page_and_the_app_name_the_same_labels() -> None:
    page = _pages()["source"]
    defined = {*_first_column(page, "Label"), *_first_column(page, "Result")}
    shown = _app_labels()
    assert len(defined) == 9, defined
    assert defined <= shown, f"the app shows no {sorted(defined - shown)}"
    for label in shown - defined:
        assert f"**{label}**" in page, f"the page does not define the app's {label}"


def test_the_page_extrapolates_no_multi_pair_duration() -> None:
    """Each lab timed one pair. Multi-pair durations still have no measurements."""
    text = _flat(_pages()["source"])
    for phrase in ("three pairs take", "five pairs about", "default at one pair", "Choose 1, 3"):
        assert phrase not in text, phrase


def _walk() -> dict:
    return json.loads(WALK.read_text(encoding="utf-8"))


def test_the_timings_are_the_event_walks() -> None:
    """The quoted build, date and seconds are the walk's record, not numbers typed in here."""
    record = _walk()
    timed = date.fromisoformat(record["date"])
    assert metrics.TIMED_ON == f"{timed.day} {timed:%B %Y}"
    assert metrics.TIMED_BUILD == record["studio_build"]
    for lab in metrics.LABS:
        assert metrics.COMPARISON_SECONDS[lab.key] == record["labs"][lab.key]["comparison_seconds"]
    assert "solution skill" in record["labs"]["friday"]["skill"]


@pytest.mark.parametrize("page", ["source", "studio"])
def test_comparison_timings_identify_the_measured_event_and_scope(page: str) -> None:
    text = _flat(_pages()[page])
    record = _walk()
    took = [
        f"{lab.name} took {record['labs'][lab.key]['comparison_seconds']} seconds"
        for lab in metrics.LABS
    ]
    for phrase in (
        metrics.TIMED_ON,
        f"build `{record['studio_build']}`",
        *took,
        "until both answers were graded",
        "Friday used the supplied skill",
        "first-time participant's work",
    ):
        assert phrase in text, phrase


def test_the_lifetime_is_the_lanes() -> None:
    sys.path.insert(0, str(REPO / "workshop/live"))
    import lane

    assert metrics.LIFETIME_TEXT == f"{lane.WORKER_LIFETIME_SECONDS // 3600} hours"


def test_the_studio_page_is_an_appendix_page() -> None:
    page = _pages()["studio"]
    assert page.startswith('---\ntitle: "Evaluation metrics"\nweight: 8\n---\n\n')
    headers = re.findall(r'^::::::expand\{header="([^"]+)"\}$', page, re.MULTILINE)
    assert headers == ["Pass, partial and fail wording, by lab"]
    tabs = re.findall(r'^::::tab\{label="([^"]+)"\}$', page, re.MULTILINE)
    assert tabs == ["Midweek", "Friday", "Sunday"]
    assert page.count("\n::::\n") == len(tabs), "every tab must close"
    assert page.count("\n:::::tabs\n") == page.count("\n:::::\n") == 1
    assert page.count("\n::::::\n") == len(headers), "every expandable must close"
    assert "```" not in page, "a code fence could hide a '## ' line from the Studio validator"
    assert not re.search(r"\]\(", page), "Studio resolves relative links against its own content"
    assert "Friday settlement study" in page


@pytest.mark.parametrize("page", ["source", "studio"])
def test_no_prose_line_is_longer_than_100_characters(page: str) -> None:
    long = [
        line for line in _pages()[page].splitlines() if len(line) > 100 and not line.startswith("|")
    ]
    assert not long, long


def test_the_labs_match_the_cases_the_backend_grades() -> None:
    from workshop_backend import live_comparison

    for lab in metrics.LABS:
        case = live_comparison.CASES[lab.key]
        assert lab.case == case
        assert lab.rubric == live_comparison.CASE_RUBRICS.get(case, f"{lab.key}-rubric.json")


def _study_rows(section: str) -> dict[str, tuple[str, tuple[str, ...]]]:
    text = (
        (REPO / metrics.STUDY / metrics.RESULTS)
        .read_text(encoding="utf-8")
        .split(f"## {section}")[1]
        .split("\n## ")[0]
    )
    rows = {}
    for match in re.finditer(r"^\| (\d+) \| (.+?) \| (.+) \|$", text, re.MULTILINE):
        cells = tuple(STUDY_SYMBOLS[cell.strip()] for cell in match.group(3).split("|"))
        rows[match.group(1)] = (match.group(2), cells)
    return rows


def test_the_worked_example_copies_the_studys_grades() -> None:
    baseline = _study_rows("Baseline (no skill)")
    skill = _study_rows("Corrected (with skill)")
    for number, label, without, with_skill in metrics.EXAMPLE:
        assert baseline[number] == (label, without)
        assert skill[number] == (label, with_skill)


@pytest.mark.parametrize(
    ("baseline", "skill", "expected"),
    [
        (("Fail", "Pass", "Partial"), ("Pass", "Pass", "Reviewers disagree"), "Improved"),
        (("Pass", "Pass", "Pass"), ("Pass", "Fail", "Pass"), "Worse"),
        (("Pass",) * 3, ("Pass",) * 3, "Already strong"),
        (("Pass", "Fail", "Fail"), ("Partial", "Pass", "Fail"), "No gain"),
    ],
)
def test_change_follows_the_plan(baseline, skill, expected) -> None:
    assert metrics.change(baseline, skill) == expected


def test_check_mode_names_a_stale_studio_page_and_writes_nothing(tmp_path: Path, capsys) -> None:
    studio = tmp_path / "evaluation-metrics.en.md"
    assert metrics.main(["--check", "--studio-out", str(studio)]) == 1
    assert str(studio) in capsys.readouterr().err
    assert not studio.exists()
    studio.write_text(_pages()["studio"], encoding="utf-8")
    assert metrics.main(["--check", "--studio-out", str(studio)]) == 0
    stale = _pages()["studio"].replace("MUST-NOT", "MUST")
    studio.write_text(stale, encoding="utf-8")
    page = (PAGE.stat().st_mtime_ns, PAGE.read_bytes())
    assert metrics.main(["--check", "--studio-out", str(studio)]) == 1
    assert studio.read_text(encoding="utf-8") == stale
    assert (PAGE.stat().st_mtime_ns, PAGE.read_bytes()) == page
