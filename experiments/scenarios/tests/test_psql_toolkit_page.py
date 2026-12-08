"""docs/psql-toolkit.md is the current rendering of the labs' psqlrc files.

Every shortcut a lab's psql session defines must appear on the page with its ``:help`` line and
its SQL, every ``:help`` line must name a defined shortcut, and the session facts the page states
must still hold in ``psql_session.py`` and the psqlrc banners.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "render_psql_toolkit", REPO / "scripts/render-psql-toolkit.py"
)
assert SPEC is not None and SPEC.loader is not None
toolkit = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = toolkit
SPEC.loader.exec_module(toolkit)

PAGE = REPO / "docs/psql-toolkit.md"
RERENDER = "Re-render: .venv/bin/python scripts/render-psql-toolkit.py"
COMMON_TEXT = (REPO / "labs/psql-common.sql").read_text(encoding="utf-8")


def rc_text(lab) -> str:
    return (REPO / "labs" / lab.folder / "psqlrc").read_text(encoding="utf-8")


def cell_text(row: str) -> str:
    """A table row's What it shows cell as the help line reads, without its code marks."""
    return row.strip("|").split("|")[1].strip().replace("`", "")


def prose(page: str) -> str:
    """The page without its code blocks, code spans and container directive lines."""
    text = re.sub(r"^```.*?^```", "", page, flags=re.MULTILINE | re.DOTALL)
    text = re.sub(r"`[^`\n]*`", "", text)
    return "\n".join(line for line in text.splitlines() if not re.match(r"\s*:{3,}", line))


def pages() -> dict[str, str]:
    labs, options = toolkit.load(REPO), toolkit.session_options(REPO)
    return {
        "source": toolkit.render(labs, options, studio=False),
        "studio": toolkit.render(labs, options, studio=True),
    }


def test_the_docs_page_is_the_current_rendering():
    assert PAGE.read_text(encoding="utf-8") == pages()["source"], RERENDER


@pytest.mark.parametrize("kind", ["source", "studio"])
def test_every_shortcut_is_on_the_page_with_its_line_and_sql(kind):
    page = pages()[kind]
    shared = toolkit.queries(COMMON_TEXT)
    assert set(shared) == {"sessions", "waits", "blockers", "longest", "statements"}
    for lab in toolkit.LABS:
        text = rc_text(lab)
        sql = {**shared, **toolkit.queries(text)}
        listed = [n for n, _ in toolkit.help_entries(text) if n.startswith(":")]
        assert sorted(listed) == sorted([":help", *(f":{n}" for n in sql)]), lab.folder
        for name, shows in toolkit.help_entries(text):
            if name.startswith(":"):
                cells = [
                    cell_text(line)
                    for line in page.splitlines()
                    if line.startswith(f"| `{name}` | ")
                ]
                assert shows in cells, (lab.folder, name)
        for name, statement in sql.items():
            assert toolkit.format_sql(statement) in page, (lab.folder, name)


def test_every_lab_lists_help_and_the_watch_hint():
    for lab in toolkit.LABS:
        entries = toolkit.help_entries(rc_text(lab))
        assert (":help", "Print this list again") in entries
        assert any(name == toolkit.WATCH for name, _ in entries), lab.folder


def test_formatting_changes_only_whitespace():
    sql = dict(toolkit.queries(COMMON_TEXT))
    for lab in toolkit.LABS:
        sql.update({f"{lab.folder}:{k}": v for k, v in toolkit.queries(rc_text(lab)).items()})
    assert len(sql) > 20
    for statement in sql.values():
        shown = toolkit.format_sql(statement)
        assert " ".join(shown.split()) == " ".join(statement.split())


def test_a_shortcut_without_a_help_line_is_refused():
    lab = toolkit.LABS[0]
    text = rc_text(lab) + "\n\\set extra 'SELECT 1;'\n"
    with pytest.raises(ValueError, match="extra"):
        toolkit.lab_toolkit(lab, text, COMMON_TEXT)


def test_a_help_line_without_a_shortcut_is_refused():
    lab = toolkit.LABS[1]
    broken = re.sub(r"^\\set payouts .*$", "", rc_text(lab), flags=re.MULTILINE)
    with pytest.raises(ValueError, match="payouts"):
        toolkit.lab_toolkit(lab, broken, COMMON_TEXT)


def test_a_lab_that_does_not_load_the_shared_file_is_refused():
    lab = toolkit.LABS[0]
    with pytest.raises(ValueError, match="psql-common"):
        toolkit.lab_toolkit(lab, rc_text(lab).replace("\\ir ../psql-common.sql", ""), COMMON_TEXT)


def test_a_shared_shortcut_must_read_the_same_in_every_lab(tmp_path):
    (tmp_path / "labs").mkdir()
    (tmp_path / "labs/psql-common.sql").write_text(COMMON_TEXT, encoding="utf-8")
    for lab in toolkit.LABS:
        folder = tmp_path / "labs" / lab.folder
        folder.mkdir()
        text = rc_text(lab)
        if lab.typed == "friday":
            text = text.replace("The oldest open transactions", "The oldest transactions")
        (folder / "psqlrc").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=":longest"):
        toolkit.load(tmp_path)


def test_the_session_facts_hold_in_the_session_and_the_banners():
    options = toolkit.session_options(REPO)
    page = pages()["source"]
    assert options["default_transaction_read_only"] == "on"
    assert "`default_transaction_read_only` is on" in page
    for key in ("statement_timeout", "lock_timeout"):
        assert toolkit.duration(options[key]) in page
    for lab in toolkit.LABS:
        text = rc_text(lab)
        assert "admin login. This session starts read-only" in text
        assert "Statements stop after 15 seconds, lock waits after 1 second." in text
        assert (REPO / "labs" / lab.folder / "inspect.sql").is_file()
        assert f"psql {lab.typed}" in page
    assert toolkit.NOT_DURING in page


def test_the_studio_page_is_an_appendix_page():
    page = pages()["studio"]
    assert page.startswith('---\ntitle: "psql toolkit"\nweight: 6\n---\n\n')
    assert toolkit.NOT_DURING in page
    assert not re.search(r"\]\((?!/)", page), "Studio resolves relative links against its content"
    assert page.count("\n::::\n") == page.count("::::expand{")


@pytest.mark.parametrize("kind", ["source", "studio"])
def test_no_shortcut_name_outside_code(kind):
    """Studio reads ``:name`` in prose as a text directive and prints "Unknown directive"."""
    assert not re.findall(r"(?<![:\\]):[A-Za-z][\w-]*", prose(pages()[kind]))


@pytest.mark.parametrize("kind", ["source", "studio"])
def test_no_em_dash_en_dash_or_middle_dot(kind):
    assert not {chr(0x2013), chr(0x2014), chr(0xB7)} & set(pages()[kind])


def test_check_mode_names_a_stale_page_and_writes_nothing(tmp_path, monkeypatch, capsys):
    labs, options = toolkit.load(REPO), toolkit.session_options(REPO)
    monkeypatch.setattr(toolkit, "ROOT", tmp_path)
    monkeypatch.setattr(toolkit, "load", lambda root=REPO: labs)
    monkeypatch.setattr(toolkit, "session_options", lambda root=REPO: options)
    doc = tmp_path / toolkit.DOC
    assert toolkit.main(["--check"]) == 1
    assert not doc.exists()
    assert toolkit.main([]) == 0
    assert toolkit.main(["--check"]) == 0
    doc.write_text(doc.read_text(encoding="utf-8").replace("`:waits`", "`:wait`"), encoding="utf-8")
    assert toolkit.main(["--check"]) == 1
    assert str(doc) in capsys.readouterr().err


def test_the_docs_index_links_the_page():
    assert "(psql-toolkit.md)" in (REPO / "docs/README.md").read_text(encoding="utf-8")
