"""Load a built Lambda ZIP under Linux ARM64 Python 3.13, with python -I -S.

No site packages or AWS calls: missing dependencies, service models and native
extensions must fail here, before the artifact reaches Workshop Studio.
"""

import argparse
import json
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    if not sys.flags.isolated or not sys.flags.no_site:
        parser.error("run with python -I -S to exclude ambient dependencies")
    with tempfile.TemporaryDirectory() as directory:
        with zipfile.ZipFile(args.archive) as archive:
            archive.extractall(directory)
        sys.path.insert(0, directory)
        import boto3
        import handler
        from aurora_pg_guardrails.allowlist import block_reason, read_only_block_reason
        from botocore import UNSIGNED
        from botocore.config import Config

        catalog = handler.tool_catalog()
        if len(catalog) != 10:
            raise RuntimeError("the package must expose all ten tools")
        if block_reason("SELECT 1") or read_only_block_reason("SELECT 1"):
            raise RuntimeError("the SQL parser refused a read-only query")
        if not block_reason("DROP TABLE orders"):
            raise RuntimeError("the SQL guard admitted a destructive query")
        # Two spellings that once passed: a call written as a field, and EXPLAIN(ANALYZE) with no
        # space, which hid the EXPLAIN from one of the two parsers.
        for escape in ("SELECT (1).pg_sleep", "EXPLAIN(ANALYZE) SELECT txid_current()"):
            if not (block_reason(escape) or read_only_block_reason(escape)):
                raise RuntimeError(f"the SQL guard admitted {escape!r}")
        # The clients only prove their service models load. Unsigned, they need no keys and
        # cannot sign a request with anyone's, so no credential chain is searched either.
        session = boto3.Session(region_name="us-east-1")
        unsigned = Config(signature_version=UNSIGNED)
        services = (
            "bedrock-runtime",
            "cloudwatch",
            "logs",
            "pi",
            "rds",
            "rds-data",
            "secretsmanager",
            "sso",
            "sso-oidc",
            "sts",
        )
        for service in services:
            with closing(session.client(service, config=unsigned)) as client:
                if not client.meta.service_model.operation_names:
                    raise RuntimeError(f"missing SDK operations for {service}")
        print(
            json.dumps(
                {"tools": len(catalog), "service_models": len(services), "sql_guard": "PASS"}
            )
        )


if __name__ == "__main__":
    main()
