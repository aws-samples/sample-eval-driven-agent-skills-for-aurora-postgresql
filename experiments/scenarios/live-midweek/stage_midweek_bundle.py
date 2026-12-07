"""Use private S3 delivery because the scenario runner has no Maven internet path."""

import argparse
import hashlib
import io
import json
import tarfile
import urllib.request
import uuid

from runtime_config import HERE, OUT, config, plan, session

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--revision",
    action="store_true",
    help="Retain the old manifest and stage a new immutable bundle in the same bucket.",
)
args = parser.parse_args()

# Download only the pinned public runtime dependencies on the staging machine.
jar_dir = OUT / "jars"
jar_dir.mkdir(exist_ok=True)
dependencies = json.loads((HERE / "dependencies.json").read_text())
for dependency in dependencies:
    path = jar_dir / dependency["name"]
    if not dependency["url"].startswith("https://repo.maven.apache.org/maven2/"):
        raise ValueError("Dependency URL is outside the pinned Maven origin.")
    if not path.exists():
        path.write_bytes(urllib.request.urlopen(dependency["url"], timeout=30).read())  # noqa: S310 - HTTPS origin checked above
    if hashlib.sha256(path.read_bytes()).hexdigest() != dependency["sha256"]:
        raise RuntimeError("Dependency checksum mismatch: " + dependency["name"])
(OUT / "dependencies.json").write_text(json.dumps(dependencies, indent=2) + "\n")
previous = json.loads((OUT / "bundle.json").read_text()) if (OUT / "bundle.json").exists() else None
if previous and not args.revision:
    raise RuntimeError("Bundle already staged. Use a new output directory for a new environment.")
instance = session.client("ec2").describe_instances(InstanceIds=[plan["runner_id"]])[
    "Reservations"
][0]["Instances"][0]
profile = session.client("iam").get_instance_profile(
    InstanceProfileName=instance["IamInstanceProfile"]["Arn"].split("/")[-1]
)["InstanceProfile"]
role = profile["Roles"][0]["Arn"]
bundle = io.BytesIO()
ca = urllib.request.urlopen(
    "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem", timeout=20
).read()
with tarfile.open(fileobj=bundle, mode="w:gz") as archive:
    for path in [
        *sorted(HERE.glob("*.java")),
        *sorted((OUT / "jars").glob("*.jar")),
    ]:
        archive.add(path, arcname=path.name)
    info = tarfile.TarInfo("rds-ca.pem")
    info.size = len(ca)
    archive.addfile(info, io.BytesIO(ca))
data = bundle.getvalue()
bucket = (
    previous["bucket"] if previous else f"dat432-v2-spike-{plan['account']}-{uuid.uuid4().hex[:8]}"
)
s3 = session.client("s3")
if previous:
    tags = {t["Key"]: t["Value"] for t in s3.get_bucket_tagging(Bucket=bucket)["TagSet"]}
    if (
        not bucket.startswith(f"dat432-v2-spike-{plan['account']}-")
        or tags.get("Project") != "DAT432-V2-Spike"
    ):
        raise RuntimeError("The previous bucket does not belong to this experiment.")
bucket_args = {"Bucket": bucket}
if plan["region"] != "us-east-1":
    bucket_args["CreateBucketConfiguration"] = {"LocationConstraint": plan["region"]}
if not previous:
    s3.create_bucket(**bucket_args)
s3.put_public_access_block(
    Bucket=bucket,
    PublicAccessBlockConfiguration={
        "BlockPublicAcls": True,
        "IgnorePublicAcls": True,
        "BlockPublicPolicy": True,
        "RestrictPublicBuckets": True,
    },
)
s3.put_bucket_encryption(
    Bucket=bucket,
    ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}],
    },
)
s3.put_bucket_tagging(
    Bucket=bucket,
    Tagging={
        "TagSet": [
            {"Key": "Project", "Value": "DAT432-V2-Spike"},
            {
                "Key": "Lifecycle",
                "Value": "Persistent" if config.get("lifecycle") == "persistent" else "Temporary",
            },
        ]
    },
)
s3.put_bucket_policy(
    Bucket=bucket,
    Policy=json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"AWS": role},
                    "Action": "s3:GetObject",
                    "Resource": f"arn:aws:s3:::{bucket}/deps/*",
                },
                {
                    "Effect": "Allow",
                    "Principal": {"AWS": role},
                    "Action": "s3:PutObject",
                    "Resource": f"arn:aws:s3:::{bucket}/receipts/*",
                },
            ],
        }
    ),
)
key = "deps/workload-" + hashlib.sha256(data).hexdigest() + ".tar.gz"
s3.put_object(Bucket=bucket, Key=key, Body=data, ServerSideEncryption="AES256")
receipt = {
    "bucket": bucket,
    "key": key,
    "sha256": hashlib.sha256(data).hexdigest(),
    "bytes": len(data),
}
if previous:
    history = OUT / "bundle-history"
    history.mkdir(exist_ok=True)
    (history / (previous["sha256"] + ".json")).write_text(json.dumps(previous, indent=2) + "\n")
(OUT / "bundle.json").write_text(json.dumps(receipt, indent=2) + "\n")
print(json.dumps(receipt))
