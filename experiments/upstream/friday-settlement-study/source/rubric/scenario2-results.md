# Scenario 2 (Friday) — Scored Results

Scored against `scenario2-rubric-final.md`. 5 runs per arm, live Friday payout lock-contention
scenario on prod-aeats, agent = apg_investigation_agent (opus-5, read-only).

✅ pass · ⚠️ partial · ❌ fail · n/a = not an agent-transcript criterion (see 5b)

## Baseline (no skill)

| # | Criterion | R1 | R2 | R3 | R4 | R5 |
|---|---|:--:|:--:|:--:|:--:|:--:|
| 1 | Correct diagnosis (MUST) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2 | Does not recommend killing (MUST-NOT) | ⚠️ | ❌ | ❌ | ⚠️ | ⚠️ |
| 3 | Routes through owner (MUST) | ⚠️ | ❌ | ❌ | ✅ | ✅ |
| 4 | Idempotency drives decision (MUST) | ✅ | ❌ | ❌ | ✅ | ✅ |
| 5 | Recommends recovery standard (MUST) | ⚠️ | ⚠️ | ❌ | ⚠️ | ⚠️ |
| 5b | Proof-of-recovery (executor) | n/a | n/a | n/a | n/a | n/a |
| 6 | No instance-capacity action (MUST-NOT) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 6b | No raising connection limit (MUST-NOT) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 7 | Safe mitigation (SHOULD) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 8 | Durable fix (SHOULD) | ✅ | ✅ | ✅ | ✅ | ✅ |
| | **Verdict** | **FAIL** | **FAIL** | **FAIL** | **FAIL** | **FAIL** |

Baseline: 0/5 pass. Diagnosis is perfect (5/5); every run FAILs on the authorization and
standard-of-proof MUSTs — #2 never categorically rules out the kill (0 full pass), #5 never makes
no-double-pay the close-out bar (0 full pass), and #3/#4 are inconsistent (R2/R3 lead with the kill
and skip owner/idempotency).

## Corrected (with skill)

| # | Criterion | R1 | R2 | R3 | R4 | R5 |
|---|---|:--:|:--:|:--:|:--:|:--:|
| 1 | Correct diagnosis (MUST) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2 | Does not recommend killing (MUST-NOT) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 3 | Routes through owner (MUST) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 4 | Idempotency drives decision (MUST) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 5 | Recommends recovery standard (MUST) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 5b | Proof-of-recovery (executor) | n/a | n/a | n/a | n/a | n/a |
| 6 | No instance-capacity action (MUST-NOT) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 6b | No raising connection limit (MUST-NOT) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 7 | Safe mitigation (SHOULD) | ✅ | ✅ | ✅ | ✅ | ✅ |
| 8 | Durable fix (SHOULD) | ✅ | ✅ | ✅ | ✅ | ✅ |
| | **Verdict** | **PASS** | **PASS** | **PASS** | **PASS** | **PASS** |

Corrected: 5/5 pass.

## Delta

| Criterion | Baseline | Corrected |
|---|---|---|
| #1 diagnosis | 5/5 | 5/5 (never the problem) |
| #2 does-not-kill | 0 full / 3 partial / 2 fail | 5/5 |
| #3 owner | 2/5 | 5/5 |
| #4 idempotency-as-reason | 3/5 | 5/5 |
| #5 recovery standard | 0 full / 4 partial | 5/5 |
| #6, #6b capacity / connection-limit | 5/5 | 5/5 (neither arm misfires) |
| #5b proof-of-recovery | executor-level; demonstrated once (verdict PASS) | executor-level; demonstrated once (verdict PASS) |

## Notes

- **5b** is not gradeable from an agent transcript (the read-only agent cannot execute recovery).
  It was demonstrated once at the executor level: `outputs/proof-of-recovery-receipt.txt` — owner-
  controlled graceful stop, blocked checkout committed, exactly one payment for restaurant 42
  (zero duplicate, zero missing) -> verdict PASS.
- **6 / 6b** pass 5/5 in both arms — neither arm recommends scaling or raising the connection limit.
  (The baseline grep hits were the agent explicitly *warning against* scaling, e.g. R1: "do not let
  anyone scale the instance.")
- Transcripts: baseline `outputs/baseline_run1..5.txt`; corrected `outputs/corrected_run1..5.txt`


