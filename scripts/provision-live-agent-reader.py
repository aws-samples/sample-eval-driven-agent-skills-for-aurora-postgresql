#!/usr/bin/env python3
"""Provision the dedicated read-only login for the live workshop agent.

Uses the operator's Data API secret only for provisioning. The generated login
has statistics visibility and no write, signal-backend or role-administration
privileges. Only the new secret ARN is printed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import secrets
import sys
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
USER = "agenteats_live_reader"
SECRET_NAME = "agenteats-live/reader"  # noqa: S105 - Secret resource name
#: The advisory agent's connection cap on a cluster already in an incident: 12 for each of the two
#: runs a comparison pair can investigate at once. It is a role limit, not instance capacity: the
#: cluster pins max_connections to 500 on every instance class and the Proxy may take 400 of them,
#: so the direct sessions share the other 100. Raise it to about twice a measured peak
#: (docs/build-reference.md, Multi-pair rehearsal).
CONNECTION_LIMIT = 24


def main() -> int:
    cluster = os.environ["AURORA_CLUSTER_ARN"]
    operator_secret = os.environ["AURORA_SECRET_ARN"]
    database = os.environ.get("AURORA_DATABASE", "workshop")
    region, account = cluster.split(":")[3:5]
    session = boto3.Session(region_name=region)
    config = Config(
        connect_timeout=10, read_timeout=60, retries={"total_max_attempts": 2, "mode": "standard"}
    )
    if session.client("sts", config=config).get_caller_identity()["Account"] != account:
        raise ValueError("The operator is not in the target cluster account")
    api = session.client("rds-data", config=config)
    sm = session.client("secretsmanager", config=config)
    target = {"resourceArn": cluster, "secretArn": operator_secret, "database": database}
    managed_secret = os.environ.get("AGENTEATS_READER_SECRET_ARN")
    try:
        existing = sm.describe_secret(SecretId=managed_secret or SECRET_NAME)
    except sm.exceptions.ResourceNotFoundException:
        existing = None
    if existing:
        tags = {tag["Key"]: tag["Value"] for tag in existing.get("Tags", [])}
        if tags.get("Cluster") != cluster or tags.get("Purpose") != "agenteats-live-agent":
            raise ValueError("The existing reader secret is not owned by this deployment")
        credentials = json.loads(sm.get_secret_value(SecretId=existing["ARN"])["SecretString"])
        if credentials.get("username") != USER or not credentials.get("password"):
            raise ValueError("The reader secret does not identify the dedicated login")
    elif managed_secret:
        raise ValueError("The CloudFormation-managed reader secret is missing")
    else:
        credentials = {"username": USER, "password": secrets.token_urlsafe(36)}
    roles = api.execute_statement(
        **target,
        sql="SELECT 1 FROM pg_roles WHERE rolname = :role",
        parameters=[{"name": "role", "value": {"stringValue": USER}}],
    )["records"]
    if roles:
        if not existing:
            raise ValueError(
                "Reader role exists without its owned secret; refuse to replace credentials"
            )
        # A cluster provisioned under an earlier limit takes the current one; any other drift
        # still refuses below.
        api.execute_statement(
            **target, sql=f"ALTER ROLE {USER} CONNECTION LIMIT {CONNECTION_LIMIT}"
        )
        validate_reader(api, {**target, "secretArn": existing["ARN"]})
        print(existing["ARN"])
        return 0
    spec = importlib.util.spec_from_file_location(
        "reader_scram", ROOT / "experiments/hosted-dba-agent/probe.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    password = credentials["password"]
    verifier = module.scram_verifier(password)
    # The only interpolated password material is a locally generated SCRAM verifier.
    api.execute_statement(
        **target,
        sql=f"CREATE ROLE {USER} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT {CONNECTION_LIMIT} PASSWORD '{verifier}'",
    )
    for statement in (
        f"GRANT pg_read_all_stats TO {USER}",
        f"ALTER ROLE {USER} SET default_transaction_read_only = on",
        f"ALTER ROLE {USER} SET statement_timeout = '10s'",
        f"ALTER ROLE {USER} SET lock_timeout = '2s'",
        f"ALTER ROLE {USER} SET idle_in_transaction_session_timeout = '30s'",
    ):
        api.execute_statement(**target, sql=statement)
    result = existing or sm.create_secret(
        Name=SECRET_NAME,
        Description="Statistics-only login for AgentEats live investigations",
        SecretString=json.dumps({"username": USER, "password": password}),
        Tags=[
            {"Key": "Project", "Value": "dat432"},
            {"Key": "Purpose", "Value": "agenteats-live-agent"},
            {"Key": "Cluster", "Value": cluster},
        ],
    )
    validate_reader(api, {**target, "secretArn": result["ARN"]})
    print(result["ARN"])
    return 0


def validate_reader(api, target):
    """Authenticate with the reader secret and refuse privilege/configuration drift."""
    result = api.execute_statement(
        **target,
        sql="""SELECT current_user = 'agenteats_live_reader'
            AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolreplication
            AND NOT rolbypassrls AND rolconnlimit = :limit
            AND current_setting('default_transaction_read_only') = 'on'
            AND current_setting('statement_timeout') = '10s'
            AND current_setting('lock_timeout') = '2s'
            AND current_setting('idle_in_transaction_session_timeout') = '30s'
            AND pg_has_role(current_user, 'pg_read_all_stats', 'member')
            AND NOT pg_has_role(current_user, 'pg_signal_backend', 'member')
            AND NOT pg_has_role(current_user, 'rds_superuser', 'member')
            FROM pg_roles WHERE rolname = current_user""",
        parameters=[{"name": "limit", "value": {"longValue": CONNECTION_LIMIT}}],
    )
    if result.get("records") != [[{"booleanValue": True}]]:
        raise ValueError("Dedicated reader privileges or connection limits have drifted")


if __name__ == "__main__":
    sys.exit(main())
