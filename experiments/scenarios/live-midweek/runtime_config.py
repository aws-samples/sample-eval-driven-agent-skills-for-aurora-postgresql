"""Explicit local configuration; passwords are fetched only on the SSM runner."""

import json
import os
import re
from pathlib import Path

import boto3

HERE = Path(__file__).resolve().parent
REMOTE = "/opt/dat432-v2-midweek"
config_path = Path(os.environ["DAT432_MIDWEEK_CONFIG"]).expanduser().resolve()
config = json.loads(config_path.read_text())
required = (
    "account",
    "region",
    "runner_id",
    "cluster",
    "writer_instance",
    "database",
    "secret_arn",
    "proxy_name",
    "stack_name",
    "output_dir",
    "upstream_source",
    "upstream_source_sha256",
    "upstream_source_commit",
    "model_id",
)
missing = [key for key in required if not config.get(key)]
if missing:
    raise ValueError("Missing configuration keys: " + ", ".join(missing))
if not re.fullmatch(r"\d{12}", config["account"]):
    raise ValueError("An explicit 12-digit test account is required.")
for key in ("proxy_name", "stack_name"):
    if not re.fullmatch(r"dat432-v2-midweek-[a-z0-9-]+", config[key]):
        raise ValueError(f"{key} must use the dedicated dat432-v2-midweek- prefix.")
if not re.fullmatch(r"i-[0-9a-f]+", config["runner_id"]):
    raise ValueError("Invalid scenario runner ID.")
for key in ("cluster", "writer_instance", "database"):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", config[key]):
        raise ValueError(f"Invalid {key}.")
if not config["secret_arn"].startswith(
    f"arn:aws:secretsmanager:{config['region']}:{config['account']}:secret:"
):
    raise ValueError("The database secret must be in the explicit test account and region.")
OUT = Path(config["output_dir"]).expanduser().resolve()
if OUT == HERE or HERE in OUT.parents:
    raise ValueError("Keep runtime evidence and configuration outside the source directory.")
OUT.mkdir(parents=True, exist_ok=True)
session = boto3.Session(profile_name=config.get("profile", "default"), region_name=config["region"])
if session.client("sts").get_caller_identity()["Account"] != config["account"]:
    raise RuntimeError("AWS credentials do not match the explicit test account.")
plan = {
    key: config[key]
    for key in ("account", "region", "runner_id", "cluster", "database", "proxy_name", "stack_name")
}
env = {
    "AWS_REGION": config["region"],
    "AURORA_DATABASE": config["database"],
    "AURORA_SECRET_ARN": config["secret_arn"],
    "AURORA_CLUSTER_ARN": f"arn:aws:rds:{config['region']}:{config['account']}:cluster:{config['cluster']}",
    "AURORA_WRITER_INSTANCE_ID": config["writer_instance"],
}
