#!/usr/bin/env python3
"""Execute the AgentEats schema+seed plan over the RDS Data API (from the Mac)."""
import json, subprocess, sys, time
import os

CLUSTER_ARN = os.environ["AURORA_CLUSTER_ARN"]  # e.g. arn:aws:rds:<region>:<acct>:cluster:<name>
SECRET_ARN = os.environ["AURORA_SECRET_ARN"]  # Secrets Manager ARN for the admin/master creds
DB = "appdb"
REGION = "us-east-1"

def run(sql):
    p = subprocess.run(
        ["aws", "rds-data", "execute-statement", "--region", REGION,
         "--resource-arn", CLUSTER_ARN, "--secret-arn", SECRET_ARN,
         "--database", DB, "--sql", sql, "--no-cli-pager"],
        capture_output=True, text=True)
    return p.returncode, p.stderr[:300]

def main():
    plan = json.load(open("/tmp/aeats_plan.json"))
    # schema first
    run("CREATE SCHEMA IF NOT EXISTS agenteats")
    for phase in ("creates", "indexes", "seeds"):
        stmts = plan[phase]
        print(f"== {phase}: {len(stmts)} statements ==", flush=True)
        for i, s in enumerate(stmts, 1):
            t0 = time.time()
            rc, err = run(s)
            tag = " ".join(s.split())[:70]
            if rc != 0:
                print(f"  [{i}/{len(stmts)}] FAIL ({time.time()-t0:.1f}s) {tag}\n     {err}", flush=True)
                sys.exit(1)
            print(f"  [{i}/{len(stmts)}] ok ({time.time()-t0:.1f}s) {tag}", flush=True)
    print("DONE", flush=True)

if __name__ == "__main__":
    main()
