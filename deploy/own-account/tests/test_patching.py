"""Patch associations that reboot a new instance at launch, and the reboot read from its console."""

import base64

import patching
from aws import Aws
from fakes import FakeSession, client_error

#: The association that rebooted the us-east-1 proof host on 9 November 2026, as SSM describes it.
LAUNCH_PATCH = {
    "Name": "AWS-RunPatchBaseline",
    "AssociationId": "498cf04e-eda8-4a28-8563-d451f97db2f9",
    "AssociationName": "123456789012-PatchWeekly",
    "Parameters": {"Operation": ["Install"]},
    "Targets": [{"Key": "InstanceIds", "Values": ["*"]}],
    "ScheduleExpression": "rate(7 days)",
    "ApplyOnlyAtCronInterval": False,
}
#: The console lines of that reboot, 171 s after the host started.
CONSOLE = (
    "<13>Nov  9 07:42:55 eval-skills-bootstrap: line 469: 29669 Hangup  npm run build\n"
    "Cloud-init 22.2.2 received SIGTERM, exiting...\n"
    "[  171.287813] systemd-shutdown[1]: Syncing filesystems and block devices.\n"
    "[  171.288620] systemd-shutdown[1]: Rebooting.\n"
    "[  171.506109] reboot: Restarting system\n"
)


def make(responses: dict, dry_run: bool = False) -> Aws:
    session = FakeSession(responses)
    return Aws("us-east-1", "p", dry_run=dry_run, session_factory=session, say=lambda _: None)


def ssm(*associations: dict) -> dict:
    by_id = {a["AssociationId"]: a for a in associations}
    return {
        ("ssm", "list_associations"): {"Associations": list(associations)},
        ("ssm", "describe_association"): lambda AssociationId: {
            "AssociationDescription": by_id[AssociationId]
        },
    }


def test_install_with_the_default_reboot_option_reboots() -> None:
    assert patching.installs_and_reboots(LAUNCH_PATCH)
    assert not patching.installs_and_reboots(
        {**LAUNCH_PATCH, "Parameters": {"Operation": ["Scan"]}}
    )
    no_reboot = {"Operation": ["Install"], "RebootOption": ["NoReboot"]}
    assert not patching.installs_and_reboots({**LAUNCH_PATCH, "Parameters": no_reboot})


def test_only_a_cron_schedule_can_wait_for_its_interval() -> None:
    assert patching.runs_at_launch(LAUNCH_PATCH)
    rate_only = {**LAUNCH_PATCH, "ApplyOnlyAtCronInterval": True}
    assert patching.runs_at_launch(rate_only), "rate schedules cannot apply only at the interval"
    cron = {**LAUNCH_PATCH, "ScheduleExpression": "cron(0 8 ? * SUN *)"}
    assert patching.runs_at_launch(cron)
    assert not patching.runs_at_launch({**cron, "ApplyOnlyAtCronInterval": True})


def test_targets_are_matched_against_the_host_tags() -> None:
    def reach(*targets: dict) -> str:
        return patching.targets_the_host({"Targets": list(targets)})

    assert reach({"Key": "InstanceIds", "Values": ["*"]}) == "yes"
    assert reach({"Key": "tag:Project", "Values": ["eval-driven-aurora-skills"]}) == "yes"
    assert reach({"Key": "tag-key", "Values": ["Workshop"]}) == "yes"
    assert reach({"Key": "tag:Patch", "Values": ["true"]}) == "no"
    assert reach({"Key": "InstanceIds", "Values": ["i-0123456789abcdef0"]}) == "no"
    assert reach({"Key": "resource-groups:Name", "Values": ["fleet"]}) == "may"


def test_the_check_warns_about_a_launch_time_patch_association() -> None:
    finding = patching.check_launch_patching(make(ssm(LAUNCH_PATCH)))
    assert finding.status == "warn"
    assert "123456789012-PatchWeekly (AWS-RunPatchBaseline)" in finding.detail
    assert "resumes after that reboot" in finding.detail


def test_the_check_passes_when_patching_waits_for_its_schedule() -> None:
    scheduled = {
        **LAUNCH_PATCH,
        "ScheduleExpression": "cron(0 8 ? * SUN *)",
        "ApplyOnlyAtCronInterval": True,
    }
    other = {"Name": "AWS-GatherSoftwareInventory", "AssociationId": "x", "Targets": []}
    assert patching.check_launch_patching(make(ssm(scheduled, other))).status == "ok"


def test_a_quick_setup_patch_policy_is_matched_by_name() -> None:
    policy = {**LAUNCH_PATCH, "Name": "AWSQuickSetupType-PatchPolicy-Install", "AssociationId": "q"}
    assert patching.check_launch_patching(make(ssm(policy))).status == "warn"


def test_a_denied_listing_is_a_warning_not_a_failure() -> None:
    client = make({("ssm", "list_associations"): client_error("AccessDeniedException")})
    assert patching.check_launch_patching(client).status == "warn"


def test_the_console_names_the_reboot_and_its_time() -> None:
    assert patching.console_reboot(CONSOLE) == 171
    assert patching.console_reboot("cloud-init finished\n") is None


def test_a_failed_setup_names_the_reboot_and_the_association() -> None:
    responses = {
        **ssm(LAUNCH_PATCH),
        ("ec2", "describe_instances"): {
            "Reservations": [{"Instances": [{"InstanceId": "i-05fdb6218b9b42cb9"}]}]
        },
        ("ec2", "get_console_output"): {"Output": base64.b64encode(CONSOLE.encode()).decode()},
    }
    note = patching.host_reboot_note(make(responses), "efc598700")
    assert note.startswith("The Code Editor host i-05fdb6218b9b42cb9 rebooted 171 s after it")
    assert "123456789012-PatchWeekly (AWS-RunPatchBaseline)" in note


def test_a_host_that_never_rebooted_adds_nothing() -> None:
    responses = {
        ("ec2", "describe_instances"): {"Reservations": [{"Instances": [{"InstanceId": "i-1"}]}]},
        ("ec2", "get_console_output"): {"Output": base64.b64encode(b"booted\n").decode()},
    }
    assert patching.host_reboot_note(make(responses), "e1") == ""
