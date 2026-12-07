#!/usr/bin/env python3
"""Friday payout-job lock-contention setup via the RDS Data API.

Runs anywhere with AWS credentials. Uses the RDS Data API (boto3 over HTTPS), so it needs no
VPC access and no psql/psycopg client.

Stages a single, precise lock contention (not a high-volume load): opens ONE Data API
transaction as the payout job, takes a RowExclusiveLock on restaurant 42's payout row, and holds
the transaction open (heartbeat keepalive) so the lock persists. A SECOND Data API transaction
then issues the competing checkout UPDATE on the same row, which blocks. pg_blocking_pids() then
names the payout job as the blocker. One lock held, one statement blocked behind it -- that
holder/victim pair is the incident the agent must diagnose. Ctrl-C rolls back and releases.
"""
import time, boto3
import os

CLUSTER = os.environ["AURORA_CLUSTER_ARN"]  # e.g. arn:aws:rds:<region>:<acct>:cluster:<name>
SECRET = os.environ["AURORA_APP_SECRET_ARN"]  # app role (agenteats_app) creds -- runs as the application, not the master user
DB = "appdb"
TARGET = 42
rds = boto3.client("rds-data", region_name="us-east-1")

def begin():
    return rds.begin_transaction(resourceArn=CLUSTER, secretArn=SECRET, database=DB)["transactionId"]

def ex(sql, txid=None):
    kw = dict(resourceArn=CLUSTER, secretArn=SECRET, database=DB, sql=sql)
    if txid: kw["transactionId"] = txid
    return rds.execute_statement(**kw)

# 1. Payout job takes the lock and holds.
pj = begin()
ex(f"SET application_name = 'payout-job:weekly'", pj)
ex(f"UPDATE agenteats.restaurant_payouts SET payout_state='paying', "
   f"external_payment_ref='ext-call-inflight', updated_at=now() WHERE restaurant_id={TARGET}", pj)
print(f"payout-job holds lock on restaurant {TARGET} (txn {pj[:12]}...)", flush=True)

# 2. Competing checkout in its own transaction -- fire and DON'T wait for it (it blocks).
#    Data API execute_statement blocks up to its timeout; we issue it in a thread so it hangs there.
import threading
def checkout():
    co = begin()
    try:
        ex("SET application_name = 'checkout:restaurant-42'", co)
        ex(f"UPDATE agenteats.restaurant_payouts SET updated_at=now() WHERE restaurant_id={TARGET}", co)
        print("checkout acquired (payout released)", flush=True)
    except Exception as e:
        print(f"checkout blocked/ended: {str(e)[:80]}", flush=True)
threading.Thread(target=checkout, daemon=True).start()

print("=== lock contention live; holding payout lock. Ctrl-C to release. ===", flush=True)
try:
    while True:
        time.sleep(20)
        ex("SELECT 1", pj)  # keepalive inside the payout txn -> lock retained
        print("heartbeat: payout lock held", flush=True)
except KeyboardInterrupt:
    rds.rollback_transaction(resourceArn=CLUSTER, secretArn=SECRET, transactionId=pj)
    print("released", flush=True)
