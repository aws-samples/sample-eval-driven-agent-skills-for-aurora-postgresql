"""Durable ownership and failure handling for the isolated recovery controller.

The lock never expires automatically. A dead owner is an unresolved experiment,
not permission for a second controller to overwrite its state. Only verified
cleanup followed by durable evidence releases ownership.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from botocore.exceptions import ClientError


def now() -> str:
    return datetime.now(UTC).isoformat()


def atomic_json(path: Path, value: dict) -> None:
    """Replace a local checkpoint only after its complete contents reach the disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
            temporary = handle.name
            json.dump(value, handle, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


class OwnershipError(RuntimeError):
    """Another or unresolved run owns the environment."""


class Journal:
    """S3 compare-and-swap ownership with immutable, verified receipt objects."""

    def __init__(self, client, bucket: str, runner: str, owner: str):
        self.client, self.bucket, self.owner = client, bucket, owner
        self.key = f"controller/locks/{runner}.json"

    def read(self) -> tuple[dict | None, str | None]:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=self.key)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
                return None, None
            raise
        try:
            return json.loads(response["Body"].read()), response["ETag"]
        finally:
            response["Body"].close()

    def _write(self, value: dict, etag: str | None) -> None:
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=self.key,
                Body=json.dumps(value, sort_keys=True).encode(),
                ContentType="application/json",
                ServerSideEncryption="AES256",
                **condition,
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] in (
                "PreconditionFailed",
                "ConditionalRequestConflict",
            ):
                raise OwnershipError("ownership changed during conditional write") from exc
            raise

    def adopt(self, standby_run: str, evidence: dict) -> None:
        """Initialize once after an operator verifies the legacy owner's release."""
        value, etag = self.read()
        if value is not None or etag is not None:
            raise OwnershipError("an existing lock cannot be reset by adoption")
        if not standby_run.startswith("standby-") or not evidence:
            raise OwnershipError("adoption requires observed standby and predecessor evidence")
        self._write(
            {
                "state": "RELEASED",
                "owner": "legacy-adoption",
                "cleanup": "COMPLETED",
                "standby_run_id": standby_run,
                "evidence": evidence,
                "updated_at": now(),
            },
            None,
        )

    def acquire(self, standby_run: str) -> dict:
        value, etag = self.read()
        if (
            not value
            or value.get("state") != "RELEASED"
            or value.get("cleanup") != "COMPLETED"
            or value.get("standby_run_id") != standby_run
        ):
            raise OwnershipError("runner is uninitialized, still owned, or not the cleaned standby")
        held = {
            "state": "HELD",
            "owner": self.owner,
            "predecessor": value,
            "updated_at": now(),
        }
        # Do not recursively retain every predecessor in this small lock object.
        held["predecessor"].pop("predecessor", None)
        self._write(held, etag)
        self.assert_owner()
        return held

    def assert_owner(self) -> None:
        value, _ = self.read()
        if not value or value.get("state") != "HELD" or value.get("owner") != self.owner:
            raise OwnershipError("this controller no longer owns the runner")

    def release(self, standby_run: str, receipt: dict) -> None:
        value, etag = self.read()
        if value and value.get("state") == "RELEASED" and value.get("owner") == self.owner:
            if value.get("standby_run_id") == standby_run and value.get("receipt") == receipt:
                return  # A prior conditional write succeeded before its response was lost.
        if not value or value.get("state") != "HELD" or value.get("owner") != self.owner:
            raise OwnershipError("only the current owner may release the runner")
        if not standby_run.startswith("standby-") or receipt.get("verified") is not True:
            raise OwnershipError("release requires observed cleanup and verified durable receipts")
        self._write(
            {
                "state": "RELEASED",
                "owner": self.owner,
                "cleanup": "COMPLETED",
                "standby_run_id": standby_run,
                "receipt": receipt,
                "updated_at": now(),
            },
            etag,
        )

    def publish(self, key: str, payload: bytes) -> dict:
        """Never overwrite a receipt; verify S3's returned bytes, including on retry."""
        digest = hashlib.sha256(payload).hexdigest()
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=payload,
                ServerSideEncryption="AES256",
                Metadata={"sha256": digest},
                IfNoneMatch="*",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "PreconditionFailed":
                raise
        result = self.client.get_object(Bucket=self.bucket, Key=key)
        try:
            actual = hashlib.sha256(result["Body"].read()).hexdigest()
        finally:
            result["Body"].close()
        if actual != digest or result.get("ServerSideEncryption") != "AES256":
            raise RuntimeError("durable receipt differs from the local bytes or encryption")
        return {"bucket": self.bucket, "key": key, "sha256": digest, "verified": True}


def archive_evidence(root: Path) -> bytes:
    """Archive only regular evidence files, refusing links and credential filenames."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                raise ValueError("evidence directory contains a symlink")
            if not path.is_file():
                continue
            if (
                path.name == "credentials"
                or path.name.startswith(".env")
                or path.suffix == ".properties"
            ):
                raise ValueError("credential-bearing filenames are not evidence")
            archive.add(path, arcname=str(path.relative_to(root)), recursive=False)
    return output.getvalue()


def lifecycle(
    directory: Path,
    *,
    trial: Callable[[], dict],
    cleanup: Callable[[], dict],
    publish: Callable[[], dict],
    release: Callable[[str, dict], None],
    stop: Callable[[], None],
    resume: bool = False,
) -> dict:
    """Run once; preserve uncertainty, publish before release, and stop only after durability.

    ``resume`` is the interrupted-controller path. It never repeats the agent or
    its mutations. It performs cleanup and publication using the retained state.
    A publication failure keeps the host and lock available for recovery.
    """
    checkpoint = directory / "controller-state.json"
    if checkpoint.exists() and not resume:
        raise RuntimeError("existing controller run must be finalized, never replayed")
    state = json.loads(checkpoint.read_text()) if checkpoint.exists() else {"started_at": now()}
    release_only = resume and state.get("phase") in ("RECEIPTS_DURABLE", "RELEASE_FAILED")
    if resume and state.get("phase") == "STOP_REQUESTED":
        # The previous process may have died just before dispatching the request.
        # StopInstances is idempotent; trial operations are not replayed.
        stop()
        return state
    if resume and state.get("phase") == "STOP_FAILED":
        try:
            state["phase"] = "STOP_REQUESTED"
            atomic_json(checkpoint, state)
            stop()
            state.pop("stop_error", None)
        except BaseException as exc:
            state["phase"] = "STOP_FAILED"
            state["stop_error"] = f"{type(exc).__name__}: {exc}"
        atomic_json(checkpoint, state)
        return state

    def save(phase: str) -> None:
        state.update(phase=phase, updated_at=now())
        atomic_json(checkpoint, state)

    if release_only:
        if state.get("receipt", {}).get("verified") is not True:
            raise RuntimeError("release checkpoint lacks durable evidence")
        try:
            if state.get("cleanup", {}).get("status") == "COMPLETED":
                release(state["cleanup"]["standby_run_id"], state["receipt"])
                state["ownership"] = "RELEASED"
            else:
                state["ownership"] = "HELD_FOR_REPAIR"
            save("STOP_REQUESTED")
            stop()
        except BaseException as exc:
            state["finalization_error"] = f"{type(exc).__name__}: {exc}"
            save("STOP_FAILED" if state.get("phase") == "STOP_REQUESTED" else "RELEASE_FAILED")
        return state

    if not resume:
        save("TRIAL_RUNNING")
        try:
            state["trial"] = trial()
        except BaseException as exc:
            state["trial"] = {"status": "UNCERTAIN", "error": f"{type(exc).__name__}: {exc}"}
    else:
        state.setdefault("trial", {"status": "UNCERTAIN", "error": "controller interrupted"})
    # This checkpoint is written before cleanup can make the environment healthy.
    save("TRIAL_FINISHED")
    try:
        state["cleanup"] = cleanup()
        if state["cleanup"].get("status") != "COMPLETED":
            raise RuntimeError("cleanup did not return a completion receipt")
    except BaseException as exc:
        state["cleanup"] = {"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"}
    save("CLEANUP_FINISHED")
    try:
        state["receipt"] = publish()
        if state["receipt"].get("verified") is not True:
            raise RuntimeError("receipt upload has no verified readback")
    except BaseException as exc:
        state["publication_error"] = f"{type(exc).__name__}: {exc}"
        save("PUBLICATION_FAILED")
        return state
    save("RECEIPTS_DURABLE")
    if state["cleanup"]["status"] == "COMPLETED":
        try:
            release(state["cleanup"]["standby_run_id"], state["receipt"])
            state["ownership"] = "RELEASED"
        except BaseException as exc:
            state["ownership"] = "UNRESOLVED"
            state["release_error"] = f"{type(exc).__name__}: {exc}"
            save("RELEASE_FAILED")
            return state
    else:
        state["ownership"] = "HELD_FOR_REPAIR"
    # A stop request is not a claim of a stopped instance. Verify that externally.
    save("STOP_REQUESTED")
    try:
        stop()
    except BaseException as exc:
        state["stop_error"] = f"{type(exc).__name__}: {exc}"
        save("STOP_FAILED")
    return state
