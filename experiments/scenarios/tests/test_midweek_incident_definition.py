"""Midweek decides "incident observed" once: Start incident and Finish read the same rows.

Start incident (``midweek_runtime.incident_conditions``) and Finish's ``incident_observed``
check (``midweek_evidence._incident``) once counted slightly different rows, so Start could
establish an incident that Finish then refused to credit. Both now use the helpers in
``midweek_evidence``.
"""

import copy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
import midweek_evidence  # noqa: E402
import midweek_runtime  # noqa: E402

RUN = "midweek-20261123T120000Z-0a1b2c3d"
BEGIN = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)
END = BEGIN + timedelta(seconds=120)
CHECKOUT = midweek_evidence.SERVICES[1]


def stamp(moment):
    return moment.isoformat().replace("+00:00", "Z")


def valid_incident():
    return {
        "run_id": RUN,
        "started_at": stamp(BEGIN),
        "finished_at": stamp(END),
        "pinning_samples": [{"timestamp": stamp(BEGIN + timedelta(seconds=30)), "value": 2}],
        "probe": {
            "outcome": "ERROR",
            "started_at": stamp(BEGIN + timedelta(seconds=5)),
            "database_order_ids": [],
            "run_id": RUN,
        },
    }


def valid_rows():
    return [
        {
            "service": CHECKOUT,
            "type": "checkout",
            "outcome": "ERROR",
            "started_at": stamp(BEGIN + timedelta(seconds=10 + i)),
            "finished_at": stamp(BEGIN + timedelta(seconds=11 + i)),
        }
        for i in range(40)
    ]


def late_finishers(incident, rows):
    for row in rows[-15:]:
        row["finished_at"] = stamp(END + timedelta(seconds=5))


def string_sample(incident, rows):
    incident["pinning_samples"] = [
        {"timestamp": stamp(BEGIN + timedelta(seconds=30)), "value": "2"}
    ]


def null_sample(incident, rows):
    incident["pinning_samples"].append(
        {"timestamp": stamp(BEGIN + timedelta(seconds=40)), "value": None}
    )
    incident["pinning_samples"][0]["value"] = 0


def probe_before_incident(incident, rows):
    incident["probe"]["started_at"] = stamp(BEGIN - timedelta(seconds=5))


def probe_of_another_run(incident, rows):
    incident["probe"]["run_id"] = "midweek-20261123T110000Z-ffffffff"


def too_short(incident, rows):
    incident["finished_at"] = stamp(BEGIN + timedelta(seconds=59))
    for row in rows:
        row["finished_at"] = stamp(BEGIN + timedelta(seconds=30))


def too_few_rows(incident, rows):
    del rows[29:]


def too_many_successes(incident, rows):
    for row in rows[:3]:
        row["outcome"] = "COMMITTED"


def nothing(incident, rows):
    pass


VARIANTS = [
    nothing,
    late_finishers,
    string_sample,
    null_sample,
    probe_before_incident,
    probe_of_another_run,
    too_short,
    too_few_rows,
    too_many_successes,
]


def at_start(incident, rows):
    conditions = midweek_runtime.incident_conditions(incident, rows)
    return all(met is True for met, _ in conditions.values())


def at_finish(incident, rows):
    facts = {"requests": rows, "run": RUN}
    _, observed, _ = midweek_evidence._incident(
        {"incident": incident}, facts, END + timedelta(seconds=60)
    )
    return observed


@pytest.mark.parametrize("variant", VARIANTS, ids=lambda variant: variant.__name__)
def test_start_and_finish_decide_the_incident_on_the_same_rows(variant):
    incident, rows = valid_incident(), valid_rows()
    variant(incident, rows)
    assert at_start(copy.deepcopy(incident), copy.deepcopy(rows)) is at_finish(incident, rows)


def test_a_valid_incident_is_observed_by_both():
    assert at_start(valid_incident(), valid_rows()) is True
    assert at_finish(valid_incident(), valid_rows()) is True


@pytest.mark.parametrize("variant", VARIANTS[1:], ids=lambda variant: variant.__name__)
def test_each_difference_stops_both(variant):
    incident, rows = valid_incident(), valid_rows()
    variant(incident, rows)
    assert at_start(incident, rows) is False
