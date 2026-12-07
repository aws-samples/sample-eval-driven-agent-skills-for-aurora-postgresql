"""Participant-facing text names CloudWatch Database Insights, never Performance Insights.

The agent's vendored tool names and descriptions are not participant text and stay unchanged.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def participant_text():
    yield from ROOT.glob("labs/**/*.md")
    yield from ROOT.glob("labs/**/*.json")
    for path in ROOT.glob("agenteats-app/src/**/*.ts*"):
        if not path.name.endswith((".test.ts", ".test.tsx")):
            yield path


def test_participant_text_never_says_performance_insights():
    offenders = [
        str(path.relative_to(ROOT))
        for path in participant_text()
        if "Performance Insights" in path.read_text()
    ]
    assert offenders == []
