"""Fail-closed target checks for every experiment script that changes AWS.

Each mutating command names the exact account and resources it expects. Any mismatch stops
it before the first call that changes state.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REGION = "us-east-1"
ACCOUNT = re.compile(r"\d{12}")
#: Every resource the experiment creates carries one of these names.
EXPERIMENT_NAME = re.compile(r"dat432-mee-[a-z0-9-]+|agenteats_mee(?:_[a-z0-9_]+)?|mee_[a-z0-9_]+")
MIN_PROTECTED_ID = 8
#: The experiment Runtime's CloudWatch log group; CloudFormation adds the alphanumeric suffix.
RUNTIME_LOG_GROUP = re.compile(
    r"/aws/bedrock-agentcore/runtimes/agenteats_mee-[A-Za-z0-9]+-DEFAULT"
)
ARCHIVE_BUCKET_PREFIX = "dat432-mee-archive-"
USER_POOL_NAME = "dat432-mee-runtime-participants"
#: ``discover.py`` writes this file under ``.local/managed-evaluation/phase0/`` when message
#: content reached a shared log group. While it exists, ``drive.py``, ``deploy.py discovery``
#: and ``discover.py`` refuse to run. The other ``deploy.py`` commands, ``preflight.py`` and
#: ``build_image.sh`` do not check it, because ``deploy.py runtime`` (which closes the trust
#: window) and the teardown must still run during a HALT.
HALT_NAME = "HALT"


class TargetMismatch(RuntimeError):
    """The live target is not the one the operator named; nothing was changed."""


def require_region(region: str | None) -> None:
    if region != REGION:
        raise TargetMismatch(f"Region {region!r} is not {REGION}; source .env first")


def require_account(expected: str, actual: str) -> None:
    if not ACCOUNT.fullmatch(expected or ""):
        raise TargetMismatch("EXPECTED_AWS_ACCOUNT_ID must be a 12-digit account ID")
    if actual != expected:
        raise TargetMismatch(f"Caller account {actual} is not the expected {expected}")


def require_equal(name: str, expected: str, actual: str) -> None:
    if not expected:
        raise TargetMismatch(f"{name} is required as an explicit target confirmation")
    if actual != expected:
        raise TargetMismatch(f"{name} is {actual!r}, not the expected {expected!r}")


def require_experiment_name(name: str) -> None:
    """Refuse a name the experiment did not choose.

    This validates the lowercase names the experiment picks, not CloudFormation-generated
    physical names, which carry uppercase suffixes.
    """
    if not EXPERIMENT_NAME.fullmatch(name):
        raise TargetMismatch(f"{name!r} is not an experiment resource name")


def require_not_protected(identifier: str, protected: str) -> None:
    """Refuse any identifier that names the rehearsal Runtime."""
    protected = (protected or "").strip()
    if len(protected) < MIN_PROTECTED_ID:
        raise TargetMismatch(
            f"PROTECTED_RUNTIME_ID is required and must be at least {MIN_PROTECTED_ID} characters"
        )
    if protected in identifier:
        raise TargetMismatch(f"{identifier!r} names the protected rehearsal Runtime")


def require_no_halt(phase0_dir: Path) -> None:
    """Refuse to run while ``phase0_dir/HALT`` records an isolation violation.

    The file is cleared only by the maintainer, after reviewing its cause, by moving it to
    ``.local/managed-evaluation/quarantine/``. An unreadable file refuses just the same.

    Args:
        phase0_dir: The experiment's ``phase0`` state folder.

    Raises:
        TargetMismatch: The file exists; the message carries its recorded reason.
    """
    path = phase0_dir / HALT_NAME
    if not path.exists():
        return
    try:
        reason = json.loads(path.read_text()).get("reason")
    except (OSError, ValueError, AttributeError):
        reason = None
    detail = reason if isinstance(reason, str) and reason else "no readable reason"
    raise TargetMismatch(
        f"{path} exists ({detail}); the maintainer reviews the cause and moves the file to "
        "quarantine/ before any experiment script runs again"
    )
