"""The shared short check titles cover the seven check IDs every lab's rubric grades."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FILE = json.loads((ROOT / "workshop/labs/check-titles.json").read_text())
TITLES = FILE["titles"]
BY_LAB = FILE["by_lab"]
RUBRICS = ("midweek-rubric", "friday-rubric", "superbowl-compound-rubric")
LAB_RUBRICS = dict(zip(("midweek", "friday", "superbowl"), RUBRICS, strict=True))


def test_the_titles_cover_exactly_the_ids_of_every_labs_rubric():
    for name in RUBRICS:
        rubric = json.loads((ROOT / f"workshop/skill-study/{name}.json").read_text())

        assert [item["id"] for item in rubric["criteria"]] == list(TITLES), name


def test_each_title_is_short_distinct_plain_words_and_never_the_labs_sentence():
    assert len(set(TITLES.values())) == 7
    for check, title in TITLES.items():
        words = title.split(" ")
        assert 1 <= len(words) <= 3 and all(word.isalpha() for word in words), check
        assert title[0].isupper() and len(title) <= 14, check
    for name in RUBRICS:
        rubric = json.loads((ROOT / f"workshop/skill-study/{name}.json").read_text())
        assert not {item["label"] for item in rubric["criteria"]} & set(TITLES.values())


def _plain(title: str) -> bool:
    words = title.split(" ")
    return 1 <= len(words) <= 3 and all(w.isalpha() for w in words) and title[0].isupper()


def test_a_labs_own_title_replaces_only_its_checks_and_stays_distinct():
    assert BY_LAB == {"midweek": {"classification": "Which cause"}}
    for lab, overrides in BY_LAB.items():
        rubric = json.loads((ROOT / f"workshop/skill-study/{LAB_RUBRICS[lab]}.json").read_text())
        titles = {**TITLES, **overrides}
        assert set(overrides) <= set(TITLES), lab
        assert len(set(titles.values())) == 7, lab
        assert all(_plain(title) and len(title) <= 14 for title in overrides.values()), lab
        assert not {item["label"] for item in rubric["criteria"]} & set(titles.values()), lab
