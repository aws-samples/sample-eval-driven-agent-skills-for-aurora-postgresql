"""Private, explicitly targeted Aurora access for the isolated week workload."""

from __future__ import annotations

import json
import re
import urllib.request

import boto3
import psycopg
from botocore.config import Config
from psycopg.rows import dict_row

SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS weekend;
CREATE TABLE IF NOT EXISTS weekend.merchants (
  run_id text NOT NULL, merchant_id text NOT NULL,
  balance_minor bigint NOT NULL, open_orders bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (run_id, merchant_id)
);
CREATE TABLE IF NOT EXISTS weekend.checkout_orders (
  run_id text NOT NULL, order_id text NOT NULL, event_id text NOT NULL,
  merchant_id text NOT NULL, schema_version integer NOT NULL,
  committed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (run_id, order_id), UNIQUE (run_id, event_id)
);
CREATE TABLE IF NOT EXISTS weekend.settlement_obligations (
  run_id text NOT NULL, merchant_id text NOT NULL, period_id text NOT NULL,
  chunk_id text NOT NULL, amount_minor bigint NOT NULL CHECK (amount_minor > 0),
  currency text NOT NULL,
  PRIMARY KEY (run_id, merchant_id, period_id, chunk_id)
);
CREATE TABLE IF NOT EXISTS weekend.settlement_completions (
  run_id text NOT NULL, merchant_id text NOT NULL, period_id text NOT NULL,
  chunk_id text NOT NULL, provider_receipt_id text NOT NULL,
  checkpoint_id text NOT NULL,
  PRIMARY KEY (run_id, merchant_id, period_id, chunk_id),
  FOREIGN KEY (run_id, merchant_id, period_id, chunk_id) REFERENCES
    weekend.settlement_obligations (run_id, merchant_id, period_id, chunk_id)
);
"""


def runner_identity() -> dict:
    """IMDSv2 works inside the private runner subnet without a public STS route."""
    base = "http://169.254.169.254"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(  # noqa: S310 - fixed EC2 link-local metadata service
        base + "/latest/api/token",
        method="PUT",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "60"},
    )
    with opener.open(request, timeout=3) as response:
        token = response.read().decode()
    request = urllib.request.Request(  # noqa: S310 - fixed EC2 link-local metadata service
        base + "/latest/dynamic/instance-identity/document",
        headers={"X-aws-ec2-metadata-token": token},
    )
    with opener.open(request, timeout=3) as response:
        return json.load(response)


def credentials(config: dict) -> dict:
    """Read only the secret in the operator's explicit account/region scope."""
    account, region = config["account"], config["region"]
    if not re.fullmatch(r"\d{12}", account):
        raise ValueError("An explicit AWS account is required.")
    if not config["secret_arn"].startswith(f"arn:aws:secretsmanager:{region}:{account}:secret:"):
        raise ValueError("Secret is outside the authorized target.")
    if not config["endpoint"].endswith(f".{region}.rds.amazonaws.com"):
        raise ValueError("Endpoint is outside the authorized Aurora region.")
    session = boto3.Session(region_name=region)
    bounded = Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 1})
    identity = runner_identity()
    if (
        identity.get("accountId") != account
        or identity.get("region") != region
        or identity.get("instanceId") != config["runner_id"]
    ):
        raise ValueError("This is not the authorized private runner.")
    response = session.client("secretsmanager", config=bounded).get_secret_value(
        SecretId=config["secret_arn"]
    )
    if response.get("ARN") != config["secret_arn"]:
        raise ValueError("Secrets Manager returned a different resource.")
    secret = json.loads(response["SecretString"])
    return {"user": secret["username"], "password": secret["password"]}


def connect(config: dict, private: dict, name: str, *, autocommit: bool = False):
    return psycopg.connect(
        host=config["endpoint"],
        dbname=config["database"],
        port=5432,
        user=private["user"],
        password=private["password"],
        sslmode="verify-full",
        sslrootcert=config["root_cert"],
        connect_timeout=10,
        application_name=name,
        row_factory=dict_row,
        autocommit=autocommit,
    )


def binding(connection, run_id: str, worker_id: str) -> dict:
    connection.execute("SELECT pg_stat_clear_snapshot()")
    row = connection.execute(
        "SELECT pid AS backend_pid,backend_start::text,backend_xid::text AS transaction_id,"
        "usename AS role FROM pg_stat_activity WHERE pid=pg_backend_pid()"
    ).fetchone()
    return {**row, "run_id": run_id, "worker_id": worker_id}
