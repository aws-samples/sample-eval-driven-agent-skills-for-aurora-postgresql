"""Colour for a command's result words on a terminal, and nowhere else.

``paint_result`` tints only the leading word of a result line (``PASS``, ``RECOVERED``, ``FAIL``
or ``NOT PROVEN``) with the colours ``watch`` uses, and only when ``observe.use_color`` says so:
stdout is a terminal, ``NO_COLOR`` is unset and the command was not given ``--plain``. Anywhere
else the line comes back byte for byte, so the run journal, the rehearsal, tests and anything
that parses the output see plain text.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from typing import TextIO

import observe

RESULT_WORDS = re.compile(r"^((?:Your recovery check: )?)(PASS|RECOVERED|FAIL|NOT PROVEN)\b")
ROLE = {"PASS": "prompt", "RECOVERED": "prompt", "FAIL": "failure", "NOT PROVEN": "failure"}


def paint_result(
    line: str,
    *,
    plain: bool = False,
    stream: TextIO | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """The line with its leading result word coloured, or the line itself when colour is off."""
    target = stream if stream is not None else sys.stdout
    terminal = bool(getattr(target, "isatty", lambda: False)())
    if not observe.use_color(plain, terminal, os.environ if environ is None else environ):
        return line
    found = RESULT_WORDS.match(line)
    if not found:
        return line
    prefix, word = found.groups()
    paint = observe.Painter(True)
    return prefix + paint(word, ROLE[word]) + line[found.end() :]
