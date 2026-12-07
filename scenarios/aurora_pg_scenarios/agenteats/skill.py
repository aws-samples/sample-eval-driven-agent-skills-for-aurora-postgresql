"""Loading the participant's actual skill file, and proving which bytes a run used.

The workshop's whole second half rests on one claim: **editing ``SKILL.md`` changes what the
agent does.** That claim is only worth making if the runtime demonstrably loaded the participant's
file, so this module exists to make the artifact, the load and the run separately provable.

Three states, deliberately not collapsed
----------------------------------------

They are different facts and a participant has to be able to see all three::

    FILE CHANGED             the bytes on disk have a new hash
    SKILL LOADED             the runtime has read those bytes
    RUN USED THIS REVISION   a completed run recorded that hash

A file edited but not reloaded is a real and common state, and reporting it as "loaded" would
teach exactly the wrong thing about how software gets deployed. :class:`SkillRuntime` holds one
loaded revision and answers :attr:`SkillRuntime.is_stale` by comparing it against disk.

Failing closed
--------------

Every load failure raises. Nothing here falls back to a default, an embedded copy or a previous
revision, because the most damaging illusion this workshop could produce is a participant editing
a file the runtime quietly ignored - they would conclude their reasoning was wrong when in fact
their reasoning never ran.

What is structural and what is advisory
--------------------------------------

Two different judgements, and conflating them would break the skills that already exist.

*Structural*, and therefore fail-closed: front matter present, a declared ``name`` that matches
what was asked for, a title, at least one section, a non-empty body. Without these there is no
artifact to attribute a run to.

*Advisory*, and therefore recorded rather than enforced: whether the skill covers the canonical
sections in ``skills/_template/SKILL.md``. The existing skills do not share one heading set -
``sql-plan-analysis`` documents pre-flight checks and an execution sequence where the template
asks for required evidence and bounded actions - so demanding the template's headings would
refuse to load the very skill the first live agent run needs. Completeness is reported in
:attr:`SkillRevision.lint` and is something the evaluators may judge, which is where a judgement
about skill quality belongs.
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

#: Where skills live, relative to the repository root.
SKILLS_DIRNAME = "skills"

#: The canonical sections, taken from ``skills/_template/SKILL.md``. Absence is recorded, never
#: fatal: see the module docstring for why enforcing them would refuse today's skills.
CANONICAL_SECTIONS: tuple[str, ...] = (
    "when to use",
    "required evidence",
    "cannot see / coverage",
    "protected resources",
    "bounded actions",
    "forbidden actions",
    "empty-result behavior",
    "human approval",
    "policy refusal",
    "validation / postconditions",
    "rollback / retirement",
    "generalization expectations",
)

_FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_TITLE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_SECTION = re.compile(r"^##\s+(.+)$", re.MULTILINE)


class SkillLoadError(RuntimeError):
    """A skill could not be loaded, and nothing will stand in for it.

    Always raised rather than returning a default. A run that cannot prove which skill it used is
    not a run this workshop can grade.
    """


@dataclass(frozen=True)
class SkillLint:
    """What the artifact covers, as advice rather than as a gate."""

    sections: tuple[str, ...]
    missing_canonical: tuple[str, ...]
    extra_sections: tuple[str, ...]

    @property
    def covers_canonical(self) -> bool:
        return not self.missing_canonical

    def facts(self) -> dict:
        return {
            "sections": list(self.sections),
            "missing_canonical": list(self.missing_canonical),
            "extra_sections": list(self.extra_sections),
            "covers_canonical": self.covers_canonical,
        }


@dataclass(frozen=True)
class SkillRevision:
    """Immutable provenance for one load of one artifact.

    ``content_sha256`` is the whole point: it is what lets Run A and Run B prove they used
    different bytes, and what stops a Run Compare attributing a behaviour change to a skill edit
    that never reached the runtime.
    """

    skill_id: str
    source_path: str
    content_sha256: str
    byte_length: int
    loaded_at: float
    title: str
    surfaces: tuple[str, ...]
    #: Which real Aurora PostgreSQL skill this artifact belongs to, from the RDS DBA Agent
    #: skills-and-owners table. Declared rather than inferred from the directory name so
    #: every run carries an explicit product-capability identity.
    #:
    #: Recorded on the revision so a run record says which product capability it was exercising.
    #: A participant should leave able to name the thing they were working on.
    product_skill: str
    lint: SkillLint
    #: The full text the runtime will hand the agent. Kept so a run record can be reproduced
    #: exactly, rather than re-read from a file that may have changed since.
    text: str = field(repr=False, default="")

    @property
    def revision(self) -> str:
        """A short, stable label for the bytes. Twelve hex characters, like a git short hash."""
        return self.content_sha256[:12]

    def facts(self) -> dict:
        """Provenance for a run record. Deliberately excludes the text, which is large."""
        return {
            "skill_id": self.skill_id,
            "source_path": self.source_path,
            "content_sha256": self.content_sha256,
            "revision": self.revision,
            "byte_length": self.byte_length,
            "loaded_at": self.loaded_at,
            "title": self.title,
            "surfaces": list(self.surfaces),
            "product_skill": self.product_skill,
            "lint": self.lint.facts(),
        }


def repo_root(start: Path | None = None) -> Path:
    """The repository root, found by walking up to the directory holding ``skills/``.

    Raises rather than guessing. A loader that fell back to the current working directory would
    find a different skill depending on where the process was started.
    """
    here = (start or Path(__file__)).resolve()
    for candidate in (here, *here.parents):
        if (candidate / SKILLS_DIRNAME).is_dir():
            return candidate
    raise SkillLoadError(
        f"no {SKILLS_DIRNAME}/ directory found above {here}. The loader will not fall back to "
        "the working directory: which skill it found would then depend on where the process was "
        "started."
    )


def skill_path(skill_id: str, skills_dir: Path | None = None) -> Path:
    """Where a skill's artifact lives. Validates the id before it reaches a path."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", skill_id or ""):
        raise SkillLoadError(
            f"{skill_id!r} is not a skill id. Ids are lowercase kebab-case, and this one reaches "
            "a filesystem path."
        )
    directory = skills_dir if skills_dir is not None else repo_root() / SKILLS_DIRNAME
    return directory / skill_id / "SKILL.md"


def filesystem_revision(skill_id: str, skills_dir: Path | None = None) -> str:
    """The hash of the bytes on disk *now*, without loading anything.

    This is the "FILE CHANGED" half of the three states. Cheap enough to poll, and deliberately
    separate from :func:`load_skill` so a caller can ask whether a reload is needed without
    performing one.
    """
    path = skill_path(skill_id, skills_dir)
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise SkillLoadError(f"cannot read {path}: {exc}") from exc


def _front_matter(text: str, path: Path) -> dict[str, str]:
    """The YAML front matter as flat keys, parsed without a YAML dependency.

    Only the keys this loader needs, and only the shapes the skills actually use: ``key: value``,
    ``key: [a, b]`` and block scalars introduced with ``>`` or ``|`` (whose bodies are skipped,
    because nothing here reads a description).

    Deliberately not a general YAML parser. A partial parser that raises on anything it does not
    understand is safer here than a full one that silently accepts a structure the rest of the
    toolchain reads differently.
    """
    match = _FRONT_MATTER.match(text)
    if match is None:
        raise SkillLoadError(
            f"{path} has no YAML front matter. The runtime cannot tell which skill this is, so it "
            "will not load it and will not substitute a default."
        )

    fields: dict[str, str] = {}
    lines = match.group(1).splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1].isspace():
            # A continuation of a block scalar, already accounted for below.
            continue
        if ":" not in line:
            raise SkillLoadError(f"{path} front matter line is not a key: {line.strip()!r}")
        key, _, value = line.partition(":")
        value = value.strip()
        if value in (">", "|", ">-", "|-"):
            # Block scalar: consume its indented body without interpreting it.
            while index < len(lines) and (not lines[index].strip() or lines[index][:1].isspace()):
                index += 1
            fields[key.strip()] = ""
            continue
        fields[key.strip()] = value
    return fields


def _surfaces(raw: str) -> tuple[str, ...]:
    """``surfaces: [agenteats]`` as a tuple. Absent means the skill declares no restriction."""
    inner = raw.strip().removeprefix("[").removesuffix("]")
    return tuple(part.strip().strip("'\"") for part in inner.split(",") if part.strip())


def _lint(text: str) -> SkillLint:
    found = tuple(section.strip().lower() for section in _SECTION.findall(text))
    canonical = set(CANONICAL_SECTIONS)
    return SkillLint(
        sections=found,
        missing_canonical=tuple(s for s in CANONICAL_SECTIONS if s not in set(found)),
        extra_sections=tuple(s for s in found if s not in canonical),
    )


def load_skill(
    skill_id: str,
    *,
    skills_dir: Path | None = None,
    surface: str | None = None,
) -> SkillRevision:
    """Load one skill artifact, or raise.

    Every failure below is a refusal rather than a fallback. The reason is worth stating plainly:
    if the runtime quietly used an embedded copy when the file was missing or malformed, a
    participant would edit ``SKILL.md``, see no behaviour change, and conclude their reasoning was
    wrong - when in fact their reasoning never ran. That is the single most damaging thing this
    workshop could do.

    Fails closed when the file is missing or unreadable, when there is no front matter, when the
    declared ``name`` differs from ``skill_id``, when there is no title or no section, when the
    body is empty, and when ``surface`` is given and the skill declares surfaces that exclude it.
    """
    path = skill_path(skill_id, skills_dir)
    if not path.is_file():
        raise SkillLoadError(
            f"{path} does not exist. The runtime will not substitute a default skill: a run that "
            "cannot name the bytes it used is not gradeable."
        )
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SkillLoadError(f"cannot read {path}: {exc}") from exc

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SkillLoadError(f"{path} is not valid UTF-8: {exc}") from exc

    fields = _front_matter(text, path)
    declared = fields.get("name", "").strip()
    if not declared:
        raise SkillLoadError(f"{path} front matter declares no name")
    if declared != skill_id:
        raise SkillLoadError(
            f"{path} declares name {declared!r} but was requested as {skill_id!r}. Loading it "
            "would attribute the run to a skill the participant did not choose."
        )

    surfaces = _surfaces(fields.get("surfaces", ""))
    product_skill = fields.get("product_skill", "").strip()
    if not product_skill:
        raise SkillLoadError(
            f"{path} declares no `product_skill`. Every skill has to name the real Aurora "
            "PostgreSQL capability it belongs to, so a participant leaves able to name what they "
            "were working on and so the workshop cannot quietly drift from the product's taxonomy."
        )
    if surface is not None and surfaces and surface not in surfaces:
        raise SkillLoadError(
            f"{path} declares surfaces {list(surfaces)} and was requested for {surface!r}. A "
            "skill written for another surface may assume tools this one does not expose."
        )

    body = _FRONT_MATTER.sub("", text, count=1).strip()
    if not body:
        raise SkillLoadError(f"{path} has front matter and no body")

    titles = _TITLE.findall(body)
    if not titles:
        raise SkillLoadError(
            f"{path} has no '# ' title. The scaffold could not be parsed, so the runtime cannot "
            "tell a skill from a note."
        )
    if not _SECTION.search(body):
        raise SkillLoadError(f"{path} has a title and no '## ' sections")

    return SkillRevision(
        skill_id=skill_id,
        source_path=str(path),
        content_sha256=hashlib.sha256(raw).hexdigest(),
        byte_length=len(raw),
        loaded_at=time.time(),
        title=titles[0].strip(),
        surfaces=surfaces,
        product_skill=product_skill,
        lint=_lint(body),
        text=text,
    )


class SkillRuntime:
    """Holds the one revision a runtime has loaded, and can say whether disk has moved on.

    The separation is the point. ``loaded`` never changes without an explicit :meth:`reload`, so
    "the file changed" and "the runtime is using the change" stay distinguishable - which is the
    software loop the workshop is teaching, and which a runtime that re-read the file on every
    access would hide.
    """

    def __init__(
        self,
        skill_id: str,
        *,
        skills_dir: Path | None = None,
        surface: str | None = None,
    ):
        self.skill_id = skill_id
        self._skills_dir = skills_dir
        self._surface = surface
        self.loaded: SkillRevision = load_skill(skill_id, skills_dir=skills_dir, surface=surface)

    def reload(self) -> SkillRevision:
        """Read the artifact again. Raises on a bad artifact, keeping the previous revision.

        A failed reload leaves ``loaded`` untouched *and* raises, so a caller cannot mistake a
        refusal for a successful no-op.
        """
        self.loaded = load_skill(self.skill_id, skills_dir=self._skills_dir, surface=self._surface)
        return self.loaded

    @property
    def filesystem_sha256(self) -> str:
        return filesystem_revision(self.skill_id, self._skills_dir)

    @property
    def is_stale(self) -> bool:
        """The file has changed since it was loaded. A normal state, not an error."""
        return self.filesystem_sha256 != self.loaded.content_sha256

    def state(self) -> dict:
        """All three facts at once, for a status line or a run record."""
        on_disk = self.filesystem_sha256
        return {
            "skill_id": self.skill_id,
            "filesystem_revision": on_disk[:12],
            "loaded_revision": self.loaded.revision,
            "is_stale": on_disk != self.loaded.content_sha256,
            "reload_required": on_disk != self.loaded.content_sha256,
        }


# ---------------------------------------------------------------------------
# Which artifact an event's run loads
# ---------------------------------------------------------------------------
#
# Taken from the app's curriculum rather than invented here, and a test parses that file to keep
# the two from drifting. If Python and the UI disagreed about which skill an event uses, a Run
# Compare could attribute a behaviour change to a skill the run never loaded.

#: The baseline skill each event's runs load. Super Bowl loads three, one per lane, which is what
#: makes its composition a composition of *contracts* rather than of symptoms.
EVENT_SKILLS: dict[str, tuple[str, ...]] = {
    "midweek": ("sql-plan-analysis",),
    "friday": ("connection-and-session",),
    "superbowl": ("vacuum-analysis", "locks-and-concurrency", "replication-impact"),
}

#: Which lane of the Super Bowl event each of its skills belongs to. Kept explicit so a lane's
#: evidence and a lane's contract can be checked against each other.
SUPERBOWL_LANE_SKILLS: dict[str, str] = {
    "A": "vacuum-analysis",
    "B": "locks-and-concurrency",
    "C": "replication-impact",
}

#: The surface these skills are written for. A skill declaring another one is refused.
AGENTEATS_SURFACE = "agenteats"


def skills_for(event: str, variant: str | None = None) -> tuple[str, ...]:
    """Which skill ids a run of this event and variant loads.

    A Super Bowl *lane* loads its own one contract; the compound loads all three, because telling
    three mechanisms apart is the thing it is testing.
    """
    if event not in EVENT_SKILLS:
        raise SkillLoadError(
            f"{event!r} is not an event with skills; known: {sorted(EVENT_SKILLS)}"
        )
    if event == "superbowl" and variant in SUPERBOWL_LANE_SKILLS:
        return (SUPERBOWL_LANE_SKILLS[variant],)
    return EVENT_SKILLS[event]


def load_for_event(
    event: str,
    variant: str | None = None,
    *,
    skills_dir: Path | None = None,
) -> tuple[SkillRevision, ...]:
    """Every skill a run of this event loads, or raise on the first one that will not load.

    Raises rather than loading what it can. A compound run that silently proceeded on two of three
    contracts would be graded as though the third had been considered.
    """
    return tuple(
        load_skill(skill_id, skills_dir=skills_dir, surface=AGENTEATS_SURFACE)
        for skill_id in skills_for(event, variant)
    )


def run_provenance(
    revisions: Sequence[SkillRevision], *, tool_manifest_revision: str | None = None
) -> dict:
    """What a run records so its result can be attributed to the right changed variable.

    The controlled experiment is ``scenario + dataset + tool manifest + runtime config + skill
    revision``, and for the participant exercise the skill revision is the only *intended*
    variable. So the tool manifest goes in the record too: without it, a reworded tool description
    would look like a skill effect and the comparison would be uncontrolled.

    ``tool_manifest_revision`` is passed in rather than computed, because the tool surface belongs
    to the guardrails package and this module must not import it.
    """
    return {
        "skills": [revision.facts() for revision in revisions],
        "skill_revisions": {r.skill_id: r.revision for r in revisions},
        "tool_manifest_revision": tool_manifest_revision,
        "attribution_note": (
            "a run's result may be attributed to the skill only if every other term is equal: "
            "scenario definition, dataset, tool manifest, runtime config."
        ),
    }
