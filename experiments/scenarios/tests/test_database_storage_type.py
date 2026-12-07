"""The Aurora cluster names its storage type instead of riding the provider default.

``aurora`` is Aurora Standard, the value the cluster has always had; ``aurora-iopt1`` (I/O-
Optimized) bills differently. CloudFormation updates ``StorageType`` without interruption.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-database.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)


def test_the_cluster_sets_aurora_standard_storage_explicitly() -> None:
    cluster = TEMPLATE["Resources"]["DatabaseCluster"]["Properties"]
    assert cluster["StorageType"] == "aurora"


def test_no_cluster_in_the_template_rides_the_storage_default() -> None:
    clusters = [r for r in TEMPLATE["Resources"].values() if r["Type"] == "AWS::RDS::DBCluster"]
    assert clusters and all(c["Properties"].get("StorageType") for c in clusters)
