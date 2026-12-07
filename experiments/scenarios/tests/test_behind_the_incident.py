"""Each lab's ``behind-the-incident.md`` quotes the code it describes, verbatim.

An excerpt is a ``Source: `path` lines A-B`` line followed by a fenced block. The block must equal
those lines of that file, so a note fails when the code it shows moves or changes.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
NOTES = (
    "labs/01-midweek-munch/behind-the-incident.md",
    "labs/02-friday-frenzy/behind-the-incident.md",
    "labs/03-super-bowl-sunday/behind-the-incident.md",
)
EXCERPT = re.compile(
    r"^Source: `(?P<path>[^`]+)` lines (?P<first>\d+)-(?P<last>\d+)\n\n"
    r"```(?P<language>\w+)\n(?P<body>.*?)\n```$",
    re.MULTILINE | re.DOTALL,
)


@pytest.mark.parametrize("note", NOTES)
def test_every_excerpt_is_verbatim_from_the_file_it_cites(note):
    text = (ROOT / note).read_text(encoding="utf-8")
    excerpts = list(EXCERPT.finditer(text))
    assert len(excerpts) >= 8, f"{note} quotes too little code"
    for match in excerpts:
        source = ROOT / match["path"]
        assert source.is_file(), f"{note} cites {match['path']}, which does not exist"
        first, last = int(match["first"]), int(match["last"])
        lines = source.read_text(encoding="utf-8").splitlines()
        assert 1 <= first <= last <= len(lines), f"{note}: {match['path']} lines {first}-{last}"
        assert match["body"].split("\n") == lines[first - 1 : last], (
            f"{note}: the excerpt of {match['path']} lines {first}-{last} no longer matches"
        )


@pytest.mark.parametrize("note", NOTES)
def test_every_source_line_is_followed_by_a_fenced_excerpt(note):
    text = (ROOT / note).read_text(encoding="utf-8")
    cited = len(re.findall(r"^Source: ", text, flags=re.MULTILINE))
    assert cited == len(list(EXCERPT.finditer(text))), f"{note} has a Source line with no excerpt"


@pytest.mark.parametrize("note", NOTES)
def test_the_note_has_the_six_sections_and_no_em_dashes(note):
    text = (ROOT / note).read_text(encoding="utf-8")
    headings = re.findall(r"^## (\d)\. ", text, flags=re.MULTILINE)
    assert headings == ["1", "2", "3", "4", "5", "6"], note
    assert "## 4. How the repair works" in text, note
    assert "—" not in text, f"{note} uses an em dash"
