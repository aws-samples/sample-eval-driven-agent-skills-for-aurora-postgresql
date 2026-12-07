"""The lane's receipt writer honours the AgentEats importer's shared free-text corpus.

``workshop/live/receipt-free-text.json`` holds the importer's rules for the free text in a
``live-receipt-v1`` receipt and the samples the app's tests run. The lane must refuse
every text the importer refuses, so ``finish`` never writes a receipt the participant then
cannot import, and it must leave ordinary text alone. The shared classes are compiled here
with JavaScript's semantics, so the lane's sanitized text is checked against the importer's
own rules rather than the lane's copy of them.
"""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import lane  # noqa: E402

CORPUS = json.loads((ROOT / "workshop/live/receipt-free-text.json").read_text(encoding="utf-8"))
#: JavaScript's ``\s`` without the ``u`` flag; ``\w``, ``\d`` and ``\b`` stay ASCII.
JS_SPACE = (
    "\\t\\n\\x0b\\x0c\\r \\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff"
)


def _javascript(source: str, flags: str) -> re.Pattern[str]:
    """Compile a JavaScript pattern source with JavaScript's whitespace and ASCII classes."""
    translated, in_class, index = [], False, 0
    while index < len(source):
        char = source[index]
        if char == "\\" and index + 1 < len(source):
            pair = source[index : index + 2]
            if pair == "\\s":
                translated.append(JS_SPACE if in_class else f"[{JS_SPACE}]")
            elif pair == "\\S":
                assert not in_class, "no negated space inside a class"
                translated.append(f"[^{JS_SPACE}]")
            else:
                translated.append(pair)
            index += 2
            continue
        if char == "[" and not in_class:
            in_class = True
        elif char == "[" and in_class:
            char = "\\["
        elif char == "]" and in_class:
            in_class = False
        translated.append(char)
        index += 1
    return re.compile("".join(translated), re.ASCII | (re.IGNORECASE if "i" in flags else 0))


CLASSES = [
    (rule["label"], _javascript(rule["pattern"], rule["flags"])) for rule in CORPUS["classes"]
]


def _text(sample: dict) -> str:
    return sample["text"] if "text" in sample else "".join(sample["parts"])


def _importer_refuses(text: str) -> str | None:
    return next((label for label, pattern in CLASSES if pattern.search(text)), None)


REFUSED = CORPUS["refused"] + CORPUS["refused_although_harmless"]


def test_the_corpus_samples_every_class_it_declares() -> None:
    labels = {rule["label"] for rule in CORPUS["classes"]}
    assert labels == {sample["label"] for sample in CORPUS["refused"]}
    assert CORPUS["fields"] == ["mechanical.checks[].detail", "participant_gate.error", "scope"]


@pytest.mark.parametrize("sample", REFUSED, ids=lambda sample: _text(sample)[:40])
def test_the_compiled_rules_classify_the_corpus_as_the_app_does(sample: dict) -> None:
    assert _importer_refuses(_text(sample)) == sample["label"]


@pytest.mark.parametrize("text", CORPUS["accepted"])
def test_the_compiled_rules_accept_what_the_app_accepts(text: str) -> None:
    assert _importer_refuses(text) is None


@pytest.mark.parametrize("sample", REFUSED, ids=lambda sample: _text(sample)[:40])
def test_the_lane_refuses_and_sanitizes_what_the_importer_refuses(sample: dict) -> None:
    text = _text(sample)
    assert lane._text_problem(text, lane.MAX_SCOPE) is not None
    assert _importer_refuses(lane._safe_text(text, lane.MAX_DETAIL)) is None


@pytest.mark.parametrize("text", CORPUS["accepted"])
def test_the_lane_keeps_what_the_importer_accepts(text: str) -> None:
    assert lane._text_problem(text, lane.MAX_SCOPE) is None
    assert lane._safe_text(text, lane.MAX_DETAIL) == text


@pytest.mark.parametrize(
    "sample", CORPUS["accepted_although_forbidden"], ids=lambda sample: _text(sample)[:40]
)
def test_the_compiled_rules_miss_the_documented_gaps(sample: dict) -> None:
    assert _importer_refuses(_text(sample)) is None
