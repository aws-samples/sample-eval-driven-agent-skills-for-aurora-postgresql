# What a real agent run looks like, and what the contract adds

Two real investigations by the production agent, with its `vacuum-analysis` and
`connection-and-session` skills active, reduced to the recommendation the workshop
cares about. Identifiers are the ones the runs printed; nothing else about them is
reproduced here. The point is not that the agent was wrong. Both runs found the right
cause. The point is where the runbook's judgment stops and the skill contract begins.

## Run 1: a connection storm (`connection-and-session`)

Symptom given to the agent: the writer rejects new connections. What it found: a new
deployment opened about 3,350 sessions, each idle in transaction after a `SELECT 1`
with autocommit off, holding 97% of the connection slots. A write-heavy commit load was
present at the same time and was correctly called a separate problem.

Its first recommendation:

```sql
SELECT pg_terminate_backend(pid) FROM pg_stat_activity
 WHERE state = 'idle in transaction'
   AND coalesce(application_name, '') = ''
   AND client_addr = '172.31.42.76'
   AND xact_start < now() - interval '2 minutes'
   AND pid <> pg_backend_pid();
```

with the caveat: "verify the client_addr and blank application_name filter matches only
the leaked pool before running, so legitimate sessions are not killed."

That caveat is the whole of Friday Frenzy. The run selects a population by attributes
(state, blank name, address, age) and leaves "verify it matches only the leaked pool" to
a human. The workshop's `connection-and-session` contract turns that sentence into
clauses a test can check:

| The run said | The contract requires |
|---|---|
| Sessions that look abandoned by state, name, address, and age | Two complete censuses and the semantic identity `checkout:<release>:<request-id>`, so a session is a named piece of work, not a filter match |
| "Verify the filter matches only the leaked pool" | Active, moving, ambiguous, duplicated, or absent identities fail closed. Nothing is left to verify by eye |
| One statement terminates the population | Approval covers an exact set of semantic identities. The process ID is resolved again, with its transaction incarnation, only at the execution boundary |
| The write load is "separately" saturating the writer | The same separation, stated as a rule: the healthy checkout envelope is evidence, never a target |

## Run 2: a blocked freeze horizon (`vacuum-analysis`)

Symptom given to the agent: users cannot post new transactions and `VACUUM FREEZE` did
not help. What it found: one session had held a transaction open for six and a half
hours, pinning the oldest transaction horizon, so vacuum froze nothing; separately, a
foreign key onto a 1,000-row parent table was generating the pressure. Its ordering was
right: release the horizon, then freeze, then verify.

Its first recommendation:

```sql
-- verify identity first
SELECT pid, usename, application_name, state, xact_start, query
  FROM pg_stat_activity WHERE pid = 935;
SELECT pg_terminate_backend(935);
```

Two things the workshop takes from this run, and one it refuses:

- **Taken: order matters.** The vacuum runbook's sequence, release the horizon before
  freezing, comes from this run. Freezing first was wasted work.
- **Taken: blocker versus generator.** The pinned horizon (a blocker) and the foreign-key
  lock traffic (a generator) are different mechanisms with different fixes. Super Bowl
  Sunday is built on keeping such mechanisms apart.
- **Refused: the remembered process ID.** "Verify identity first, then terminate 935"
  reads the session and then acts on a number that can be reused by a new session in
  between. The workshop's authority rule binds approval to the session's semantic
  identity and its transaction incarnation, re-resolved at the moment of execution.
  A bare process ID is never an approved target, however carefully it was looked up.

## Why this matters for the labs

Both runs end in a proposal a human reviews. The workshop keeps that boundary and adds
what a review needs to be safe at scale: evidence the skill must have read, a target
named by what it is rather than by a number, an approval that covers exactly that
target, a policy check that does not trust the proposer, a fresh preflight, and a
receipt of what actually happened. The runbooks describe how to investigate. The
contract decides what may be proposed, and the evals decide whether the contract holds.
