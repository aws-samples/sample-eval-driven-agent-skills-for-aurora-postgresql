#!/usr/bin/env python3
"""Stage a bounded Friday lock probe for the hosted DBA agent, then remove it.

Adapted from the contributed Data API lock-contention harness
(experiments/upstream/friday-settlement-study/source/harness). Everything lives in one
isolated schema and one read-only login, both removed by `teardown`.

    probe.py provision   create the schema, seed rows, the read-only login and its secret
    probe.py hold        hold the payout lock with retrying checkouts behind it
    probe.py teardown    drop the login, its secret and the schema

Environment: AURORA_CLUSTER_ARN, AURORA_SECRET_ARN (an admin secret used only here),
AURORA_DATABASE, AWS_REGION. The read-only secret's ARN is printed by `provision`.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import boto3

SCHEMA = "dat432_hosted_probe"
READER = "dat432_hosted_reader"
SECRET_NAME = "dat432-hosted-reader"  # noqa: S105 - a Secrets Manager name, not a credential
TARGET = 42
SCRAM_ITERATIONS = 4096
TAGS = [{"Key": "Project", "Value": "dat432"}, {"Key": "Purpose", "Value": "hosted-agent-proof"}]

SETUP = (
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}",
    f"CREATE TABLE IF NOT EXISTS {SCHEMA}.restaurants ("
    "restaurant_id bigint PRIMARY KEY, display_name text NOT NULL, zone text NOT NULL)",
    f"CREATE TABLE IF NOT EXISTS {SCHEMA}.restaurant_payouts ("
    f"restaurant_id bigint PRIMARY KEY REFERENCES {SCHEMA}.restaurants(restaurant_id), "
    "period_start date NOT NULL, amount_cents bigint NOT NULL, "
    "payout_state text NOT NULL DEFAULT 'pending', external_payment_ref text, "
    "updated_at timestamptz NOT NULL DEFAULT now())",
    f"INSERT INTO {SCHEMA}.restaurants (restaurant_id, display_name, zone) "
    "SELECT g, 'kitchen-' || g, (ARRAY['brooklyn-south','manhattan-north','queens-east',"
    "'bronx-west','staten-central'])[1 + (g % 5)] FROM generate_series(1, 720) g "
    "ON CONFLICT (restaurant_id) DO NOTHING",
    f"INSERT INTO {SCHEMA}.restaurant_payouts (restaurant_id, period_start, amount_cents) "
    f"SELECT restaurant_id, date_trunc('week', now())::date, "
    f"500000 + (restaurant_id % 900) * 1000 FROM {SCHEMA}.restaurants "
    "ON CONFLICT (restaurant_id) DO NOTHING",
)


def scram_verifier(password: str, salt: bytes | None = None) -> str:
    """Return a PostgreSQL SCRAM-SHA-256 verifier so the plaintext never enters SQL."""
    salt = salt if salt is not None else secrets.token_bytes(16)
    salted = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, SCRAM_ITERATIONS)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def b64(value: bytes) -> str:
        return base64.b64encode(value).decode()

    return f"SCRAM-SHA-256${SCRAM_ITERATIONS}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def quoted_identifier(name: str) -> str:
    """``name`` as a quoted SQL identifier, its double quotes doubled."""
    return '"' + name.replace('"', '""') + '"'


def reader_statements(database: str, verifier: str) -> tuple[str, ...]:
    """Grants for a login that can read statistics and the probe schema, and nothing else."""
    return (
        f"CREATE ROLE {READER} LOGIN PASSWORD '{verifier}'",
        f"GRANT pg_read_all_stats TO {READER}",
        f"GRANT CONNECT ON DATABASE {quoted_identifier(database)} TO {READER}",
        f"GRANT USAGE ON SCHEMA {SCHEMA} TO {READER}",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA {SCHEMA} TO {READER}",
    )


def teardown_statements(database: str) -> tuple[str, ...]:
    return (
        f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE",
        f"REVOKE CONNECT ON DATABASE {quoted_identifier(database)} FROM {READER}",
        f"REVOKE pg_read_all_stats FROM {READER}",
        f"DROP ROLE IF EXISTS {READER}",
    )


class DataApi:
    """The only database boundary: RDS Data API calls on one cluster and secret."""

    def __init__(self, client: Any, cluster: str, secret: str, database: str) -> None:
        self.client = client
        self.target = {"resourceArn": cluster, "secretArn": secret, "database": database}

    def begin(self) -> str:
        return str(self.client.begin_transaction(**self.target)["transactionId"])

    def run(self, sql: str, transaction: str | None = None) -> dict:
        extra = {"transactionId": transaction} if transaction else {}
        return dict(self.client.execute_statement(sql=sql, **self.target, **extra))

    def rollback(self, transaction: str) -> None:
        self.client.rollback_transaction(
            resourceArn=self.target["resourceArn"],
            secretArn=self.target["secretArn"],
            transactionId=transaction,
        )


def provision(api: DataApi, secrets_client: Any, cluster: str) -> str:
    """Create the probe schema and read-only login; return the login's secret ARN."""
    for statement in SETUP:
        api.run(statement)
    password = secrets.token_urlsafe(32)
    for statement in reader_statements(api.target["database"], scram_verifier(password)):
        api.run(statement)
    created = secrets_client.create_secret(
        Name=SECRET_NAME,
        Description=f"Read-only login {READER} for the DAT432 hosted-agent proof on {cluster}",
        SecretString=json.dumps({"username": READER, "password": password}),
        Tags=TAGS,
    )
    return str(created["ARN"])


def checkout_loop(api: DataApi, stop: threading.Event, log: Callable[[str], None]) -> None:
    """Retry one restaurant's checkout the way customers do; each attempt waits on the lock."""
    while not stop.is_set():
        transaction = api.begin()
        try:
            api.run("SET application_name = 'checkout:restaurant-42'", transaction)
            api.run(
                f"UPDATE {SCHEMA}.restaurant_payouts SET updated_at = now() "
                f"WHERE restaurant_id = {TARGET}",
                transaction,
            )
            log("checkout acquired the row")
        except Exception as error:  # A timed-out attempt is the expected outcome.
            log(f"checkout attempt ended: {str(error)[:90]}")
        finally:
            try:
                api.rollback(transaction)
            except Exception as error:  # The attempt may already be closed.
                log(f"checkout rollback skipped: {str(error)[:60]}")


def hold(api: DataApi, seconds: int, checkouts: int, log: Callable[[str], None]) -> None:
    """Hold the payout row inside an open transaction with checkouts queued behind it."""
    payout = api.begin()
    stop = threading.Event()
    workers: list[threading.Thread] = []
    try:
        api.run("SET application_name = 'payout-job:weekly'", payout)
        api.run(
            f"UPDATE {SCHEMA}.restaurant_payouts SET payout_state = 'paying', "
            f"external_payment_ref = 'ext-call-inflight', updated_at = now() "
            f"WHERE restaurant_id = {TARGET}",
            payout,
        )
        log(f"payout job holds restaurant {TARGET} for up to {seconds}s")
        for _ in range(checkouts):
            worker = threading.Thread(target=checkout_loop, args=(api, stop, log), daemon=True)
            worker.start()
            workers.append(worker)
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            time.sleep(min(20.0, max(0.0, deadline - time.monotonic())))
            api.run("SELECT 1", payout)
    finally:
        stop.set()
        try:
            api.rollback(payout)
            log("payout transaction rolled back; lock released")
        finally:
            for worker in workers:
                worker.join(timeout=60)


def teardown(api: DataApi, secrets_client: Any) -> None:
    for statement in teardown_statements(api.target["database"]):
        try:
            api.run(statement)
        except Exception as error:  # Report every step, then continue cleanup.
            print(f"teardown step failed: {statement.split(' ')[0:3]}: {error}", file=sys.stderr)
    try:
        secrets_client.delete_secret(SecretId=SECRET_NAME, ForceDeleteWithoutRecovery=True)
    except secrets_client.exceptions.ResourceNotFoundException:
        print("reader secret already absent", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("provision", "hold", "teardown"))
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--checkouts", type=int, default=3)
    args = parser.parse_args()
    region = os.environ["AWS_REGION"]
    cluster = os.environ["AURORA_CLUSTER_ARN"]
    api = DataApi(
        boto3.client("rds-data", region_name=region),
        cluster,
        os.environ["AURORA_SECRET_ARN"],
        os.environ["AURORA_DATABASE"],
    )
    secrets_client = boto3.client("secretsmanager", region_name=region)
    if args.command == "provision":
        print(provision(api, secrets_client, cluster))
    elif args.command == "hold":
        hold(api, args.seconds, args.checkouts, lambda line: print(line, flush=True))
    else:
        teardown(api, secrets_client)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
