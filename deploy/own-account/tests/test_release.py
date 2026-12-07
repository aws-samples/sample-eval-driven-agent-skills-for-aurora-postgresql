"""Template placeholders, normalization, stamping and parity with the Studio pipeline."""

import json
import re
from pathlib import Path

import pytest
import release
from build import PIN_NAMES, TEMPLATES, load_template, parse_template

STUDIO = (
    Path(__file__).resolve().parents[4]
    / "build-eval-driven-skills-for-aurora-postgresql-operations"
)
REVISION = "a" * 40
CHECKSUM = "b" * 64


def main_parameters() -> dict:
    parameters: dict = load_template(TEMPLATES / "eval-skills-main.yml")["Parameters"]
    return parameters


def test_pin_placeholders_satisfy_each_allowed_pattern() -> None:
    parameters = main_parameters()
    for name in PIN_NAMES:
        parameter = parameters[name]
        assert re.fullmatch(parameter["AllowedPattern"], parameter["Default"]), name


def test_pin_placeholders_are_the_values_studio_replaces() -> None:
    parameters = main_parameters()
    assert parameters["SourceRevision"]["Default"] == "0" * 40
    assert parameters["SourceArchiveSha256"]["Default"] == "0" * 64
    assert parameters["InfrastructureRevision"]["Default"] == "0" * 64
    assert parameters["DiagnosticsCodeSha256"]["Default"] == "A" * 43 + "="
    assert parameters["EditorLauncherCodeSha256"]["Default"] == "A" * 43 + "="
    assert parameters["ExecutorCodeSha256"]["Default"] == "A" * 43 + "="
    assert (
        parameters["EditorLauncherArchiveName"]["Default"] == "editor-launcher-0000000000000000.zip"
    )


def test_the_editor_template_ships_normalized() -> None:
    text = (TEMPLATES / release.EDITOR_TEMPLATE).read_text()
    assert not re.search(r"Release[0-9a-f]{16}", text)
    assert not re.search(r"-(?:code-editor|agenteats)-[0-9a-f]{16}'", text)
    assert release.normalized_editor(text) == text


def test_stamping_gives_each_origin_and_signal_one_release_resource() -> None:
    stamped = release.release_templates(TEMPLATES, REVISION, CHECKSUM)
    editor = next(path for path in stamped if path.name == release.EDITOR_TEMPLATE)
    resources = parse_template(stamped[editor])["Resources"]
    for prefix in release.RELEASE_TYPES:
        assert release.release_logical_id(resources, prefix).startswith(prefix + "Release")


def test_stamping_is_stable_and_follows_the_revision() -> None:
    first = release.release_templates(TEMPLATES, REVISION, CHECKSUM)
    again = release.release_templates(TEMPLATES, REVISION, CHECKSUM)
    other = release.release_templates(TEMPLATES, "c" * 40, CHECKSUM)
    editor = TEMPLATES / release.EDITOR_TEMPLATE
    assert first == again
    assert first[editor] != other[editor]
    assert release.template_digest(first, REVISION, CHECKSUM) != release.template_digest(
        other, "c" * 40, CHECKSUM
    )


def test_the_parent_template_is_not_part_of_the_nested_set() -> None:
    names = {path.name for path in release.release_templates(TEMPLATES, REVISION, CHECKSUM)}
    assert names == {
        "eval-skills-vpc.yml",
        "eval-skills-database.yml",
        "eval-skills-agentcore.yml",
        "eval-skills-live-agent.yml",
        "eval-skills-code-editor.yml",
        "eval-skills-evaluations.yml",
    }


def test_a_template_with_a_missing_resource_is_refused() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        release.normalized_editor("Resources: {}\n")


@pytest.mark.skipif(not STUDIO.is_dir(), reason="the Studio repository is not checked out")
def test_stamping_reproduces_the_pins_studio_publishes_today() -> None:
    metadata = json.loads((STUDIO / "assets/eval-skills-source.json").read_text())
    stamped = release.release_templates(
        TEMPLATES, metadata["source_revision"], metadata["archive_sha256"]
    )
    digest = release.template_digest(
        stamped, metadata["source_revision"], metadata["archive_sha256"]
    )
    contentspec = (STUDIO / "contentspec.yaml").read_text()
    pinned = re.search(
        r'templateParameter: InfrastructureRevision\n\s+defaultValue: "([0-9a-f]{64})"', contentspec
    )
    assert pinned and digest == pinned[1]
    editor = next(path for path in stamped if path.name == release.EDITOR_TEMPLATE)
    assert stamped[editor] == (STUDIO / "assets" / release.EDITOR_TEMPLATE).read_text()


@pytest.mark.skipif(not STUDIO.is_dir(), reason="the Studio repository is not checked out")
def test_the_nested_templates_match_studios_copies() -> None:
    for path in sorted((STUDIO / "assets").glob("eval-skills-*.yml")):
        if path.name != release.EDITOR_TEMPLATE:
            assert (TEMPLATES / path.name).read_bytes() == path.read_bytes(), path.name
    assert (TEMPLATES / "README.md").read_bytes() == (STUDIO / "assets/README.md").read_bytes()


def test_the_executor_zip_is_pinned_the_way_the_diagnostics_zip_is() -> None:
    """The stack publishes a Lambda version with the reviewed CodeSha256, so any other upload
    fails the stack, and the parent passes its pin down."""
    agentcore = load_template(TEMPLATES / "eval-skills-agentcore.yml")
    parameter = agentcore["Parameters"]["ExecutorCodeSha256"]
    assert "Default" not in parameter
    assert re.fullmatch(parameter["AllowedPattern"], "A" * 43 + "=")
    check = agentcore["Resources"]["ExecutorCodeCheck"]
    assert check["Type"] == "AWS::Lambda::Version"
    assert check["Properties"]["CodeSha256"] == {"Ref": "ExecutorCodeSha256"}
    assert check["Properties"]["FunctionName"] == {"Ref": "ExecutorFunction"}
    assert agentcore["Resources"]["ExecutorTarget"]["DependsOn"] == "ExecutorCodeCheck"
    main = load_template(TEMPLATES / "eval-skills-main.yml")
    passed = main["Resources"]["AgentCoreStack"]["Properties"]["Parameters"]
    assert passed["ExecutorCodeSha256"] == {"Ref": "ExecutorCodeSha256"}
    assert (
        "ExecutorCodeSha256"
        in main["Metadata"]["AWS::CloudFormation::Interface"]["ParameterGroups"][0]["Parameters"]
    )
