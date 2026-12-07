"""The launcher's Lambda package is the canonical source, byte for byte, under a name it proves.

Ported from the Studio repository's ``test_editor_launcher_package.py``. The launcher's own
logic tests stay in Studio (``test_editor_launcher.py``).
"""

import base64
import hashlib
import io
import zipfile
from pathlib import Path

import pytest
from build import LAUNCHER_PACKAGE, launcher_module

STUDIO = (
    Path(__file__).resolve().parents[4]
    / "build-eval-driven-skills-for-aurora-postgresql-operations"
)
package = launcher_module()


def test_the_same_source_always_gives_the_same_bytes() -> None:
    assert package.package() == package.package()


def test_the_package_holds_only_the_canonical_module() -> None:
    with zipfile.ZipFile(io.BytesIO(package.package())) as archive:
        assert archive.namelist() == ["editor_launcher.py"]
        assert archive.read("editor_launcher.py") == package.SOURCE.read_bytes()
        assert archive.getinfo("editor_launcher.py").compress_type == zipfile.ZIP_STORED


def test_the_package_reads_the_launcher_beside_it() -> None:
    assert package.SOURCE == LAUNCHER_PACKAGE.with_name("editor_launcher.py")


def test_the_handler_loads_from_the_package() -> None:
    with zipfile.ZipFile(io.BytesIO(package.package())) as archive:
        source = archive.read("editor_launcher.py").decode()
    namespace: dict = {}
    exec(compile(source, "editor_launcher.py", "exec"), namespace)  # noqa: S102 - our own file
    assert callable(namespace["handler"])


def test_the_name_carries_the_package_hash() -> None:
    data = package.package()
    name = package.archive_name(data)
    assert package.ARCHIVE_NAME.fullmatch(name)
    assert name == f"editor-launcher-{hashlib.sha256(data).hexdigest()[:16]}.zip"
    assert package.named_for(name, data)
    assert not package.named_for(name, data + b"changed")


def test_a_changed_source_changes_the_name(tmp_path: Path) -> None:
    changed = tmp_path / "editor_launcher.py"
    changed.write_bytes(package.SOURCE.read_bytes() + b"\n# changed\n")
    assert package.archive_name(package.package(changed)) != package.archive_name(package.package())


def test_the_code_pin_is_lambda_code_sha256() -> None:
    data = package.package()
    assert package.code_sha256(data) == base64.b64encode(hashlib.sha256(data).digest()).decode()


@pytest.mark.skipif(not STUDIO.is_dir(), reason="the Studio repository is not checked out")
def test_the_launcher_is_byte_identical_to_studios() -> None:
    assert package.SOURCE.read_bytes() == (STUDIO / "scripts/editor_launcher.py").read_bytes()
    studio_zip = next((STUDIO / "assets").glob("editor-launcher-*.zip"))
    assert package.archive_name(package.package()) == studio_zip.name
