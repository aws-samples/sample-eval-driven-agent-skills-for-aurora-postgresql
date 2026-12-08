#!/usr/bin/env python3
"""Render the psql toolkit reference from the three labs' psqlrc files.

The page lists every shortcut a lab's ``psql`` session defines: what it shows (the line the
session's own ``:help`` prints) and the SQL it runs. It also says how the session opens and
what it does. Nothing is written by hand except the prose around the tables: the shortcuts, their
descriptions and their SQL come from ``labs/psql-common.sql`` and each ``labs/<NN-lab>/psqlrc``,
and the session limits come from ``workshop/live/psql_session.py``.

Usage::

    render-psql-toolkit.py                    # write docs/psql-toolkit.md
    render-psql-toolkit.py --studio-out PATH  # also write a scratch copy of the Studio page
    render-psql-toolkit.py --check [--studio-out PATH]  # exit 1 when a page is stale
"""

from __future__ import annotations

import argparse
import re
import sys
import textwrap
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = Path("docs/psql-toolkit.md")
COMMON = Path("labs/psql-common.sql")
SESSION = Path("workshop/live/psql_session.py")
CLI = ".venv/bin/python scripts/workshop.py"
WIDTH = 100
#: The sentence the Studio validator requires on any appendix page that mentions psql.
NOT_DURING = "Not while a comparison is running."
#: The help entry that is a hint about psql itself, not a shortcut.
WATCH = "\\\\watch 5"
HELP = ":help"
NOTE_PREFIX = "Incident Lab psql: "
BREAKS = ("FROM", "WHERE", "GROUP BY", "ORDER BY", "LIMIT", "UNION ALL", "JOIN")
JOIN_PREFIX = re.compile(r"(LEFT|RIGHT|INNER|CROSS|FULL)$")
SET_LINE = re.compile(r"^\s*\\set (\w+) '(.*)'$", re.MULTILINE)
HELP_ENTRY = re.compile(r"\('([^']+)', '((?:[^']|'')*)'\)")
OPTION = re.compile(r"-c (\w+)=(\S+?)(?: \"|\"|\s|$)")
# A help line that names another shortcut (":lockgraph"); Studio would read it as a directive.
SHORTCUT_REFERENCE = re.compile(r"(?<![:\\`]):([A-Za-z]\w*)")
UNITS = {"s": "seconds", "min": "minutes"}


@dataclass(frozen=True)
class Lab:
    """One lab: its folder, the name a participant types and its ``psql`` session text."""

    typed: str
    folder: str


LABS = (
    Lab("midweek", "01-midweek-munch"),
    Lab("friday", "02-friday-frenzy"),
    Lab("sunday", "03-super-bowl-sunday"),
)


@dataclass(frozen=True)
class Shortcut:
    """One named query: ``:name``, the line ``:help`` prints for it and the SQL it runs."""

    name: str
    shows: str
    sql: str
    shared: bool


@dataclass(frozen=True)
class LabToolkit:
    """A lab's title, its typed name and its shortcuts in ``:help`` order."""

    lab: Lab
    title: str
    shortcuts: tuple[Shortcut, ...]


def unquote(value: str) -> str:
    """The text of a psql single-quoted string whose quotes are doubled."""
    return value.replace("''", "'")


def definitions(text: str) -> dict[str, str]:
    """Each ``\\set name '...'`` in a psql script; the first definition of a name wins."""
    found: dict[str, str] = {}
    for name, value in SET_LINE.findall(text):
        found.setdefault(name, unquote(value))
    return found


def queries(text: str) -> dict[str, str]:
    """The named queries in a script: the variables that hold one SELECT, without ``help``."""
    return {
        name: sql
        for name, sql in definitions(text).items()
        if sql.startswith("SELECT") and name != "help"
    }


def help_entries(text: str) -> list[tuple[str, str]]:
    """The ``(shortcut, description)`` pairs in a script's ``:help`` query, in print order.

    Raises:
        ValueError: The script defines no ``help`` query.
    """
    help_sql = definitions(text).get("help")
    if help_sql is None:
        raise ValueError("psqlrc defines no help query; add \\set help '...' with each shortcut")
    return [(name, unquote(shows)) for name, shows in HELP_ENTRY.findall(help_sql)]


def lab_toolkit(lab: Lab, rc_text: str, common_text: str) -> LabToolkit:
    """Join a lab's ``:help`` lines to the SQL of the shortcuts they name.

    Raises:
        ValueError: A shortcut has no ``:help`` line, a ``:help`` line names no shortcut, or the
            lab's psqlrc does not load the shared file or name its lab.
    """
    own, shared = queries(rc_text), queries(common_text)
    entries = [(n, s) for n, s in help_entries(rc_text) if n.startswith(":")]
    listed = [name.removeprefix(":") for name, _ in entries]
    sql = {**shared, **own}
    missing_help = sorted(set(sql) - set(listed))
    unknown = sorted(set(listed) - set(sql) - {"help"})
    if missing_help or unknown or len(set(listed)) != len(listed):
        raise ValueError(
            f"{lab.folder}/psqlrc: shortcuts without a :help line {missing_help}; :help lines "
            f"without a shortcut {unknown}; each shortcut must be listed exactly once"
        )
    if "\\ir ../psql-common.sql" not in rc_text:
        raise ValueError(f"{lab.folder}/psqlrc does not load ../psql-common.sql")
    title = re.search(rf"\\echo '{NOTE_PREFIX}([^']+)'", rc_text)
    if title is None:
        raise ValueError(f"{lab.folder}/psqlrc has no \\echo '{NOTE_PREFIX}<lab title>' line")
    shortcuts = tuple(
        Shortcut(f":{n}", shows, sql.get(n, ""), n in shared)
        for n, shows in ((n.removeprefix(":"), s) for n, s in entries)
    )
    return LabToolkit(lab, title.group(1), shortcuts)


def load(root: Path = ROOT) -> tuple[LabToolkit, ...]:
    """Parse the three labs, checking that the shared shortcuts read the same in each.

    Raises:
        ValueError: A psqlrc is inconsistent, or a shared shortcut's line differs between labs.
    """
    common = (root / COMMON).read_text(encoding="utf-8")
    labs = tuple(
        lab_toolkit(lab, (root / "labs" / lab.folder / "psqlrc").read_text("utf-8"), common)
        for lab in LABS
    )
    seen: dict[str, str] = {}
    for toolkit in labs:
        for shortcut in toolkit.shortcuts:
            if shortcut.shared and seen.setdefault(shortcut.name, shortcut.shows) != shortcut.shows:
                raise ValueError(
                    f"{shortcut.name} is shared by every lab but its :help line differs in "
                    f"{toolkit.lab.folder}/psqlrc; the page prints a shared shortcut once"
                )
    return labs


def session_options(root: Path = ROOT) -> dict[str, str]:
    """The startup settings ``psql_session.PG_OPTIONS`` gives every session.

    Raises:
        ValueError: A setting the page describes is missing from the session module.
    """
    text = (root / SESSION).read_text(encoding="utf-8")
    block = text.split("PG_OPTIONS = (", 1)[1].split(")", 1)[0]
    options = dict(re.findall(r"-c (\w+)=(\w+)", block))
    needed = (
        "default_transaction_read_only",
        "statement_timeout",
        "lock_timeout",
        "idle_in_transaction_session_timeout",
        "idle_session_timeout",
    )
    if absent := [name for name in needed if name not in options]:
        raise ValueError(f"{SESSION} no longer sets {absent}; update the page's session notes")
    return options


def duration(value: str) -> str:
    """A setting such as ``15s`` or ``20min`` in words."""
    match = re.fullmatch(r"(\d+)(s|min)", value)
    if match is None:
        raise ValueError(f"cannot read the duration {value!r}")
    count, unit = int(match[1]), UNITS[match[2]]
    return f"{count} {unit[:-1] if count == 1 else unit}"


def format_sql(sql: str) -> str:
    """The statement with line breaks before its top-level clauses and in long select lists.

    Only whitespace outside quotes changes, so the text still runs as the shortcut does.
    """
    out: list[str] = []
    depth, quoted = 0, False
    for index, char in enumerate(sql):
        line = "".join(out).rsplit("\n", 1)[-1]
        if char == "'":
            quoted = not quoted
        elif not quoted:
            depth += {"(": 1, ")": -1}.get(char, 0)
        if char == " " and not quoted and depth == 0:
            rest = sql[index + 1 :]
            clause = any(rest.startswith(word + " ") for word in BREAKS)
            if clause and not JOIN_PREFIX.search(line):
                out.append("\n")
                continue
            if out and out[-1] == "," and len(line) > 60:
                out.append("\n  ")
                continue
        out.append(char)
    return "".join(out)


def wrap(text: str) -> str:
    """Wrap one paragraph at 100 characters without splitting an inline code span."""
    held = re.sub(r"`[^`]*`", lambda m: m.group(0).replace(" ", "\x00"), text)
    return textwrap.fill(held, WIDTH, break_long_words=False, break_on_hyphens=False).replace(
        "\x00", " "
    )


def paragraph(text: str, studio: bool) -> str:
    """One paragraph: a single line on Studio, wrapped in the source docs."""
    return text if studio else wrap(text)


def command(lab: Lab, tail: str = "") -> str:
    return f"{CLI} psql {lab.typed}{tail}"


def _heading(studio: bool) -> list[str]:
    if studio:
        return ['---\ntitle: "psql toolkit"\nweight: 6\n---']
    return [
        "# psql toolkit",
        "<!-- Rendered from labs/psql-common.sql, labs/*/psqlrc and "
        "workshop/live/psql_session.py\nby scripts/render-psql-toolkit.py. Edit those, then "
        "re-render. -->",
    ]


def _open(labs: Sequence[LabToolkit], studio: bool) -> list[str]:
    rows = [f"| {t.title} | `{command(t.lab)}` |" for t in labs]
    return [
        paragraph(
            "Each lab opens a `psql` session with named queries, which this page calls "
            "shortcuts. Type a shortcut such as `:sessions` and press Enter to run it. This "
            "page lists every shortcut, what it shows and the SQL it runs.",
            studio,
        ),
        "## Open a session",
        paragraph(
            "Run the command for your lab from `/workshop` in a Code Editor terminal. Open it "
            "again after you start a run, so it loads that run's ID.",
            studio,
        ),
        "\n".join(["| Lab | Command |", "|---|---|", *rows]),
        paragraph(
            f"Add `--inspect` to run the lab's `inspect.sql` once and exit, for example "
            f"`{command(labs[0].lab, ' --inspect')}`. That mode does not load the shortcuts.",
            studio,
        ),
    ]


def _session(options: dict[str, str], studio: bool) -> list[str]:
    timeouts = ", ".join(
        [
            f"statements stop after {duration(options['statement_timeout'])}",
            f"lock waits after {duration(options['lock_timeout'])}",
            f"idle transactions after {duration(options['idle_in_transaction_session_timeout'])}",
            f"an idle session after {duration(options['idle_session_timeout'])}",
        ]
    )
    bullets = [
        "**Admin login.** The session signs in as the workshop's admin login, outside AgentCore "
        "Gateway and Cedar policy. Use it to look. Make repairs with the lab's controls.",
        "**Starts read-only.** `default_transaction_read_only` is "
        f"{options['default_transaction_read_only']}, which stops writes. It does not stop "
        "`pg_terminate_backend`, and `SET` turns it off, so one wrong command can fail your lab.",
        f"**Time limits.** In this session {timeouts}.",
        f"**Help.** Type `{HELP}` to print the shortcut list again. Type `\\watch 5` after any "
        "shortcut to repeat it every 5 seconds until Ctrl+C.",
        f"**{NOT_DURING}** The session would appear in the sessions "
        "the agent reads, so `workshop.py` refuses to open it, and `--inspect` too. Use "
        f"`{CLI} watch <lab>` instead.",
        "**Bare psql.** A plain `psql` also reaches the cluster: new Code Editor terminals set "
        "`PGHOST`, `PGDATABASE` and the other `PG*` settings, and `psql` reads the password from "
        "`~/.pgpass`. It has none of the shortcuts, no read-only start and no time limits. "
        "`workshop.py` cannot refuse it, so do not open one during a comparison.",
    ]
    return [
        "## What the session does",
        "\n".join(
            wrap(f"- {item}").replace("\n", "\n  ") if not studio else f"- {item}"
            for item in bullets
        ),
    ]


def _sql_block(shortcut: Shortcut, studio: bool) -> str:
    fence = f"```sql\n{format_sql(shortcut.sql)}\n```"
    if studio:
        return f"**`{shortcut.name}`**\n\n{fence}"
    return f"### `{shortcut.name}`\n\n{fence}"


def _sql_section(shortcuts: Sequence[Shortcut], header: str, studio: bool) -> list[str]:
    blocks = [_sql_block(s, studio) for s in shortcuts if s.sql]
    if not studio:
        return blocks
    return [f'::::expand{{header="🔍 Deep dive: {header}"}}', *blocks, "::::"]


def shows_cell(shows: str) -> str:
    """The help line as a table cell, each shortcut it names as code.

    Workshop Studio reads ``:name`` in prose as a text directive and prints "Unknown directive"
    in its place; inside a code span it is plain text, as it is in the shortcut column.
    """
    return SHORTCUT_REFERENCE.sub(r"`:\1`", shows)


def _table(shortcuts: Sequence[Shortcut], with_scope: bool) -> str:
    head = "| Shortcut | What it shows |" + (" Defined in |" if with_scope else "")
    rule = "|---|---|" + ("---|" if with_scope else "")
    rows = []
    for item in shortcuts:
        scope = f" {'every lab' if item.shared else 'this lab'} |" if with_scope else ""
        rows.append(f"| `{item.name}` | {shows_cell(item.shows)} |{scope}")
    return "\n".join([head, rule, *rows])


def _shared(labs: Sequence[LabToolkit], studio: bool) -> list[str]:
    shared = [s for s in labs[0].shortcuts if s.shared]
    intro = (
        "Every lab loads these from `labs/psql-common.sql`. `:'run_id'` in a query is your "
        "run's ID, which the session passes in; with no live run it is empty and those "
        "shortcuts return no rows. Ages count from the start of the statement."
    )
    return [
        "## Shortcuts in every lab",
        paragraph(intro, studio),
        _table(shared, with_scope=False),
        *_sql_section(shared, "the SQL for the shared shortcuts", studio),
    ]


def _lab(toolkit: LabToolkit, studio: bool) -> list[str]:
    own = [s for s in toolkit.shortcuts if not s.shared]
    lead = f"Open it with `{command(toolkit.lab)}`. The shared shortcuts are listed above."
    if studio:
        route = {"midweek": "10-midweek-munch", "friday": "20-friday-frenzy"}.get(
            toolkit.lab.typed, "40-super-bowl-sunday"
        )
        lead += f" Back to the [lab guide](/{route}/#your-operator-toolkit)."
    return [
        f"## {toolkit.title}",
        paragraph(lead, studio),
        _table(toolkit.shortcuts, with_scope=True),
        *_sql_section(own, f"the SQL for {toolkit.title}", studio),
    ]


def render(labs: Sequence[LabToolkit], options: dict[str, str], *, studio: bool) -> str:
    """Render the page.

    Args:
        labs: The three labs, from ``load``.
        options: The session's startup settings, from ``session_options``.
        studio: Render the Workshop Studio page (front matter, expanders, lab-guide links)
            instead of the source page (a heading and subsections).

    Returns:
        The page, ending with one newline.
    """
    blocks = [*_heading(studio), *_open(labs, studio), *_session(options, studio)]
    blocks += _shared(labs, studio)
    for toolkit in labs:
        blocks += _lab(toolkit, studio)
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
    try:
        labs, options = load(), session_options()
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    pages = {ROOT / DOC: render(labs, options, studio=False)}
    if args.studio_out:
        pages[args.studio_out] = render(labs, options, studio=True)
    if args.check:
        stale = [
            path
            for path, text in pages.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        for path in stale:
            print(
                f"{path} differs from the rendering of the labs' psqlrc files. Re-render with "
                "scripts/render-psql-toolkit.py, then update the Studio page between its bundled-reference markers.",
                file=sys.stderr,
            )
        return 1 if stale else 0
    for path, text in pages.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
