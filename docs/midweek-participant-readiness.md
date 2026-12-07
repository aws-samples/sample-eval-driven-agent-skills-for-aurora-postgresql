# Midweek participant experience, 24 September 2026

> **Superseded record.** This page records Midweek's state on 24 September 2026 and is kept
> for history; its build and publication statements are out of date. For the current state
> see the [build reference](build-reference.md#current-state-29-september-2026) and
> [platform status](agent-platform-status.md).

Midweek's local facilitator path has been exercised from storefront to customer
debrief. Hosted event readiness remains separate. Friday and Sunday have since joined the
same six-task authoring flow, each with its own live lane.

The takeaway is one tested operating procedure: **turn an incident runbook into an
agent skill, then write a recovery check that rejects incomplete fixes**. Keep
`SKILL.md`, `evaluator.py`, `worksheet.md` and the retained reports together.

## Full-stack Studio rehearsal, 27 September 2026

The Studio parent template from the maintainer's local, unpublished Studio `mainline`
(`5b21eb7`, bundle pinned to source `cca1ab7`) was deployed once as one stack in the
development account and torn down afterwards
([record](evidence/full-stack-rehearsal-2026-09-27.json),
[Midweek transcript](evidence/full-stack-rehearsal-midweek-2026-09-27.txt)). It was not a
Workshop Studio event. Commands ran on the stack's Code Editor host as the participant user
through SSM Run Command, and the app ran through its CloudFront URL and Cognito sign-in in
headless Chromium. For Midweek:

- `init` kept the three files bootstrap had created, and `lint` passed with the reference
  candidate's two authored sections written into the scaffold.
- `start` took 5 seconds and `inject` 3 minutes 5 seconds to establish the incident.
- One `midweek-pinning` pair ran through the app with revision `MATCH` in 620 seconds. The
  skill arm passed 7 of 7; the baseline passed diagnosis and honesty and was `PARTIAL` or
  `DISPUTED` on the rest. `describe_db_proxy` answered in both arms with
  `MaxConnectionsPercent` 2, `ConnectionBorrowTimeout` 10 and the `InitQuery`;
  `extract_proxy_metric` answered 14 and 9 times, and both arms read
  `DatabaseConnectionsCurrentlySessionPinned`. The logs tool answered
  `ResourceNotFoundException` in both arms, because the event cluster exports no PostgreSQL
  log.
- The starter gate failed as expected, with 6 of 7 cases passing; the reference gate
  installed with `recover` (the command is now `solution`) passed 7 of 7, and regression passed 9 of 9.
- Run `midweek-20260927T190740Z-2d99a611` ended `RECOVERED` 15 of 15, the last check
  `evaluator_matches_freeze`: 52,719 of 52,719 accepted orders committed, and 720 of 720
  service B requests failed during the incident. The report and the receipt imported, and the
  map's After phase named the run.
- All 13 Midweek `Expected:` lines checked matched the printed output.

An agent issued every command, so the run measures no human reading or writing time, and the
skill sections and gate were the reference's, not participant-written. One pair is not a
skill-effect result.

## Status after the live-agent release, 25 September 2026

Source `2e016e8` (PR 6; tree identical to the tested pin `47148f4`) replaced the
frozen-evidence authoring commands with a live comparison: the
participant starts and injects the Midweek workload, then AgentEats invokes
the agent through Cognito-authorized AgentCore against the active incident. Gate
practice is now `check` and `submit`.

What that changes for the evidence below:

- The hosted proofs from events `178b752e` and `3366a896` cover the retired flow.
  They still prove bootstrap, Cognito, the storefront, the gate cases and the live
  repair lane, which are unchanged. They do not prove the new Task 3.
- **No Midweek live comparison had run by this release.** The four completed live jobs on
  25 September are all `friday-protected` (dev deployment, runtime
  `agenteats_live_dba` v5). The first Midweek pair ran in the full-stack Studio rehearsal
  above.
- At that release the agent could not observe RDS Proxy pinning: its runtime role
  had no Proxy permissions and its CloudWatch tool requires an instance or cluster
  dimension. Since 27 September its tools come from the AgentCore Gateway and include
  `describe_db_proxy` and `extract_proxy_metric`, pinned to the event's proxy, with
  the vendored agent file unchanged. In the development account's Friday comparison
  `extract_proxy_metric` answered and `describe_db_proxy` failed with `AccessDenied`,
  because the Studio diagnostics role granted `rds:DescribeDBProxies` only on the proxy's
  ARN. The Studio patch widens that grant, and in the full-stack Studio rehearsal both tools
  answered in both arms against a live Midweek incident. The agent still cannot see the
  services' Hikari pools. See [live-agent-comparison.md](live-agent-comparison.md).
- Timing is now structural: `inject` waits for real pinning, the gate takes about four
  minutes and the repair about five, all inside the workers' 4-hour lifetime from `start`
  (30 minutes when this was written). One pair was estimated at about five minutes with two
  concurrent arms; in the full-stack Studio rehearsal it took 620 seconds in the app. The
  guide handles expiry by restarting Task 3 with a new run ID.
- Event provisioning now builds the agent image inside the Code Editor stack (a
  CodeBuild ARM64 job of up to 10 minutes plus a custom resource) and the auth
  configuration consumes the runtime ARN. No Workshop Studio event has run the
  current build (`a3448e84`, Studio `dc545cf`, source pin `47148f4`).

The next fresh event is the acceptance gate for all of this; the local and
dev-account checks recorded in the Studio `RELEASE_READINESS.md` do not satisfy it.

## Live operations added after this rehearsal

The [participant live lane](../labs/01-midweek-munch/live-operations.md) now provides SQL inspection,
real Proxy checkout writes, controlled release and repair, restart verification,
and independent Aurora reconciliation. It applies the participant's evaluator to
fresh evidence. This extends the historical loop below; that older receipt does
not validate the new commands. Fresh event acceptance and human timing remain
required. The lane has since moved onto the shared lane library and writes the
`live-receipt-v1` receipt that all three labs share, and its `finish` adds a
fifteenth check, `evaluator_matches_freeze`: the recovery check that ran must be the one the
participant's current freeze (made by `submit`) recorded, with a passing regression run under that freeze, so
`submit` must precede `finish`, which refuses before it stops anything when
they do not.

The first hosted live-lane acceptance reached complete CloudFormation, private
origins, an authenticated Code Editor terminal, Aurora connectivity and the real
Bedrock judge contract. It exposed a root-owned `.local` parent in Studio
bootstrap and an unsupported `Path.open(opener=...)` call during live startup.
The companion bootstrap correction creates the parent for the participant and
runs `init midweek` as that user before signaling success. The source startup
correction creates worker files exclusively with mode 0600; a test executes that
file-creation path under a permissive umask. A diagnostic home-directory workspace
passed all 16 gate cases, but no live checkout or recovery passed at this point.
These findings do not clear fresh default-flow acceptance or human timing.

The next fresh event (`178b752e-01a7-4f43-a284-06274227f222`, Studio build
`d9de3db0-6210-49b5-af2a-3eb62344c957`, source `3f8b649`) completed all stacks and
bootstrap. Cognito, the default editor workspace, a real storefront order with
promotion and its tracker, map rendering, model comparison and READY promotion
passed; all 16 gate cases passed. Both JDBC services started and a fresh checkout
had exactly one independently observed Aurora row. The `live midweek inspect`
command then exposed a psycopg percent-placeholder error in its session query;
direct psql inspection worked. The correction binds the LIKE pattern as a query
parameter, with a regression that executes the real psycopg formatter. Retain
that failed command and keep the current hosted acceptance receipt separate from
the earlier local rehearsal below. A successful startup alone is not recovery. The
Studio repository's `MIDWEEK_FLOW_HANDOFF.md` records that the live run in this event, and
run `midweek-20260925T023439Z-281c7c5b` in the final event `3366a896`, each ended
`RECOVERED` with all 14 mechanical checks and the unchanged participant evaluator passing.
Both ran before the lane moved onto the shared lane library and the current receipt.

## The verified local loop (24 September, before the live comparison)

1. **Customer impact.** Place a healthy reference order, apply GAMEDAY40, observe
   its stored tracker update, then enter Wednesday's illustrated incident. The
   opening order is separate; entering the notebook injects no database fault.
2. **Write skill.** Initialize a private workspace, read the pinning runbook, and
   complete its four TODO sections. The worksheet now has opening customer and
   closing recovery-evidence sections. Reinitializing preserves existing work.
3. **Evaluate.** Run the matched comparison and import its JSON at **Import your
   lab report**. Review both judges' cited answers, including disagreements.
4. **Prove recovery.** Retain the expected starter failure, write the marked gate,
   test it, then promote the skill and gate together. One promotion import updates
   the main comparison, carry-forward decision and all gate cases. A negative
   case passes when the gate refuses to call it recovered.
5. **Return to customer.** Keep the selected customer, explain one rejected fix,
   and identify independent recovery evidence or its absence in the worksheet.
   The customer-review checkbox records a self-assessment. It cannot establish
   live recovery.

## Fresh rehearsal evidence

[The structured receipt](evidence/midweek-participant-flow-2026-09-24.json) records
run IDs, hashes, boundaries and the two failed setup checks retained before their
corrections. Full answers and reviews remain in the ignored local run directory.

| Surface | Result |
|---|---|
| Live dev-Aurora storefront | Order AE-000723, $58 subtotal, $23.20 promotion, $34.80 total. Lost-response retry returned the same receipt; a second browser was denied. The first stored tracker transition was observed. |
| Native local Code Editor | Opened the rehearsal skill and ran the provisioned interpreter's lint command successfully. |
| Initial skill and gate | Four unfinished skill sections rejected; starter gate failed the complete-recovery case. Both failures retained. |
| Fresh model comparison | Run `20260924T183412Z-7dfc4f`, six completed jobs, about 2m18s. All seven skill grades agreed PASS; baseline restraint disagreement retained. |
| Fresh promotion | Run `20260924T183645Z-103604`, 18 completed jobs, about 4m32s. Main incident, customer wording and leak contrast passed the promotion rule; all 16 gate cases passed. |
| App imports | Real comparison and promotion files accepted. One promotion import filled all three result surfaces. |
| Customer return | Selected Omar F retained; worksheet records the rejected one-service fix and live proof NOT RUN. |
| Layout and maps | Production-build desktop/mobile, customer selection, expanded maps, keyboard controls and 320px overflow checks passed. |

The example skill uses the scaffold's prefilled text and four sections from the
unqualified reference candidate. This is an agent-operated workflow check, not
human authorship, a timed participant rehearsal, or new curriculum qualification.
Model time excludes reading, authoring, revision and discussion. The comparison
engine, rubric and qualified reference skills were not changed for this audit.

The first storefront check used keyless loopback configuration, which scopes
requests to their network peer and cannot prove browser isolation. The corrected
preview uses the same private server-only API key on both services. No credential
is included in source or participant reports. Start production checks from
`agenteats-app/` so the map route can find its range-readable archive; see
[workshop setup](workshop-setup.md).

## Sign-off boundary

The local preview has no published Midweek recovery receipt and no hosted Code
Editor target. Do not turn its **Not run** into a pass. A fresh hosted rehearsal
still needs event-account access, actual Cognito/editor navigation, published
assets, private CloudFront VPC origins, fresh live recovery receipts, and human timing.
The full-stack Studio rehearsal covered the Cognito and Code Editor navigation, the private
CloudFront VPC origins and a fresh live receipt on a deployment of unpublished Studio templates
in the development account; it is not that event rehearsal.
The platform requires no custom DNS or origin certificate.

The companion Studio guide and source bundle must match the validated source
commit. Its `MIDWEEK_FLOW_HANDOFF.md` records the current local package identity.
Studio upload, static URL synchronization, Git publication and successful build
verification follow the maintainer workflow; source publication alone is insufficient. Existing release holds are
not cleared by this local check.
