"""The lab names a participant types, and the names the code keeps.

The app calls the third lab Sunday. Its folder, JSON lab ID, environment variable and code
identifiers stay ``superbowl``, so the CLI accepts ``sunday`` and turns it into ``superbowl``
at the moment it parses the command.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence

#: A name a participant may type, and the lab ID it stands for.
ALIASES = {"sunday": "superbowl"}
#: The name the app and the CLI's help show for a lab whose ID differs.
SHOWN = {lab: name for name, lab in ALIASES.items()}


def lab_name(value: str) -> str:
    """The lab ID for a typed lab name: ``sunday`` is ``superbowl``, any other name is itself."""
    return ALIASES.get(value, value)


def shown_lab(lab: str) -> str:
    """The name participants see for lab ID ``lab``."""
    return SHOWN.get(lab, lab)


def shown_labs(labs: tuple[str, ...] | list[str]) -> str:
    """A parser's ``metavar`` for its lab argument, such as ``{midweek,friday,sunday}``."""
    return "{" + ",".join(shown_lab(lab) for lab in labs) + "}"


def choice_argument(
    allowed: Sequence[str], earlier: Mapping[str, str] | None = None
) -> Callable[[str], str]:
    """An argparse ``type`` that accepts ``allowed`` words and the ``earlier`` names of some.

    A word in ``earlier`` becomes the current word it maps to. Any other word is refused with
    a message that lists only the current words, which ``choices=`` could not do once an
    earlier name must parse but stay out of ``--help`` and the refusal.
    """
    aliases = dict(earlier or {})

    def parse(value: str) -> str:
        word = aliases.get(value, value)
        if word not in allowed:
            listed = ", ".join(allowed)
            raise argparse.ArgumentTypeError(f"invalid choice: {value!r} (choose from {listed})")
        return word

    return parse


def lab_argument(labs: Sequence[str]) -> Callable[[str], str]:
    """An argparse ``type`` for a lab: ``sunday`` is ``superbowl``, and a refusal names the
    labs as a participant types them."""
    shown = [shown_lab(lab) for lab in labs]
    accepted = choice_argument(shown + list(labs), ALIASES)

    def parse(value: str) -> str:
        try:
            lab = lab_name(accepted(value))
        except argparse.ArgumentTypeError:
            raise argparse.ArgumentTypeError(
                f"invalid choice: {value!r} (choose from {', '.join(shown)})"
            ) from None
        return lab

    return parse
