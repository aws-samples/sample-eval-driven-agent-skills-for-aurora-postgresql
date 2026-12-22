"""Patch associations that run on a new instance at launch, and reboots seen on the host.

An account can run a State Manager association that installs patches on every new managed
instance as it first comes online, then reboots it (``RebootOption`` defaults to
``RebootIfNeeded``). The Code Editor host's setup survives that reboot: it runs as a systemd
unit that starts again on the next boot. These helpers say so before a deploy, and name the
reboot when a deploy fails anyway.
"""

import re
from typing import Any

from aws import Aws, Finding
from botocore.exceptions import ClientError

#: The SSM documents that install patches; Quick Setup patch policies are matched by name.
PATCH_DOCUMENTS = (
    "AWS-RunPatchBaseline",
    "AWS-RunPatchBaselineAssociation",
    "AWS-RunPatchBaselineWithHooks",
)
#: Tags the editor launcher gives the host (the launch template's TagSpecifications).
HOST_TAGS = {"Project": "eval-driven-aurora-skills", "Workshop": "reinvent-2026"}
SHUTDOWN = re.compile(r"\[\s*(\d+)\.\d+\] systemd-shutdown\[1\]: Rebooting\.")


def installs_and_reboots(association: dict[str, Any]) -> bool:
    """True when the association installs patches and may reboot the instance afterwards."""
    parameters = association.get("Parameters", {})
    operation: str = (parameters.get("Operation") or ["Install"])[0]
    reboot: str = (parameters.get("RebootOption") or ["RebootIfNeeded"])[0]
    return operation == "Install" and reboot != "NoReboot"


def runs_at_launch(association: dict[str, Any]) -> bool:
    """True when the association runs on a new instance, not only on its schedule.

    State Manager runs an association when a node first comes online unless
    ``ApplyOnlyAtCronInterval`` is set, which rate schedules do not support.
    """
    schedule = association.get("ScheduleExpression", "")
    return schedule.startswith("rate(") or not association.get("ApplyOnlyAtCronInterval", False)


def targets_the_host(association: dict[str, Any]) -> str:
    """``yes``, ``may`` or ``no``: whether the association's targets include the new host."""
    verdict = "no"
    for target in association.get("Targets", []):
        key, values = target.get("Key", ""), target.get("Values", [])
        if key == "InstanceIds" and "*" in values:
            return "yes"
        tag = key.removeprefix("tag:")
        if key.startswith("tag:") and HOST_TAGS.get(tag) in values:
            return "yes"
        if key == "tag-key" and any(value in HOST_TAGS for value in values):
            return "yes"
        if key.startswith("resource-groups:") or key == "ParameterValues":
            verdict = "may"
    return verdict


def is_patching(association: dict[str, Any]) -> bool:
    """True for a patch-baseline document or a Quick Setup patch policy."""
    names = f"{association.get('Name', '')} {association.get('AssociationName', '')}"
    return association.get("Name") in PATCH_DOCUMENTS or "patchpolicy" in names.lower()


def launch_patching(aws: Aws) -> list[tuple[str, str]]:
    """The patch associations that can reboot the new host at launch, with ``yes`` or ``may``."""
    found: list[tuple[str, str]] = []
    token: str | None = None
    while True:
        params: dict[str, Any] = {"NextToken": token} if token else {}
        page = aws.call("ssm", "list_associations", **params)
        for summary in page.get("Associations", []):
            if not is_patching(summary):
                continue
            description = aws.call(
                "ssm", "describe_association", AssociationId=summary["AssociationId"]
            ).get("AssociationDescription", {})
            reach = targets_the_host(description)
            if reach != "no" and installs_and_reboots(description) and runs_at_launch(description):
                label = description.get("AssociationName") or summary["AssociationId"]
                found.append((f"{label} ({description.get('Name', '')})", reach))
        token = page.get("NextToken")
        if not token:
            return found


def check_launch_patching(aws: Aws) -> Finding:
    """Warn when a patch association will reboot the host during its setup."""
    name = "patching at launch"
    if aws.dry_run:
        return Finding(name, "ok", "would look for patch associations (dry run)")
    try:
        found = launch_patching(aws)
    except ClientError as error:
        return Finding(name, "warn", f"could not list State Manager associations: {error}")
    if not found:
        return Finding(name, "ok", "no patch association runs on new instances at launch")
    shown = ", ".join(
        f"{label}{'' if reach == 'yes' else ' (if it targets the host)'}" for label, reach in found
    )
    return Finding(
        name,
        "warn",
        f"{shown} installs patches on a new instance at launch and reboots it. The host's "
        "setup resumes after that reboot, which adds a few minutes, and the host then runs "
        "packages newer than the pinned AMI. See 'Accounts that patch new instances' in "
        "docs/run-in-your-own-account.md.",
    )


def console_reboot(output: str) -> int | None:
    """Seconds after boot at which the host rebooted, read from its console, or None."""
    found = SHUTDOWN.search(output)
    return int(found[1]) if found else None


def host_reboot_note(aws: Aws, workshop_id: str) -> str:
    """A sentence naming a reboot of the Code Editor host during setup, or ``""``."""
    try:
        reservations = aws.call(
            "ec2",
            "describe_instances",
            Filters=[{"Name": "tag:Name", "Values": [f"eval-skills-{workshop_id}-editor"]}],
        ).get("Reservations", [])
        for instance in (i for r in reservations for i in r.get("Instances", [])):
            # boto3 has already decoded the service's base64.
            raw = aws.call(
                "ec2", "get_console_output", InstanceId=instance["InstanceId"], Latest=True
            ).get("Output", "")
            uptime = console_reboot(raw)
            if uptime is not None:
                found = launch_patching(aws)
                cause = (
                    (
                        "; a patch association that runs at launch: "
                        + ", ".join(label for label, _ in found)
                    )
                    if found
                    else ""
                )
                return (
                    f"The Code Editor host {instance['InstanceId']} rebooted {uptime} s after "
                    f"it started, during setup{cause}."
                )
    except (ClientError, ValueError) as error:
        return f"Could not read the Code Editor host's console: {error}"
    return ""
