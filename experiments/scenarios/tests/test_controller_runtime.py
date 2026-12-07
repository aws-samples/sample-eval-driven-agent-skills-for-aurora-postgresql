"""Adversarial lifecycle cases: ownership, durability, interruption and shutdown."""

import hashlib
import io
import json

import pytest
from botocore.exceptions import ClientError
from controller_runtime import Journal, OwnershipError, archive_evidence, lifecycle


class S3:
    def __init__(self):
        self.objects = {}

    def get_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        payload, encryption = self.objects[Key]
        return {
            "Body": io.BytesIO(payload),
            "ETag": hashlib.sha256(payload).hexdigest(),
            "ServerSideEncryption": encryption,
        }

    def put_object(self, *, Key, Body, ServerSideEncryption, **kwargs):
        prior = self.objects.get(Key)
        etag = hashlib.sha256(prior[0]).hexdigest() if prior else None
        if (kwargs.get("IfNoneMatch") == "*" and prior) or (
            "IfMatch" in kwargs and kwargs["IfMatch"] != etag
        ):
            raise ClientError({"Error": {"Code": "PreconditionFailed"}}, "PutObject")
        self.objects[Key] = (Body, ServerSideEncryption)


def initialized():
    s3 = S3()
    journal = Journal(s3, "test", "runner", "owner-a")
    journal.adopt("standby-prior", {"previous_batch": "finished"})
    return s3, journal


def test_missing_marker_never_self_authorizes():
    with pytest.raises(OwnershipError):
        Journal(S3(), "test", "runner", "owner").acquire("standby-prior")


def test_stale_marker_and_second_owner_cannot_acquire():
    s3, journal = initialized()
    with pytest.raises(OwnershipError):
        journal.acquire("standby-other")
    journal.acquire("standby-prior")
    with pytest.raises(OwnershipError):
        Journal(s3, "test", "runner", "owner-b").acquire("standby-prior")
    with pytest.raises(OwnershipError):
        Journal(s3, "test", "runner", "owner-b").release("standby-next", {"verified": True})


def test_held_lock_cannot_be_reset_by_adoption():
    _, journal = initialized()
    journal.acquire("standby-prior")
    with pytest.raises(OwnershipError):
        journal.adopt("standby-prior", {"claim": "healthy"})


def test_conditional_write_rejects_racing_controller():
    s3, journal = initialized()
    other = Journal(s3, "test", "runner", "owner-b")
    stale_value, stale_etag = other.read()
    journal.acquire("standby-prior")
    with pytest.raises(OwnershipError):
        other._write({**stale_value, "state": "HELD", "owner": "owner-b"}, stale_etag)


def test_release_requires_verified_receipt_and_allows_idempotent_confirmation():
    _, journal = initialized()
    journal.acquire("standby-prior")
    with pytest.raises(OwnershipError):
        journal.release("standby-next", {"verified": False})
    receipt = {"verified": True, "sha256": "abc"}
    journal.release("standby-next", receipt)
    journal.release("standby-next", receipt)
    with pytest.raises(OwnershipError):
        journal.assert_owner()


def test_publish_retries_identical_bytes_and_rejects_overwrite():
    _, journal = initialized()
    receipt = journal.publish("receipt", b"original")
    assert receipt["verified"]
    assert journal.publish("receipt", b"original") == receipt
    with pytest.raises(RuntimeError):
        journal.publish("receipt", b"replacement")


def test_encryption_is_verified_on_readback():
    s3, journal = initialized()
    s3.objects["receipt"] = (b"same", None)
    with pytest.raises(RuntimeError):
        journal.publish("receipt", b"same")


@pytest.mark.parametrize("name", [".env", ".env.local", "credentials", "worker.properties"])
def test_archive_refuses_credential_filenames(tmp_path, name):
    (tmp_path / name).write_text("not a real credential")
    with pytest.raises(ValueError):
        archive_evidence(tmp_path)


def test_archive_refuses_links_outside_evidence(tmp_path):
    (tmp_path / "linked").symlink_to("/does-not-exist")
    with pytest.raises(ValueError):
        archive_evidence(tmp_path)


def actions(tmp_path, failure=None):
    calls = []

    def action(name, result):
        def invoke(*args):
            calls.append(name)
            if name == "cleanup":
                checkpoint = json.loads((tmp_path / "controller-state.json").read_text())
                assert checkpoint["phase"] == "TRIAL_FINISHED"
                assert "trial" in checkpoint
            if failure == name:
                raise ConnectionError(f"injected {name} failure")
            return result

        return invoke

    return calls, {
        "trial": action("trial", {"status": "PASS"}),
        "cleanup": action("cleanup", {"status": "COMPLETED", "standby_run_id": "standby-next"}),
        "publish": action("publish", {"verified": True}),
        "release": action("release", None),
        "stop": action("stop", None),
    }


def test_success_orders_durability_before_release_and_stop(tmp_path):
    calls, adapters = actions(tmp_path)
    state = lifecycle(tmp_path, **adapters)
    assert calls == ["trial", "cleanup", "publish", "release", "stop"]
    assert state["phase"] == "STOP_REQUESTED"


@pytest.mark.parametrize("failure", ["trial", "cleanup", "publish", "release", "stop"])
def test_each_failure_has_a_distinct_recoverable_state(tmp_path, failure):
    calls, adapters = actions(tmp_path, failure)
    state = lifecycle(tmp_path, **adapters)
    if failure == "trial":
        assert state["trial"]["status"] == "UNCERTAIN"
        assert calls[-1] == "stop"
    elif failure == "cleanup":
        assert state["ownership"] == "HELD_FOR_REPAIR"
        assert "release" not in calls
    elif failure == "publish":
        assert state["phase"] == "PUBLICATION_FAILED"
        assert "release" not in calls and "stop" not in calls
    elif failure == "release":
        assert state["phase"] == "RELEASE_FAILED"
        assert "stop" not in calls
    else:
        assert state["phase"] == "STOP_FAILED"


def test_interrupted_process_finalizes_without_repeating_agent(tmp_path):
    (tmp_path / "controller-state.json").write_text(json.dumps({"phase": "TRIAL_RUNNING"}))
    calls, adapters = actions(tmp_path)
    state = lifecycle(tmp_path, resume=True, **adapters)
    assert "trial" not in calls
    assert state["trial"]["status"] == "UNCERTAIN"
    assert state["phase"] == "STOP_REQUESTED"


def test_failed_stop_retries_only_idempotent_stop(tmp_path):
    calls, adapters = actions(tmp_path, "stop")
    lifecycle(tmp_path, **adapters)
    calls, adapters = actions(tmp_path)
    state = lifecycle(tmp_path, resume=True, **adapters)
    assert calls == ["stop"]
    assert state["phase"] == "STOP_REQUESTED"


def test_uncertain_release_retries_release_without_cleaning_a_possible_new_owner(tmp_path):
    _, adapters = actions(tmp_path, "release")
    lifecycle(tmp_path, **adapters)
    calls, adapters = actions(tmp_path)
    state = lifecycle(tmp_path, resume=True, **adapters)
    assert calls == ["release", "stop"]
    assert state["phase"] == "STOP_REQUESTED"


def test_existing_run_cannot_repeat_mutations(tmp_path):
    _, adapters = actions(tmp_path)
    lifecycle(tmp_path, **adapters)
    calls, adapters = actions(tmp_path)
    with pytest.raises(RuntimeError):
        lifecycle(tmp_path, **adapters)
    assert calls == []


@pytest.mark.parametrize("value", ["true", 1, None, [], False])
def test_release_requires_a_boolean_verified_receipt(value):
    _, journal = initialized()
    journal.acquire("standby-prior")
    with pytest.raises(OwnershipError):
        journal.release("standby-next", {"verified": value})


def test_crash_after_publishing_failed_cleanup_keeps_lock_and_only_stops(tmp_path):
    (tmp_path / "controller-state.json").write_text(
        json.dumps(
            {
                "phase": "RECEIPTS_DURABLE",
                "trial": {"status": "UNCERTAIN"},
                "cleanup": {"status": "FAILED"},
                "receipt": {"verified": True},
            }
        )
    )
    calls, adapters = actions(tmp_path)
    state = lifecycle(tmp_path, resume=True, **adapters)
    assert calls == ["stop"]
    assert state["ownership"] == "HELD_FOR_REPAIR"
    assert state["phase"] == "STOP_REQUESTED"


def test_stop_retry_publishes_current_requested_state(tmp_path):
    _, adapters = actions(tmp_path, "stop")
    lifecycle(tmp_path, **adapters)

    def stop():
        state = json.loads((tmp_path / "controller-state.json").read_text())
        assert state["phase"] == "STOP_REQUESTED"

    _, adapters = actions(tmp_path)
    adapters["stop"] = stop
    lifecycle(tmp_path, resume=True, **adapters)
