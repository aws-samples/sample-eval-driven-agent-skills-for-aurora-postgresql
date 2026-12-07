"""The one rule for which comparison ``loop <lab> grade`` grades, on synthetic retained jobs."""

import hashlib

from workshop_backend.grading_choice import choose, fully_reviewed, skip_reason
from workshop_backend.judging import JUDGES

SKILL = "s" * 64
PACKAGE = {"file": "eval-freeze-aaaaaaaaaaaa.json", "sha256": "f" * 64, "rubric_source": "{}"}
RUN = "friday-20261030T140000Z-aaaaaaaa"
BOTH = len(JUDGES)


def job(name, started_at, *, reviews=BOTH, skill=SKILL, status="COMPLETE", run=RUN):
    rows = [
        {
            "arm": arm,
            "status": "COMPLETED",
            "reviews": [{"judge": judge} for judge in list(JUDGES)[:reviews]],
        }
        for arm in ("baseline", "skill")
    ]
    return {
        "id": name,
        "status": status,
        "report": {
            "pairs": 1,
            "eval_package": {"file": PACKAGE["file"], "sha256": PACKAGE["sha256"]},
            "skill_sha256": skill,
            "rubric_sha256": hashlib.sha256(PACKAGE["rubric_source"].encode()).hexdigest(),
            "live": {
                "started_at": started_at,
                "revision_check": "MATCH",
                "verified": True,
                "lane_run_id": run,
            },
            "rows": rows,
        },
    }


def pick(jobs, run=RUN):
    return choose(jobs, package=PACKAGE, skill_sha256=SKILL, run=run)


def test_the_newest_fully_reviewed_comparison_is_the_target():
    older = job("older", "2026-10-06T12:00:00+00:00")
    newer = job("newer", "2026-10-06T13:00:00+00:00")
    assert pick([older, newer]).target == "newer"


def test_a_newer_comparison_with_a_missing_review_never_hides_a_reviewed_one():
    older = job("older", "2026-10-06T12:00:00+00:00")
    short = job("short", "2026-10-06T13:00:00+00:00", reviews=1)
    choice = pick([older, short])
    assert choice.target == "older"
    assert choice.skipped["short"] == "missing_review"


def test_no_comparison_is_the_target_when_every_one_misses_a_review():
    jobs = [job("a", "2026-10-06T12:00:00+00:00", reviews=1)]
    assert pick(jobs).target is None
    assert not fully_reviewed(jobs[0])


def test_each_skip_reason_is_named():
    cases = {
        "another_skill": job("x", "2026-10-06T12:00:00+00:00", skill="t" * 64),
        "another_run": job("x", "2026-10-06T12:00:00+00:00", run="friday-other"),
        "not_verified": job("x", "2026-10-06T12:00:00+00:00", status="ERROR"),
        "missing_review": job("x", "2026-10-06T12:00:00+00:00", reviews=1),
    }
    for reason, item in cases.items():
        assert skip_reason(item, PACKAGE, SKILL, RUN) == reason
    other = job("x", "2026-10-06T12:00:00+00:00")
    other["report"]["eval_package"]["sha256"] = "0" * 64
    assert skip_reason(other, PACKAGE, SKILL, RUN) == "another_freeze"


def test_two_comparisons_that_started_at_the_same_instant_tie_break_by_id():
    at = "2026-10-06T12:00:00+00:00"
    jobs = [job("b", at), job("a", at), job("c", at)]
    assert pick(jobs).target == "c"
    assert pick(list(reversed(jobs))).target == "c"


def test_a_comparison_of_another_rubric_is_skipped():
    item = job("x", "2026-10-06T12:00:00+00:00")
    item["report"]["rubric_sha256"] = "0" * 64
    assert skip_reason(item, PACKAGE, SKILL, RUN) == "another_rubric"
    assert pick([item]).target is None


def test_a_comparison_that_is_not_one_verified_pair_is_skipped_for_each_flaw():
    def flawed(change):
        item = job("x", "2026-10-06T12:00:00+00:00")
        change(item["report"])
        return item

    changes = {
        "two pairs": lambda r: r.update(pairs=3),
        "revision not matched": lambda r: r["live"].update(revision_check="MISMATCH"),
        "not live verified": lambda r: r["live"].update(verified=False),
        "no live run": lambda r: r["live"].pop("lane_run_id"),
        "a row not completed": lambda r: r["rows"][0].update(status="ERROR"),
        "one row only": lambda r: r.update(rows=r["rows"][:1]),
    }
    for label, change in changes.items():
        item = flawed(change)
        assert skip_reason(item, PACKAGE, SKILL, None) == "not_verified", label
        assert pick([item], run=None).target is None, label
