"""A deleted shipped file comes back from the host's source archive, and only then.

Each test runs the real participant CLI from a copy of the repository, with a zip of that copy
standing in for the archive bootstrap keeps outside /workshop.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TREES = ("scripts", "workshop", "labs", "backend", "experiments/scenarios")
LAB = "labs/01-midweek-munch"
INIT = ".venv/bin/python scripts/workshop.py init"
REVISION = "0123456789abcdef"


def tracked_files():
    listed = subprocess.run(  # noqa: S603 - fixed git call
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", *TREES],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout.decode()
    return [name for name in listed.split("\0") if name and (ROOT / name).is_file()]


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    base = tmp_path_factory.mktemp("template")
    repo = base / "repo"
    names = tracked_files()
    for name in names:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, repo / name)
    archive = base / "source.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        for name in names:
            bundle.write(ROOT / name, name)
        bundle.writestr("my-work/01-midweek-munch/SKILL.md", "archived copy, never restored")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    return repo, archive, digest


@pytest.fixture
def host(template, tmp_path):
    repo, archive, digest = template
    copy = tmp_path / "repo"
    shutil.copytree(repo, copy)
    kept = tmp_path / "archive" / "source.zip"
    kept.parent.mkdir()
    shutil.copy2(archive, kept)
    (copy / ".source-revision").write_text(REVISION + "\n")
    return copy, kept, digest, tmp_path / "work"


def cli(repo, work, action, lab="midweek", archive=None, pin=None, revision=REVISION, flags=()):
    # Nothing about the source release comes from the machine or from an earlier test: the host
    # under test records its own in `.source-revision`.
    env = {k: v for k, v in os.environ.items() if not k.startswith("WORKSHOP_SOURCE_")}
    if archive is not None:
        env["WORKSHOP_SOURCE_ARCHIVE"] = str(archive)
        env["WORKSHOP_SOURCE_ARCHIVE_SHA256"] = pin
        if revision is not None:
            env["WORKSHOP_SOURCE_ARCHIVE_REVISION"] = revision
    env["AGENTEATS_COMPARISON_DIR"] = str(work / ".comparisons")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [
            sys.executable,
            str(repo / "scripts/workshop.py"),
            action,
            *flags,
            lab,
            "--workspace",
            str(work),
        ],
        capture_output=True,
        text=True,
        env=env,
    )


def test_init_puts_back_a_deleted_shipped_file_byte_for_byte(host):
    repo, archive, pin, work = host
    runbook = repo / LAB / "runbook.md"
    original = runbook.read_bytes()
    runbook.unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 0, result.stderr
    assert runbook.read_bytes() == original
    assert f"Put back {LAB}/runbook.md" in result.stdout


def test_init_puts_back_the_lab_manifest_and_a_shared_file(host):
    repo, archive, pin, work = host
    manifest = repo / LAB / "lab.json"
    shared = repo / "workshop/exercises/gate.py"
    expected = (manifest.read_bytes(), shared.read_bytes())
    manifest.unlink()
    shared.unlink()
    result = cli(repo, work, "init", "midweek", archive, pin)
    assert result.returncode == 0, result.stderr
    assert (manifest.read_bytes(), shared.read_bytes()) == expected


def test_a_whole_deleted_lab_folder_comes_back(host):
    repo, archive, pin, work = host
    shutil.rmtree(repo / LAB)
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 0, result.stderr
    assert (repo / LAB / "reference/evaluator.py").is_file()


def test_the_third_lab_is_typed_sunday(host):
    repo, archive, pin, work = host
    runbook = next((repo / "labs").glob("03-*/runbook.md"))
    runbook.unlink()
    result = cli(repo, work, "init", "sunday", archive, pin)
    assert result.returncode == 0, result.stderr
    assert runbook.is_file()


def test_an_existing_edited_file_is_never_overwritten(host):
    repo, archive, pin, work = host
    runbook = repo / LAB / "eval-loop.md"
    runbook.write_text("my own notes")
    (repo / LAB / "psqlrc").unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 0, result.stderr
    assert runbook.read_text() == "my own notes"
    assert (repo / LAB / "psqlrc").is_file()


def test_nothing_under_my_work_is_restored_from_the_archive(host):
    repo, archive, pin, work = host
    assert cli(repo, work, "init", archive=archive, pin=pin).returncode == 0
    assert not (repo / "my-work").exists()
    assert "archived copy" not in (work / "01-midweek-munch/SKILL.md").read_text()


@pytest.mark.parametrize("bad", ["../escape.txt", "/abs-escape.txt", "labs/../../x.txt"])
def test_an_unsafe_archive_path_is_refused(host, bad):
    repo, archive, _, work = host
    with zipfile.ZipFile(archive, "a") as bundle:
        bundle.writestr(bad, "x")
    pin = hashlib.sha256(archive.read_bytes()).hexdigest()
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 2
    assert "unsafe path" in result.stderr
    assert not (repo / LAB / "runbook.md").exists()
    assert not (repo.parent / "escape.txt").exists()


def test_a_wrong_checksum_is_refused_and_nothing_is_written(host):
    repo, archive, _, work = host
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "init", archive=archive, pin="0" * 64)
    assert result.returncode == 2
    assert "does not match its recorded checksum" in result.stderr
    assert not (repo / LAB / "runbook.md").exists()


def test_a_missing_checksum_is_refused(host):
    repo, archive, _, work = host
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "init", archive=archive, pin="")
    assert result.returncode == 2
    assert "no recorded checksum" in result.stderr


def test_without_an_archive_init_says_so_in_one_line_and_keeps_today_behaviour(host):
    repo, _, _, work = host
    (repo / LAB / "lab.json").unlink()
    result = cli(repo, work, "init")
    assert result.returncode == 2
    assert "keeps no saved copy" in result.stderr
    assert "ask a facilitator" in result.stderr
    assert "git restore labs workshop" in result.stderr


def test_without_an_archive_a_complete_checkout_inits_silently(host):
    repo, _, _, work = host
    result = cli(repo, work, "init")
    assert result.returncode == 0
    assert "archive" not in result.stderr


def test_status_names_the_missing_shipped_file_with_the_init_hint(host):
    repo, archive, pin, work = host
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "status", archive=archive, pin=pin)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[0] == (
        f"midweek: MISSING ({LAB}/runbook.md). Next: run {INIT} midweek to put it back."
    )
    assert not (repo / LAB / "runbook.md").exists()


def test_status_names_a_missing_manifest(host):
    repo, archive, pin, work = host
    (repo / LAB / "lab.json").unlink()
    result = cli(repo, work, "status", archive=archive, pin=pin)
    assert result.returncode == 0, result.stderr
    assert f"{LAB}/lab.json" in result.stdout.splitlines()[0]


def test_a_command_stopped_by_a_missing_shared_file_points_at_init(host):
    repo, archive, pin, work = host
    (repo / "workshop/exercises/gate.py").unlink()
    result = cli(repo, work, "status", archive=archive, pin=pin)
    assert result.returncode == 2
    assert f"run {INIT} midweek to put workshop/exercises/gate.py back" in result.stderr
    assert "Traceback" not in result.stderr
    assert cli(repo, work, "init", archive=archive, pin=pin).returncode == 0
    assert (repo / "workshop/exercises/gate.py").is_file()


def test_the_archive_path_and_pin_are_read_from_the_env_file(host):
    repo, archive, pin, work = host
    (repo / ".env").write_text(
        f"WORKSHOP_SOURCE_ARCHIVE='{archive}'\nWORKSHOP_SOURCE_ARCHIVE_SHA256='{pin}'\n"
        f"WORKSHOP_SOURCE_ARCHIVE_REVISION='{REVISION}'\n"
    )
    (repo / LAB / "runbook.md").unlink()
    assert cli(repo, work, "init").returncode == 0
    assert (repo / LAB / "runbook.md").is_file()


def normal(result, work):
    return (
        result.returncode,
        result.stdout.replace(str(work), "W"),
        result.stderr.replace(str(work), "W"),
    )


def test_a_complete_tree_with_a_bad_pin_or_missing_archive_inits_exactly_as_with_none(
    host, tmp_path
):
    repo, archive, _, work = host
    plain = normal(cli(repo, work, "init"), work)
    other = tmp_path / "other"
    assert plain[0] == 0
    for kept, pin in ((archive, "0" * 64), (archive, ""), (tmp_path / "gone.zip", "0" * 64)):
        shutil.rmtree(work, ignore_errors=True)
        assert normal(cli(repo, work, "init", archive=kept, pin=pin), work) == plain
    archive.write_bytes(b"not a zip")
    shutil.rmtree(work, ignore_errors=True)
    assert normal(cli(repo, work, "init", archive=archive, pin="0" * 64), work) == plain
    assert not other.exists()


def test_a_complete_tree_with_an_archive_prints_what_no_archive_prints(host):
    repo, archive, pin, work = host
    for action in ("init", "status"):
        shutil.rmtree(work, ignore_errors=True)
        with_archive = normal(cli(repo, work, action, archive=archive, pin=pin), work)
        shutil.rmtree(work, ignore_errors=True)
        assert with_archive == normal(cli(repo, work, action), work)


def test_status_never_hashes_the_archive(host):
    repo, archive, _, work = host
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "status", archive=archive, pin="0" * 64)
    assert result.returncode == 0
    assert result.stdout.startswith(f"midweek: MISSING ({LAB}/runbook.md)")


def test_an_archive_of_another_release_is_refused(host):
    repo, archive, pin, work = host
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin, revision="fedcba9876543210")
    assert result.returncode == 2
    assert "is from release fedcba987654" in result.stderr
    assert not (repo / LAB / "runbook.md").exists()


def test_an_archive_or_tree_with_no_recorded_release_is_refused(host):
    repo, archive, pin, work = host
    (repo / LAB / "runbook.md").unlink()
    assert cli(repo, work, "init", archive=archive, pin=pin, revision=None).returncode == 2
    (repo / ".source-revision").unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 2
    assert "Cannot tell whether the saved copy" in result.stderr


def add_entry(archive, name, text="x", symlink_to=None):
    with zipfile.ZipFile(archive, "a") as bundle:
        info = zipfile.ZipInfo(name)
        if symlink_to:
            info.external_attr = (0o120777) << 16
            text = symlink_to
        bundle.writestr(info, text)
    return hashlib.sha256(archive.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    ("name", "link"),
    [("labs\\evil.txt", None), ("C:/evil.txt", None), ("labs/evil-link", "/etc/passwd")],
)
def test_backslash_drive_letter_and_symlink_entries_are_refused(host, name, link):
    repo, archive, _, work = host
    pin = add_entry(archive, name, symlink_to=link)
    (repo / LAB / "runbook.md").unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 2
    assert "unsafe path" in result.stderr
    assert not (repo / LAB / "runbook.md").exists()


def test_an_unsafe_entry_is_ignored_while_nothing_is_missing(host):
    repo, archive, _, work = host
    pin = add_entry(archive, "../escape.txt")
    assert cli(repo, work, "init", archive=archive, pin=pin).returncode == 0


def test_a_link_planted_in_the_destination_is_refused(host, tmp_path):
    repo, archive, pin, work = host
    outside = tmp_path / "outside"
    outside.mkdir()
    shutil.rmtree(repo / "workshop/live")
    (repo / "workshop/live").symlink_to(outside)
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 2
    assert "outside" in result.stderr
    assert list(outside.iterdir()) == []


def test_a_file_the_manifest_binds_comes_back(host):
    repo, archive, pin, work = host
    rubric = repo / "workshop/skill-study/midweek-live-rubric.json"
    original = rubric.read_bytes()
    rubric.unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin)
    assert result.returncode == 0, result.stderr
    assert rubric.read_bytes() == original


def test_a_backend_module_the_cli_imports_comes_back(host):
    repo, archive, pin, work = host
    journal = repo / "backend/workshop_backend/run_journal.py"
    original = journal.read_bytes()
    journal.unlink()
    assert cli(repo, work, "init", archive=archive, pin=pin).returncode == 0
    assert journal.read_bytes() == original


def test_an_import_stop_names_init_only_for_a_file_the_archive_ships(host, capsys, monkeypatch):
    repo, archive, _, _ = host
    # Prepended for this test only: left on the path, scripts/workshop.py would shadow the
    # repository's `workshop` package for every test collected after this one.
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import shipped_files

    (repo / "backend/workshop_backend/run_journal.py").unlink()
    environ = {"WORKSHOP_SOURCE_ARCHIVE": str(archive)}
    ours = ModuleNotFoundError("No module named 'workshop_backend.run_journal'")
    ours.name = "workshop_backend.run_journal"
    assert shipped_files.import_stop(repo, ours, ["status", "sunday"], environ) == 2
    assert f"run {INIT} sunday to put backend/workshop_backend/run_journal.py back" in (
        capsys.readouterr().err
    )
    theirs = ModuleNotFoundError("No module named 'fastapi'")
    theirs.name = "fastapi"
    shipped_files.import_stop(repo, theirs, ["status", "sunday"], environ)
    assert "put" not in capsys.readouterr().err


def test_a_missing_third_party_package_is_not_called_a_deleted_file(host, tmp_path):
    repo, archive, pin, work = host
    (repo / "workshop/labs/lab_lint.py").write_text("import not_a_real_package_xyz\n")
    result = cli(repo, work, "status", archive=archive, pin=pin)
    assert result.returncode == 2
    assert "not_a_real_package_xyz" in result.stderr
    assert "put" not in result.stderr


def test_init_finds_the_lab_after_options_that_come_first(host):
    repo, archive, pin, work = host
    runbook = repo / LAB / "runbook.md"
    runbook.unlink()
    result = cli(repo, work, "init", archive=archive, pin=pin, flags=("--app-url", "http://x"))
    assert result.returncode == 0, result.stderr
    assert runbook.is_file()


def test_the_typed_aliases_match_the_cli_parser(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "backend"))
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import shipped_files
    from workshop_backend.lab_names import ALIASES

    assert shipped_files.LAB_ALIASES == ALIASES


def test_status_with_no_manifest_and_no_archive_fails_clearly(host):
    repo, _, _, work = host
    (repo / LAB / "lab.json").unlink()
    result = cli(repo, work, "status")
    assert result.returncode == 2
    assert "keeps no saved copy" in result.stderr
    assert "midweek has no folder under labs/." in result.stderr


TEMPLATE = (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text()


def archive_lines():
    block = TEMPLATE.split("# BEGIN source archive keeper")[1].split("# END source archive keeper")[
        0
    ]
    printf = TEMPLATE.split('ENV_TMP"\n                printf "WORKSHOP_SOURCE_ARCHIVE=')[1]
    env_line = (
        'printf "WORKSHOP_SOURCE_ARCHIVE=' + printf.split('>> "$ENV_TMP"')[0] + '>> "$ENV_TMP"'
    )
    return block, env_line


def parameter_names():
    section = (
        TEMPLATE.split("\nParameters:\n")[1].split("\nConditions:")[0].split("\nResources:")[0]
    )
    return {
        line[2:-1]
        for line in section.splitlines()
        if line.startswith("  ") and line.endswith(":") and not line.startswith("   ")
    }


def test_the_bootstrap_archive_lines_use_only_known_parameters():
    block, env_line = archive_lines()
    used = set(re.findall(r"\$\{([A-Za-z0-9_.:]+)\}", block + env_line))
    assert used == {"SourceArchiveName", "SourceArchiveSha256", "SourceRevision"}
    assert used <= parameter_names()


def test_the_bootstrap_archive_lines_run_and_write_quoted_settings(tmp_path):
    block, env_line = archive_lines()
    for name, value in (
        ("SourceArchiveName", "eval-skills-source.zip"),
        ("SourceArchiveSha256", "ab" * 32),
        ("SourceRevision", "rev1"),
    ):
        block = block.replace("${" + name + "}", value)
        env_line = env_line.replace("${" + name + "}", value)
    log = tmp_path / "log"
    env = tmp_path / "env"
    script = (
        f'install() {{ echo "install $*" >> {log}; }}\n'
        f'sha256sum() {{ cat > {tmp_path}/check; echo "sha256sum $*" >> {log}; }}\n'
        f"SOURCE_ZIP=/tmp/z; ENV_TMP={env}\n{block}\n{env_line}\n"
    )
    done = subprocess.run(["bash", "-eu", "-c", script], capture_output=True, text=True)  # noqa: S603, S607
    assert done.returncode == 0, done.stderr
    lines = log.read_text().splitlines()
    assert lines[0] == "install -d -m 755 -o root -g root /opt/eval-skills"
    assert (
        lines[1] == "install -m 444 -o root -g root /tmp/z /opt/eval-skills/eval-skills-source.zip"
    )
    assert (
        tmp_path / "check"
    ).read_text() == f"{'ab' * 32}  /opt/eval-skills/eval-skills-source.zip\n"
    assert env.read_text().splitlines() == [
        "WORKSHOP_SOURCE_ARCHIVE='/opt/eval-skills/eval-skills-source.zip'",
        f"WORKSHOP_SOURCE_ARCHIVE_SHA256='{'ab' * 32}'",
        "WORKSHOP_SOURCE_ARCHIVE_REVISION='rev1'",
    ]
    sourced = subprocess.run(  # noqa: S603
        ["bash", "-c", f"set -a; . {env}; printf '%s' \"$WORKSHOP_SOURCE_ARCHIVE\""],  # noqa: S607
        capture_output=True,
        text=True,
    )
    assert sourced.stdout == "/opt/eval-skills/eval-skills-source.zip"
