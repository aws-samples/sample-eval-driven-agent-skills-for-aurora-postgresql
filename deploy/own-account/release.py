"""Give replaceable private origins and bootstrap signals a release identity.

Moved from the Workshop Studio repository's ``scripts/release_resources.py``. Hash canonical
template bytes before stamping; InfrastructureRevision still hashes the final stamped bytes.
Keeping these two hashes separate makes repeated pinning stable.
"""

import hashlib
import re
from pathlib import Path

RELEASE_TYPES = {
    "CodeEditorVpcOrigin": "AWS::CloudFront::VpcOrigin",
    "WorkshopAppVpcOrigin": "AWS::CloudFront::VpcOrigin",
    "BootstrapWaitHandle": "AWS::CloudFormation::WaitConditionHandle",
    "BootstrapWaitCondition": "AWS::CloudFormation::WaitCondition",
}
EDITOR_TEMPLATE = "eval-skills-code-editor.yml"
MAIN_TEMPLATE = "eval-skills-main.yml"


def release_logical_id(resources: dict, prefix: str) -> str:
    """Resolve exactly one stamped resource of its expected type, never a stale fallback."""
    matches = [
        name
        for name, resource in resources.items()
        if re.fullmatch(re.escape(prefix) + r"Release[0-9a-f]{16}", name)
        and resource.get("Type") == RELEASE_TYPES[prefix]
    ]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one release-specific {prefix}, found {len(matches)}")
    return str(matches[0])


def normalized_editor(text: str) -> str:
    """Strip only our generated identities, preserving every substantive template byte."""
    for prefix in RELEASE_TYPES:
        text = re.sub(r"\b" + prefix + r"(?:Release[0-9a-f]{16})?\b", prefix, text)
        if len(re.findall(r"^  " + prefix + r":$", text, re.MULTILINE)) != 1:
            raise ValueError(f"expected exactly one {prefix} resource to stamp")
    for role in ("code-editor", "agenteats"):
        pattern = r"(Name: !Sub '\$\{WorkshopId\}-" + role + r")(?:-[0-9a-f]{16})?(')"
        text, count = re.subn(pattern, r"\1\2", text)
        if count != 1:
            raise ValueError(f"expected exactly one {role} origin name to stamp")
    return text


def template_digest(templates: dict[Path, str], revision: str, checksum: str) -> str:
    """Hash the nested templates by file name and text, then the revision and checksum."""
    digest = hashlib.sha256()
    for path, text in sorted(templates.items()):
        digest.update(path.name.encode() + b"\0" + text.encode())
    digest.update(revision.encode() + checksum.encode())
    return digest.hexdigest()


def release_templates(templates_dir: Path, revision: str, checksum: str) -> dict[Path, str]:
    """Return the six nested templates, the Code Editor one stamped for this release.

    The parent template is not part of the set: its pin Defaults are placeholders.
    """
    nested = sorted(
        path for path in templates_dir.glob("eval-skills-*.yml") if path.name != MAIN_TEMPLATE
    )
    templates = {path: path.read_text() for path in nested}
    editor = templates_dir / EDITOR_TEMPLATE
    if editor not in templates:
        raise ValueError("nested Code Editor infrastructure template is missing")
    templates[editor] = normalized_editor(templates[editor])
    token = template_digest(templates, revision, checksum)[:16]
    text = templates[editor]
    for prefix in RELEASE_TYPES:
        text = re.sub(r"\b" + prefix + r"\b", prefix + "Release" + token, text)
    for role in ("code-editor", "agenteats"):
        old = "Name: !Sub '${WorkshopId}-" + role + "'"
        text = text.replace(old, old[:-1] + "-" + token + "'")
    templates[editor] = text
    return templates
