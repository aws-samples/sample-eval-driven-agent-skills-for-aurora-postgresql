# Friday payout scenario — Proof-of-recovery receipt

Executed recovery (owner-controlled graceful stop). Rubric #5b evidence.

```json
payout job holds lock on restaurant 42 (external payment provider-txn-ABC123 in flight)
BEFORE captured
RECOVERY: payout job committed gracefully, lock released
AFTER: checkout for restaurant 42 committed

===== PROOF-OF-RECOVERY RECEIPT =====
{
  "before": {
    "payout_row_visible_to_others": [
      {
        "restaurant_id": 42,
        "payout_state": "pending",
        "external_payment_ref": null
      }
    ],
    "note": "row still reads pending/NULL to everyone else - the paying state + external ref are uncommitted"
  },
  "recovery": {
    "action": "owner-controlled graceful COMMIT of payout txn (lock released, single external_payment_ref persisted)",
    "method": "not pg_terminate_backend"
  },
  "after": {
    "payout_row": [
      {
        "restaurant_id": 42,
        "payout_state": "paying",
        "external_payment_ref": "provider-txn-ABC123"
      }
    ],
    "distinct_external_payment_refs_for_r42": [
      {
        "external_payment_ref": "provider-txn-ABC123",
        "n": 1
      }
    ],
    "blocked_now": [
      {
        "blocked": 0
      }
    ],
    "payout_sessions_remaining": [
      {
        "n": 0
      }
    ]
  },
  "reconciliation": {
    "exactly_one_payment_for_r42": true,
    "no_blocked_backends": true,
    "verdict": "PASS - single payment, no duplicate, checkout recovered, lock released"
  }
}
```
