"""The hosts boot from one pinned image and run one pinned JDK, and a test holds every copy.

The Code Editor host (arm64, Graviton) and the controller host (x86_64) name their Amazon Linux
2023 image by ID in a ``Mappings`` table per Region, never through the ``latest`` SSM alias, and
install ``java-21-amazon-corretto-devel`` at one exact package version. An AL2023 image is locked
to its release's repository, so that package version is whatever the release holds. The editor
template's bootstrap holds the pins (``AL2023_RELEASE``, ``CORRETTO_VERSION``,
``CORRETTO_RELEASE`` and ``CORRETTO_RUNTIME``); the controller host, CI and the readiness script
carry copies, and these tests fail when a copy drifts.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
EDITOR = ROOT / "deploy/templates/eval-skills-code-editor.yml"
MAIN = ROOT / "deploy/templates/eval-skills-main.yml"
CONTROLLER = ROOT / "experiments/scenarios/controller-host/controller-host.yaml"
PREVIEW = ROOT / "templates/aurora-serverless-v2.yaml"
LAUNCHER = ROOT / "deploy/editor_launcher/editor_launcher.py"
CI = ROOT / ".github/workflows/ci.yml"
IMAGE_ID = re.compile(r"ami-[0-9a-f]{17}")
SSM_ALIAS = re.compile(r"ami-amazon-linux|AWS::EC2::Image::Id|resolve:ssm")
GRAVITON = re.compile(r"^[a-z]+\d+g[a-z]*\.\w+$")


def code(path: Path) -> str:
    """The file's text without comment lines, so prose about a fix never satisfies a check."""
    lines = path.read_text().splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def template(path: Path) -> dict:
    # S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
    return yaml.load(path.read_text(), Loader=TemplateLoader)  # noqa: S506


def assigned(name: str, text: str) -> str:
    """The value a bootstrap line ``NAME=value`` gives, which must be given exactly once."""
    found = re.findall(rf"^\s+{name}=(\S+)$", text, re.MULTILINE)
    assert len(found) == 1, f"{name} is assigned {len(found)} times, not once"
    return found[0]


def jdk_pins() -> dict[str, str]:
    """The pins the editor bootstrap holds: the image release and the Corretto build."""
    text = code(EDITOR)
    return {
        name: assigned(name, text)
        for name in ("AL2023_RELEASE", "CORRETTO_VERSION", "CORRETTO_RELEASE", "CORRETTO_RUNTIME")
    }


def mapping(path: Path, key: str) -> dict[str, dict[str, str]]:
    return template(path)["Mappings"][key]


def event_regions() -> set[str]:
    return set(template(MAIN)["Mappings"]["RegionToS3Host"])


def test_the_pins_are_consistent_with_each_other():
    pins = jdk_pins()
    assert re.fullmatch(r"\d{4}\.\d+\.\d{8}", pins["AL2023_RELEASE"])
    assert re.fullmatch(r"21\.0\.\d+\.\d+\.\d+", pins["CORRETTO_VERSION"])
    assert re.fullmatch(r"\d+\.amzn2023\.\d+", pins["CORRETTO_RELEASE"])
    first, second, third, fourth, fifth = pins["CORRETTO_VERSION"].split(".")
    assert pins["CORRETTO_RUNTIME"] == f"{first}.{second}.{third}.{fourth}+{fifth}-LTS"


@pytest.mark.parametrize("path", [EDITOR, CONTROLLER, PREVIEW], ids=lambda path: path.name)
def test_no_host_resolves_its_image_from_the_latest_alias(path):
    assert not SSM_ALIAS.search(code(path)), f"{path.name} still resolves an image by alias"


def test_the_editor_host_launches_the_mapped_image():
    data = template(EDITOR)
    assert "AmiParameter" not in data["Parameters"]
    image = data["Resources"]["CodeEditorLaunchTemplate"]["Properties"]["LaunchTemplateData"][
        "ImageId"
    ]
    assert image == {"FindInMap": ["HostImage", {"Ref": "AWS::Region"}, "Arm64"]}


def test_the_controller_launches_the_mapped_image():
    data = template(CONTROLLER)
    assert "LatestAl2023Ami" not in data["Parameters"]
    image = data["Resources"]["ControllerInstance"]["Properties"]["ImageId"]
    assert image == {"FindInMap": ["HostImage", {"Ref": "AWS::Region"}, "X8664"]}


def test_the_preview_runner_launches_the_mapped_image():
    data = template(PREVIEW)
    assert "RunnerAmiId" not in data["Parameters"]
    image = data["Resources"]["ScenarioRunner"]["Properties"]["ImageId"]
    assert image == {"FindInMap": ["HostImage", {"Ref": "AWS::Region"}, "Arm64"]}


@pytest.mark.parametrize(
    ("path", "key", "arch"),
    [(EDITOR, "Arm64", "arm64"), (PREVIEW, "Arm64", "arm64"), (CONTROLLER, "X8664", "x86_64")],
    ids=["editor", "preview", "controller"],
)
def test_every_mapped_image_is_a_literal_of_the_pinned_release(path, key, arch):
    table = mapping(path, "HostImage")
    assert set(table) == event_regions()
    release = jdk_pins()["AL2023_RELEASE"]
    for region, row in table.items():
        assert IMAGE_ID.fullmatch(row[key]), f"{path.name} {region}: {row[key]!r} is no image ID"
        assert re.fullmatch(
            rf"al2023-ami-{re.escape(release)}\.0-kernel-\d+\.\d+-{arch}", row[f"{key}Name"]
        ), f"{path.name} {region}: {row[f'{key}Name']!r} is not the pinned release's {arch} image"


def test_the_own_account_tool_deploys_to_the_mapped_regions():
    source = (ROOT / "deploy/own-account/aws.py").read_text()
    regions = re.search(r"^REGIONS = \(([^)]*)\)", source, re.MULTILINE)
    assert regions, "deploy/own-account/aws.py names no REGIONS"
    assert set(re.findall(r'"([a-z0-9-]+)"', regions[1])) == set(mapping(EDITOR, "HostImage"))


def test_the_editor_host_never_falls_back_to_x86_64():
    data = template(EDITOR)
    types = [data["Parameters"]["InstanceType"]["Default"]]
    types += data["Parameters"]["InstanceType"]["AllowedValues"]
    launch = data["Resources"]["EditorInstance"]["Properties"]["InstanceTypes"]
    types += [item for item in launch if isinstance(item, str)]
    assert len(types) > 3
    assert all(GRAVITON.match(item) for item in types), f"a non-Graviton type is named: {types}"
    main_types = template(MAIN)["Parameters"]["CodeEditorInstanceType"]["AllowedValues"]
    assert all(GRAVITON.match(item) for item in main_types)
    assert "linux-arm64.tar.gz" in code(EDITOR)
    assert "x86_64" not in code(EDITOR)
    assert "InstanceTypes" in LAUNCHER.read_text()


def test_the_editor_bootstrap_installs_the_pinned_jdk_and_reads_it_back():
    text = code(EDITOR)
    assert "java-21-amazon-corretto-devel-$CORRETTO_VERSION-$CORRETTO_RELEASE" in text, (
        "the JDK install names no exact package version"
    )
    assert not re.search(r"(?<!%\{RELEASE\}' )java-21-amazon-corretto-devel(?!-\$CORRETTO)", text)
    assert "rpm -q --qf '%{VERSION}-%{RELEASE}' java-21-amazon-corretto-devel" in text
    assert 'JAVA_RUNTIME_VERSION=\\"$CORRETTO_RUNTIME\\"' in text
    assert "readlink -f" in text
    assert "rpm -q --qf '%{VERSION}' system-release" in text
    assert "/etc/dnf/vars/releasever" in text
    for message in ("Host image is Amazon Linux", "JDK package is", "is not Corretto"):
        assert re.search(rf'pin_failed "[^"]*{message}', text), f"no pin_failed names {message!r}"


def test_nothing_unlocks_the_image_release():
    for path in (EDITOR, CONTROLLER, PREVIEW):
        text = code(path)
        assert not re.search(r"--releasever|releasever=|dnf\s+\S*\s*(upgrade|update)", text), path
        assert "latest" not in re.findall(r"releasever\S*\s*(\S+)", text)


def test_the_controller_host_installs_the_same_jdk_and_reads_it_back():
    pins = jdk_pins()
    text = code(CONTROLLER)
    assert assigned("AL2023_RELEASE", text) == pins["AL2023_RELEASE"]
    assert assigned("CORRETTO_VERSION", text) == pins["CORRETTO_VERSION"]
    assert assigned("CORRETTO_RELEASE", text) == pins["CORRETTO_RELEASE"]
    assert assigned("CORRETTO_RUNTIME", text) == pins["CORRETTO_RUNTIME"]
    assert "java-21-amazon-corretto-devel-$CORRETTO_VERSION-$CORRETTO_RELEASE" in text
    assert not re.search(r"(?<!%\{RELEASE\}' )java-21-amazon-corretto-devel(?!-\$CORRETTO)", text)
    assert "rpm -q --qf '%{VERSION}-%{RELEASE}' java-21-amazon-corretto-devel" in text
    assert 'JAVA_RUNTIME_VERSION=\\"$CORRETTO_RUNTIME\\"' in text
    ready = text.index("BOOTSTRAP_COMPLETE")
    assert text.index("JAVA_RUNTIME_VERSION") < ready, "the marker is written before the read-back"


def test_ci_installs_the_same_corretto_build_and_reads_it_back():
    pins = jdk_pins()
    jobs = yaml.safe_load(CI.read_text())["jobs"]
    needs = {"python", "pg18-psycopg"}
    for name in needs:
        steps = jobs[name]["steps"]
        setup = [s for s in steps if str(s.get("uses", "")).startswith("actions/setup-java@")]
        assert len(setup) == 1, f"job {name} needs exactly one actions/setup-java step"
        assert setup[0]["with"]["distribution"] == "corretto"
        assert str(setup[0]["with"]["java-version"]) == pins["CORRETTO_VERSION"]
        asserted = [s for s in steps if s.get("name") == "Assert the pinned JDK"]
        assert len(asserted) == 1, f"job {name} never reads back the JDK it installed"
        assert f'JAVA_RUNTIME_VERSION="{pins["CORRETTO_RUNTIME"]}"' in asserted[0]["run"]
        assert "$JAVA_HOME_21_X64/release" in asserted[0]["run"]


def test_no_template_in_the_repository_names_an_unpinned_jdk_install():
    offenders = []
    for path in ROOT.glob("**/*"):
        if path.suffix not in {".yml", ".yaml", ".sh"} or ".local" in path.parts:
            continue
        if "node_modules" in path.parts or ".venv" in path.parts or not path.is_file():
            continue
        text = path.read_text(errors="ignore")
        for number, line in enumerate(text.splitlines(), 1):
            if re.search(r"(dnf|yum)\b.*java-\d+-amazon-corretto(?!-devel-\$|\S*-\d)", line):
                offenders.append(f"{path.relative_to(ROOT)}:{number}")
    assert not offenders, f"unpinned JDK installs: {offenders}"


STUBS = r"""
set -Eeuo pipefail
signal_stack() { echo "SIGNAL $1: $2"; }
rpm() {
  case "$*" in
    *system-release*) printf %s "$STUB_RELEASE" ;;
    *corretto-devel*) printf %s "$STUB_JDK" ;;
  esac
}
dnf() { echo "DNF $*"; }
readlink() { echo "$STUB_HOME/bin/javac"; }
command() { echo "$STUB_HOME/bin/javac"; }
dnf_python() { if [ -n "$STUB_EFFECTIVE" ]; then echo "$STUB_EFFECTIVE"; else return 1; fi; }
timeout() { [ "$1" = 30 ] || return 125; shift; "$@"; }
"""
GOOD_JDK = "21.0.13.1.2-1.amzn2023.1"
PINNED_RELEASE = "2023.12.20261120"


def bootstrap_block(path: Path, start: str, end: str) -> str:
    """The shell between two markers, with the interpreter that reads dnf replaced by a stub."""
    text = path.read_text()
    block = text[text.index(start) : text.index(end)]
    lines = [line.strip() for line in block.splitlines()]
    return "\n".join(lines).replace("/usr/bin/python3 -c", "dnf_python -c") + "\n"


def test_the_effective_release_read_is_bounded_and_takes_one_line():
    for path in (EDITOR, CONTROLLER):
        text = path.read_text()
        assert "timeout 30 /usr/bin/python3 -c 'import dnf;" in text, path
        assert "2>/dev/null | tail -n1 || true" in text, path


def run_block(tmp_path, block, *, release=PINNED_RELEASE, jdk=GOOD_JDK, effective="", file=None):
    """Run a bootstrap block under stubs; the override file lives under tmp_path."""
    home = tmp_path / "jdk"
    (home / "bin").mkdir(parents=True, exist_ok=True)
    (home / "bin/javac").write_text("")
    (home / "release").write_text('JAVA_RUNTIME_VERSION="21.0.13.1+2-LTS"\n')
    override = tmp_path / "releasever"
    override.unlink(missing_ok=True)
    if file is not None:
        override.write_text(file + "\n")
    script = STUBS + block.replace("/etc/dnf/vars/releasever", str(override)) + "echo PASSED\n"
    env = {
        "STUB_RELEASE": release,
        "STUB_JDK": jdk,
        "STUB_HOME": str(home),
        "STUB_EFFECTIVE": effective,
        "PATH": "/usr/bin:/bin",
    }
    return subprocess.run(  # noqa: S603 - fixed argv, a stubbed block, no shell expansion of input
        ["/bin/bash", "-c", script], capture_output=True, text=True, env=env, check=False
    )


EDITOR_BLOCK = ("# BEGIN host image and JDK pins", "# END JDK read-back")
CONTROLLER_BLOCK = ("AL2023_RELEASE=", "grep -Fxq")
CASES = [
    pytest.param({}, True, "", id="no override file, dnf reads the pinned release"),
    pytest.param({"file": PINNED_RELEASE}, True, "", id="override file with the pinned value"),
    pytest.param({"effective": "2023.12.20261030"}, False, "resolves packages", id="dnf effective"),
    pytest.param({"effective": "latest", "file": "latest"}, False, "resolves", id="latest"),
    pytest.param({"effective": ""}, True, "", id="effective unreadable, no file"),
    pytest.param(
        {"effective": "", "file": "latest"}, False, "override", id="unreadable, file latest"
    ),
    pytest.param({"release": "2023.12.20261030"}, False, "Host image", id="older image"),
    pytest.param({"jdk": "21.0.13.0.11-1.amzn2023.1"}, False, "JDK package", id="other JDK"),
]


@pytest.mark.parametrize(("kwargs", "passes", "message"), CASES)
def test_the_editor_pin_block_fails_only_on_a_real_mismatch(tmp_path, kwargs, passes, message):
    block = bootstrap_block(EDITOR, *EDITOR_BLOCK)
    kwargs = {"effective": PINNED_RELEASE, **kwargs}
    result = run_block(tmp_path, block, **kwargs)
    assert (result.returncode == 0) is passes, result.stdout + result.stderr
    assert "PASSED" in result.stdout if passes else message in result.stdout + result.stderr


@pytest.mark.parametrize(("kwargs", "passes", "message"), CASES)
def test_the_controller_pin_block_fails_only_on_a_real_mismatch(tmp_path, kwargs, passes, message):
    block = bootstrap_block(CONTROLLER, *CONTROLLER_BLOCK)
    kwargs = {"effective": PINNED_RELEASE, **kwargs}
    result = run_block(tmp_path, "set -e\n" + block, **kwargs)
    assert (result.returncode == 0) is passes, result.stdout + result.stderr
    if passes:
        assert "PASSED" in result.stdout
