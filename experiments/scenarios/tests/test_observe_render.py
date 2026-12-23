"""watch's terminal view: four sections in the terminal palette, or plain text."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import observe  # noqa: E402

GREEN, ORANGE, RED, BLUE, YELLOW = (
    "\x1b[38;2;48;209;88m",
    "\x1b[38;2;255;122;46m",
    "\x1b[38;2;255;105;97m",
    "\x1b[38;2;100;168;255m",
    "\x1b[38;2;243;195;0m",
)


def view(**fields):
    base = {
        "lab": "friday",
        "observed_at": "2026-10-07T12:10:00+00:00",
        "run_id": "friday-20261007T120000Z-1a2b3c4d",
        "phase": "incident",
        "comparison": {
            "lab": "friday",
            "phase": "R1: the agent is investigating with your skill.",
            "arm": "With skill",
            "elapsed_s": 134,
            "session": "0f8a3c1e-0000-4000-8000-000000000001",
        },
        "agent": {
            "session": "0f8a3c1e-0000-4000-8000-000000000001",
            "investigating": True,
            "spans": {
                "calls": [
                    {
                        "tool": "execute_read_only_db_query",
                        "arguments": "SELECT pid FROM pg_stat_activity",
                        "ended_at": "2026-10-07T12:08:30+00:00",
                        "lag_s": 40.0,
                    }
                ],
                "lag": {"spans": 2, "median_s": 35.0, "max_s": 40.0},
            },
            "finished": [
                {"arm": "Without skill", "calls": 9, "failed": 1, "tools": ["describe_db_proxy"]}
            ],
        },
        "insights": {
            "load": 16.0,
            "delay_s": 6.0,
            "waits": [{"wait": "Lock:transactionid", "load": 15.8}],
            "agent_sql": [{"statement": "SELECT pid FROM pg_stat_activity", "load": 0.3}],
            "counters": {"db.state.idle_in_transaction_max_time.max": 412.0},
        },
        "sessions": observe.AFTER,
        "signals": observe.AFTER,
        "metrics": {"CPUUtilization": {"value": 4.2, "age_s": 90.0}},
        "records": {
            "restaurants": {"Red Hook Wings": {"committed": 0, "failed": 64, "at_pool": 0}},
            "policy": [{"tool": "terminate_backend", "decision": "DENIED", "consumed": False}],
        },
    }
    return base | fields


def test_the_plain_view_has_four_sections_in_order_and_says_what_waits():
    text = observe.render(view())
    lines = text.splitlines()
    assert lines[0] == (
        "$ watch friday · run friday-20261007T120000Z-1a2b3c4d · INCIDENT · 12:10:00 UTC"
    )
    titles = [line for line in lines if line in ("PHASE", "AGENT", "DATABASE", "INCIDENT")]
    assert titles == ["PHASE", "AGENT", "DATABASE", "INCIDENT"]
    assert "  Span delivery lag: median 35 s, max 40 s (2 spans)" in lines
    assert "  Database Insights delay: 6 s" in lines
    assert "  Sessions (pg_stat_activity): after the comparison." in lines
    assert (
        "  The lock graph and the blocker's transaction age (SQL): after the comparison." in lines
    )
    assert "\x1b" not in text
    assert "Performance Insights" not in text


def test_the_palette_marks_the_prompt_sections_failures_files_and_policy():
    text = observe.render(view(), color=True)
    assert f"{GREEN}$ watch friday\x1b[0m" in text
    assert f"{ORANGE}PHASE\x1b[0m" in text
    assert f"{RED}64\x1b[0m failed" in text
    assert f"{YELLOW}  Policy: terminate_backend DENIED\x1b[0m" in text
    midweek = view(
        lab="midweek",
        signals=None,
        records={"services": {"b": {"committed": 0, "failed": 3, "at_pool": 3}}},
    )
    assert f"{BLUE}events-b.jsonl\x1b[0m" in observe.render(midweek, color=True)
    assert "  checkout-service, last 60 s: 0 committed, 3 failed" in observe.render(midweek)


@pytest.mark.parametrize(
    ("plain", "terminal", "environ", "expected"),
    [
        (False, True, {}, True),
        (True, True, {}, False),
        (False, False, {}, False),
        (False, True, {"NO_COLOR": "1"}, False),
        (False, True, {"NO_COLOR": ""}, True),
    ],
)
def test_colour_only_on_a_terminal_without_plain_or_no_color(plain, terminal, environ, expected):
    assert observe.use_color(plain, terminal, environ) is expected


def test_a_failing_source_is_shown_in_red_with_its_error_name():
    text = observe.render(view(insights={"unavailable": "AccessDeniedException"}), color=True)
    assert (
        f"{RED}  Database Insights: unavailable on this host (AccessDeniedException).\x1b[0m"
        in text
    )
    agent = view()["agent"] | {"spans": {"unavailable": "AccessDeniedException"}}
    text = observe.render(view(agent=agent))
    assert "  Live tool calls: unavailable on this host (AccessDeniedException)." in text
    assert "  Each run's calls also appear once it answers." in text
    assert "instance role cannot read" not in text


def test_database_text_cannot_move_the_terminals_cursor():
    rows = [
        {
            "usename": "x",
            "application_name": "evil\x1b[2Jname",
            "state": "idle",
            "wait_event": "ClientRead",
            "sessions": 1,
        }
    ]
    text = observe.render(view(sessions=rows, signals={"waiting": 0}))
    assert "\x1b" not in text
    assert "evil [2Jname idle ClientRead x1" in text


def test_agent_text_cannot_move_or_retitle_the_terminal():
    evil = "SELECT 1\x1b[2J\x1b]0;owned\x07 -- x"
    base = view()
    spans = {**base["agent"]["spans"], "calls": [{**base["agent"]["spans"]["calls"][0]}]}
    spans["calls"][0]["arguments"] = evil
    agent = {**base["agent"], "spans": spans}
    insights = {**base["insights"], "agent_sql": [{"statement": evil, "load": 0.3}]}
    comparison = {**base["comparison"], "phase": evil}
    text = observe.render(view(agent=agent, insights=insights, comparison=comparison))
    assert "\x1b" not in text
    assert "\x07" not in text
    assert text.count("SELECT 1 [2J ]0;owned  -- x") == 3


def test_without_a_run_or_a_comparison_the_view_says_so():
    empty = view(
        run_id=None,
        phase="none",
        comparison=None,
        agent={"session": None, "investigating": False, "spans": None, "finished": []},
        insights=None,
        sessions=None,
        signals=None,
        metrics=None,
        records={},
    )
    lines = observe.render(empty).splitlines()
    assert lines[0].startswith("$ watch friday · run none · NO LIVE RUN")
    assert "  No comparison running." in lines
    assert "  No comparison of this lab yet." in lines
    assert "  Database Insights: unavailable on this host." in lines
    assert "  CloudWatch: unavailable on this host." in lines
    assert "  Sessions (pg_stat_activity): unavailable on this host." in lines
    assert (
        "  The lock graph and the blocker's transaction age (SQL): unavailable on this host."
        in lines
    )
    assert not any("after the comparison" in line for line in lines)


def test_no_spans_client_says_unavailable_and_never_claims_live_calls():
    agent = view()["agent"] | {"spans": None}
    text = observe.render(view(agent=agent))
    assert "  Live tool calls: unavailable on this host." in text
    assert "  Each run's calls also appear once it answers." in text
    assert "instance role cannot read" not in text
    assert "Span delivery lag" not in text


def test_the_waiting_words_are_only_for_a_comparison_and_never_a_guess():
    text = observe.render(view(sessions=observe.AFTER, signals=observe.AFTER))
    assert text.count("after the comparison") == 2
    assert "Performance Insights" not in text


def test_sunday_is_printed_as_a_participant_types_it_and_forwarded_orders_are_no_backlog():
    records = {
        "consumer": {"status": "SCHEMA_MISMATCH", "queued": 889.0},
        "kitchen": {"status": "IDLE"},
    }
    text = observe.render(view(lab="superbowl", records=records))
    assert text.startswith("$ watch sunday · ")
    assert "  Consumer: SCHEMA_MISMATCH, 889 orders forwarded so far (consumer-state.json)" in text
