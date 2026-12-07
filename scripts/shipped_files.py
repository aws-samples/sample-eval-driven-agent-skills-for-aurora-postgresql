"""Put back a shipped file a participant deleted, from the host's read-only source archive.

An event host unpacks the source bundle (a zip of this repository) into ``/workshop`` and keeps
the checksummed archive, read-only and root-owned, outside it. ``workshop.py init <lab>`` calls
this module to restore what is missing; ``status`` calls it to name what is missing.

It uses only the standard library, so ``workshop.py`` can run it before it imports the shared
files it may have to restore.

What it restores for a lab, and nothing else:

* the lab's own folder, ``labs/<NN-lab>/``;
* ``labs/psql-common.sql``, which the lab's ``psqlrc`` reads, and ``labs/fast-track.json``, which
  the backend's fast track reads (without it fast track cannot run);
* the shared files every lab command imports: ``workshop/exercises/``, ``workshop/labs/``,
  ``workshop/live/`` and the ``backend/workshop_backend/`` modules ``workshop.py`` imports;
* any other file the lab's ``lab.json`` binds by path (the rubric, the qualification report and
  the comparison skill).

It never overwrites a file that exists and never restores anything under ``my-work/``. It reads
the archive's file list first, which is cheap; only when something is missing does it verify the
archive (checksum against the pin, release against the tree's, every path inside the repository)
and refuse one that fails. A complete tree never hashes the archive and never stops on it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
import zipfile
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import NoReturn

#: How a participant runs ``init`` from ``/workshop``, as ``workshop.py`` prints it.
INIT_COMMAND = ".venv/bin/python scripts/workshop.py init"
ARCHIVE_SETTING = "WORKSHOP_SOURCE_ARCHIVE"
PIN_SETTING = "WORKSHOP_SOURCE_ARCHIVE_SHA256"
#: The release the kept archive was built from, recorded beside its path and pin.
REVISION_SETTING = "WORKSHOP_SOURCE_ARCHIVE_REVISION"
#: Where bootstrap records the tree's release, and the same value in ``.env``.
TREE_REVISION_FILE = ".source-revision"
TREE_REVISION_SETTING = "WORKSHOP_SOURCE_REVISION"
#: Lab names a participant may type, as ``backend/workshop_backend/lab_names.py`` ``ALIASES``
#: (a test holds the two equal). Held here so the restore runs before that module can import.
LAB_ALIASES = {"sunday": "superbowl"}
#: Where an importable module of ``workshop.py`` lives.
IMPORT_ROOTS = ("backend", "workshop/exercises", "workshop/labs", "workshop/live")
#: Shared files and folders every lab's commands need, as archive paths.
SHARED = (
    "workshop/exercises/",
    "workshop/labs/",
    "workshop/live/",
    "backend/workshop_backend/",
    "labs/psql-common.sql",
    "labs/fast-track.json",
)
PARTICIPANT_WORK = "my-work/"
#: Manifest entries that bind a file by path.
MANIFEST_FILES = ("runbook", "scaffold", "reference", "reference_candidate", "rubric")
LISTED = 5
ASK = "Next: ask a facilitator."


class ArchiveError(ValueError):
    """The source archive is missing, does not match its checksum, or is unsafe to extract."""


def setting(root: Path, environ: Mapping[str, str], name: str) -> str | None:
    """A setting from the environment, else from ``root/.env`` (bootstrap renders both)."""
    if environ.get(name):
        return environ[name]
    try:
        lines = (root / ".env").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == name and value.strip():
            return value.strip().strip("'\"")
    return None


def archive_path(root: Path, environ: Mapping[str, str]) -> Path | None:
    """The archive this host keeps, or None when the host records none."""
    value = setting(root, environ, ARCHIVE_SETTING)
    return Path(value) if value else None


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def open_listing(root: Path, environ: Mapping[str, str]) -> zipfile.ZipFile | None:
    """Open the host's archive to read its file list. Nothing is hashed or trusted yet.

    Returns:
        The open archive, or None when the host records none.

    Raises:
        ArchiveError: The archive is missing or is not a zip file.
    """
    path = archive_path(root, environ)
    if path is None:
        return None
    if not path.is_file():
        raise ArchiveError(f"The saved copy of the workshop files {path} is missing. {ASK}")
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as error:
        raise ArchiveError(f"The saved copy {path} is not a zip file ({error}). {ASK}") from error


def unsafe(name: str) -> bool:
    """Whether an archive path is absolute, has a ``..`` part, a backslash or a drive letter."""
    return (
        name.startswith("/")
        or "\\" in name
        or ".." in PurePosixPath(name).parts
        or (len(name) > 1 and name[1] == ":")
    )


def verify(root: Path, environ: Mapping[str, str], archive: zipfile.ZipFile) -> None:
    """Trust the archive enough to write from it, or say why not.

    Checks the SHA-256 against the recorded pin, the archive's release against the tree's, and
    every path and entry type in it.

    Raises:
        ArchiveError: Any check fails.
    """
    path = archive_path(root, environ)
    pin = setting(root, environ, PIN_SETTING)
    if not pin:
        raise ArchiveError(
            f"The saved copy {path} has no recorded checksum, so it was not used. {ASK}"
        )
    if sha256_of(Path(str(path))) != pin.lower():
        raise ArchiveError(
            f"The saved copy {path} does not match its recorded checksum, so it was not used. {ASK}"
        )
    check_revision(root, environ)
    for info in archive.infolist():
        if unsafe(info.filename) or stat.S_ISLNK(info.external_attr >> 16):
            raise ArchiveError(
                f"The saved copy holds an unsafe path ({info.filename!r}), so it was not used. {ASK}"
            )


def check_revision(root: Path, environ: Mapping[str, str]) -> None:
    """Refuse an archive built from another release than the tree, or one of unknown release."""
    kept = setting(root, environ, REVISION_SETTING)
    tree = set()
    try:
        tree.add((root / TREE_REVISION_FILE).read_text().strip())
    except OSError:
        pass
    recorded = setting(root, environ, TREE_REVISION_SETTING)
    if recorded:
        tree.add(recorded)
    tree.discard("")
    if not kept or not tree:
        raise ArchiveError(
            "Cannot tell whether the saved copy of the workshop files matches these files, so it "
            f"was not used. {ASK}"
        )
    if tree != {kept}:
        other = sorted(tree - {kept})[0]
        raise ArchiveError(
            f"The saved copy is from release {kept[:12]} but these files are from release "
            f"{other[:12]}, so it was not used. {ASK}"
        )


def lab_folders(archive: zipfile.ZipFile) -> dict[str, str]:
    """Each lab ID in the archive and its folder, such as ``midweek`` to ``labs/01-midweek-munch/``."""
    folders = {}
    for name in archive.namelist():
        parts = PurePosixPath(name).parts
        if len(parts) == 3 and parts[0] == "labs" and parts[2] == "lab.json":
            try:
                lab = json.loads(archive.read(name))["lab"]
            except (ValueError, KeyError, TypeError):
                continue
            folders[lab] = f"labs/{parts[1]}/"
    return folders


def manifest_files(archive: zipfile.ZipFile, folder: str) -> set[str]:
    """Paths the lab's archived ``lab.json`` binds."""
    manifest = json.loads(archive.read(f"{folder}lab.json"))
    paths = set()
    for key in MANIFEST_FILES:
        entry = manifest.get(key) or {}
        paths.update(value for field, value in entry.items() if field in ("path", "qualification"))
    for entry in (manifest.get("gate") or {}).values():
        paths.add(entry.get("path", ""))
    return {path for path in paths if path}


def wanted(archive: zipfile.ZipFile, lab: str | None) -> list[str]:
    """Safe archive files that belong to ``lab`` and the shared set, in archive order."""
    prefixes = list(SHARED)
    extra: set[str] = set()
    if lab is not None:
        folder = lab_folders(archive).get(lab)
        if folder is not None:
            prefixes.append(folder)
            extra = manifest_files(archive, folder)
    names = []
    for info in archive.infolist():
        name = info.filename
        if info.is_dir() or name.startswith(PARTICIPANT_WORK) or unsafe(name):
            continue
        if name in extra or any(name.startswith(prefix) for prefix in prefixes):
            names.append(name)
    return names


def missing(root: Path, archive: zipfile.ZipFile, lab: str | None) -> list[str]:
    """The lab's shipped files that are not on disk. A dangling link counts as missing."""
    return [name for name in wanted(archive, lab) if not (root / name).exists()]


def restore(root: Path, archive: zipfile.ZipFile, names: list[str]) -> list[str]:
    """Write each named archive file that is still absent; return the paths written.

    Every destination is checked first, and nothing is written if one resolves (through a link
    or otherwise) outside ``root``. An existing file is never replaced.
    """
    base = root.resolve()
    for name in names:
        if not (base / name).resolve().is_relative_to(base):
            raise ArchiveError(
                f"{name} would be written outside {root} (a link in the way), so nothing was put back."
            )
    written = []
    for name in names:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("xb") as handle:
                handle.write(archive.read(name))
        except FileExistsError:
            continue
        mode = (archive.getinfo(name).external_attr >> 16) & 0o777
        os.chmod(target, mode or 0o644)
        written.append(name)
    return written


def listed(paths: list[str]) -> str:
    shown = ", ".join(paths[:LISTED])
    return shown if len(paths) <= LISTED else f"{shown} and {len(paths) - LISTED} more"


def no_copy_line(paths: list[str]) -> str:
    """The one line when files are gone and the computer keeps no saved copy to restore from."""
    return (
        f"MISSING: {listed(paths)}. This computer keeps no saved copy of the workshop files. "
        "Next: at an event ask a facilitator; on your own computer run git restore labs workshop."
    )


def disk_folder(root: Path, lab: str) -> Path | None:
    """The lab's folder under ``labs/`` as it is on disk, found by its ``lab.json``."""
    for path in sorted((root / "labs").glob("*/lab.json")):
        try:
            if json.loads(path.read_text()).get("lab") == lab:
                return path.parent
        except (OSError, ValueError, AttributeError):
            continue
    return None


def detectable_gap(root: Path, lab: str | None) -> list[str]:
    """What is certainly gone without an archive: the lab's manifest or a shared file."""
    gone = []
    if lab is not None and disk_folder(root, lab) is None:
        gone.append(f"the folder of the {lab} lab under labs/")
    gone += [path for path in SHARED if not (root / path).exists()]
    return gone


def _listing_or_none(root: Path, environ: Mapping[str, str]) -> zipfile.ZipFile | None:
    """The archive's file list, or None when there is none or it cannot be read."""
    try:
        return open_listing(root, environ)
    except ArchiveError:
        return None


def status_line(
    root: Path, lab: str, environ: Mapping[str, str], hint: str, name: str
) -> str | None:
    """What ``status`` prints when a shipped file of the lab is gone, else None.

    It reads the archive's file list only; it never hashes the archive.

    Args:
        root: The repository root.
        lab: The lab ID.
        environ: The process environment.
        hint: The ``init`` command line to name, such as ``... init midweek``.
        name: The lab as the participant types it.
    """
    archive = _listing_or_none(root, environ)
    if archive is None:
        return None
    with archive:
        gone = missing(root, archive, lab)
    if not gone:
        return None
    them = "it" if len(gone) == 1 else "them"
    return f"{name}: MISSING ({listed(gone)}). Next: run {hint} to put {them} back."


def restore_for_init(
    root: Path,
    lab: str | None,
    environ: Mapping[str, str],
    out: Callable[[str], None] = print,
) -> list[str]:
    """Put back the lab's missing shipped files before ``init`` reads them.

    With nothing missing this is silent whatever state the archive is in.

    Args:
        root: The repository root.
        lab: The lab ID, or None to restore only the shared files.
        environ: The process environment.
        out: Where the "Put back" lines go.

    Returns:
        The archive paths written.

    Raises:
        ArchiveError: Something is missing and the archive cannot be trusted.
    """
    try:
        archive = open_listing(root, environ)
    except ArchiveError:
        if detectable_gap(root, lab):
            raise
        return []
    if archive is None:
        gone = detectable_gap(root, lab)
        if gone:
            print(no_copy_line(gone), file=sys.stderr)
        return []
    with archive:
        gone = missing(root, archive, lab)
        if not gone:
            return []
        verify(root, environ, archive)
        written = restore(root, archive, gone)
    for name in written:
        out(f"Put back {name}")
    if written:
        out(f"Put back {len(written)} file(s). Your files in my-work/ were not touched.")
    return written


def typed_lab(argv: list[str]) -> str | None:
    """The lab ID in ``argv`` (``init`` first), parsed as the CLI's parser does: options and
    their values may come before the lab."""

    class Quiet(argparse.ArgumentParser):
        def error(self, message: str) -> NoReturn:
            raise ValueError(message)

    parser = Quiet(add_help=False)
    parser.add_argument("command")
    parser.add_argument("lab")
    for option in ("--app-url", "--case", "--only", "--workspace"):
        parser.add_argument(option)
    for flag in ("--json", "--once", "--plain", "--inspect"):
        parser.add_argument(flag, action="store_true")
    try:
        lab = parser.parse_known_args(argv)[0].lab
    except ValueError:
        return None
    return LAB_ALIASES.get(lab, lab)


def restore_before_imports(root: Path, argv: list[str], environ: Mapping[str, str]) -> None:
    """Run ``init``'s restore before ``workshop.py`` imports the shared files it may restore.

    Does nothing for any other command. Exits with code 2 and a ``STOP:`` line when something is
    missing and the archive cannot be trusted.
    """
    if argv[:1] != ["init"]:
        return
    try:
        restore_for_init(root, typed_lab(argv), environ)
    except (ArchiveError, OSError) as error:
        print(f"STOP: {error}", file=sys.stderr)
        raise SystemExit(2) from error


def module_files(module: str) -> list[str]:
    """Where an imported module's file would be, under each root ``workshop.py`` imports from."""
    parts = module.split(".")
    paths = []
    for base in IMPORT_ROOTS:
        paths.append("/".join([base, *parts]) + ".py")
        paths.append("/".join([base, *parts, "__init__.py"]))
    return paths


def import_stop(root: Path, error: ImportError, argv: list[str], environ: Mapping[str, str]) -> int:
    """Print why a command cannot start; return exit code 2.

    Names ``init`` as the fix only when the module that failed to import is a file the archive
    ships and the tree lacks. Any other ImportError (a missing package, say) is printed as is.
    """
    message = f"STOP: {error}."
    archive = _listing_or_none(root, environ)
    if archive is not None and error.name:
        with archive:
            names = set(archive.namelist())
        gone = [p for p in module_files(error.name) if p in names and not (root / p).exists()]
        if gone:
            shown = argv[1] if len(argv) > 1 and not argv[1].startswith("-") else "<lab>"
            message += f" Next: run {INIT_COMMAND} {shown} to put {gone[0]} back."
    print(message, file=sys.stderr)
    return 2
