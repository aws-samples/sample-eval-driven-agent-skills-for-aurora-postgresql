# Own-account proof, us-west-2, 30 October 2026

One full run of [Run AgentEats in your own account](../run-in-your-own-account.md) in a non-event account:
deploy from a clean clone, all three labs to a RECOVERED receipt with a live comparison each,
teardown with the bucket, and a check for leftovers. It ran in parallel with the
[us-east-1 proof](own-account-proof-2026-10-30-us-east-1.md) from the same clone.

| Item | Value |
|---|---|
| Account | The maintainer's development account, not a Workshop Studio event |
| Region | us-west-2 (no AWS WAF web ACL on AgentEats: CloudFront accepts one only from us-east-1) |
| Source commit | `3b716263654f6a80da9ad16aaaf38c2e84ca6a2e`; the tag `own-account-2026-10-30` names the release commit, whose `deploy/` code differs from this one only in `preflight.py` (the remote check warns instead of refusing) and in tests |
| Clone | `git clone` of a local bare mirror of the repository, checked out at the commit, with `--repo-url ../mirror.git`; the GitHub repository was not readable without sign-in at proof time, so the clone and the remote-readability check on the page were not exercised against GitHub |
| Build host | macOS (Darwin 25.6), Python 3.13.14 (Homebrew), git 2.54, Info-ZIP 3.0, a fresh virtual environment from `deploy/own-account/requirements.txt` |
| Command | `.venv/bin/python deploy/own-account/deploy.py deploy --region us-west-2 --repo-url ../mirror.git` |
| CI | The proof commit's CI run failed on two test-only faults fixed in 128be7d1 and 1176a0c0 (an email-like token in a test URL; a test fixture that assumed git's default branch) and on transient ECR Public manifest errors in the ARM64 jobs; the release commit is green |

## Measured times

| Step | Time |
|---|---|
| `check` (13 findings, all OK) | 3.1 s |
| Asset build, 16 files (second build in the same clone; the diagnostics wheels were cached) | 21.9 s, of which the diagnostics package 18.6 s |
| Upload to `eval-skills-own-account-<account>-us-west-2/releases/3b716263…/`, every object read back and hash-verified | 25.6 s |
| Stack `eval-skills-own-account`, `create-stack` 03:37:01 to `CREATE_COMPLETE` 04:20:22 UTC | 2,605.8 s (43 min 26 s) |
| NetworkStack / DatabaseStack / AgentCoreStack / CodeEditorStack complete | 03:39:42 / 03:52:50 / 04:00:19 / 04:20:22 UTC |
| Teardown, `delete-stack` 05:12:37 to the bucket deleted 05:49:56 UTC | 2,240.3 s (37 min 20 s) |

The bucket was created by this run in us-west-2 (the LocationConstraint path), with Block Public
Access, SSE-S3 default encryption, the TLS-only policy and tags applied by the script. Every one of
the 16 built assets was byte-identical to the Workshop Studio release manifest for the commit, the
stamped Code Editor template included, so the pins the script computed equalled the values Studio
pins.

## Lab run

The host steps ran through AWS Systems Manager as the participant user with the guide's own
terminal commands; the rubric freeze and the live comparison ran in the AgentEats app, signed in
as the stack's participant. The solution files were applied before each check, as the guide's
Running behind path does, so these are runs of the reference skill and recovery check.

| Lab | Live comparison (checks passed without / with the skill) | Receipt |
|---|---|---|
| Midweek Munch | 4 of 7 / 7 of 7 | RECOVERED; practice 7 of 7, regression 9 of 9; kit exported |
| Friday Frenzy | 2 of 7 / 7 of 7 | RECOVERED; practice 9 of 9, regression 15 of 15; `terminate --owner settlement` refused by policy (denied by default); the checkpoint authorized once and committed; kit exported |
| Super Bowl Sunday | 2 of 7 / 7 of 7 | RECOVERED 20 of 20; 732 orders without a ticket at the incident, the slot stalled 61 s, 9,870 dead tuples fully retained while the export held its snapshot; one `resume_consumer` and one `release_horizon` authorization consumed; the slot survived with 105 contiguous acknowledgements; the best VACUUM after the release left 546 of 130,368 pinned dead tuples; 10,587 of 10,587 orders committed once with 10,587 tickets; kit exported |

Receipts and app signals the proof read on this stack: Customer impact's Live signals drew the
stack's own CloudWatch metrics, and the Trace showed each agent call from `aws/spans`. The six
agent runs and twelve reviewer calls ran on the Bedrock global inference profiles for Claude Opus 5
and Claude Sonnet 5.

Timeline (UTC): Midweek start 04:21, comparison 04:3x, finish 04:38 to 04:40; Friday start 04:41,
comparison 04:48 to 04:53, finish to 04:54; Sunday start 04:55, comparison 05:03 to 05:11, finish
to 05:12.

## Teardown

`deploy.py teardown --region us-west-2 --delete-bucket --yes`: the stack deleted in 36 minutes
(Code Editor 14 min 36 s, AgentCore 1 min 17 s, Database 20 min 2 s, Network under 2 min), then
the script removed the retained ECR repository (the agent image) and the CloudWatch Logs resource
policy `TransactionSearchXRayAccess-e2adbc8b0`, found Aurora's exported log group already absent,
and emptied and deleted the assets bucket. No evaluations results bucket or key existed, because
the stack ran with `EvaluationProvider=backend`.

Checked afterwards with the account's own credentials: no `eval-skills-own-account` stack in any
state but `DELETE_COMPLETE` (six nested and parent stacks deleted), no bucket, no ECR repository,
no Logs resource policy for this WorkshopId, no KMS alias.

## Leftovers and cost notes

Left in the account, by design: two CloudWatch log groups that Lambda created on first use
(`/aws/lambda/eval-skills-own-account-Cod-EditorLauncherFunction-…` and
`…-CodeEditorSta-SecretReader-…`, no retention set, a few kilobytes), and the CloudWatch
Transaction Search account setting. This Region had Transaction Search off before the proof: the
stack's `TransactionSearch` custom resource turned it on at 03:53:39 UTC (destination
`CloudWatchLogs`, 100% indexing), which made X-Ray create the shared log groups `aws/spans` (30-day
retention) and `/aws/application-signals/data` (no retention set), both empty at 0 bytes after
teardown. The teardown leaves the setting and the two groups alone, because other stacks may use
them; the account owner decides whether to turn Transaction Search off and delete the groups by
hand ([Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search.html)).

Billable resources existed from 03:37 to 05:50 UTC, about 2 hours 13 minutes: Aurora PostgreSQL
(two `db.r8g.large` instances, storage, Database Insights Advanced) and an RDS Proxy; one
`c7g.xlarge` EC2 host with its volume; a NAT gateway and an Elastic IP; two CloudFront
distributions; Cognito; Amazon Location; Bedrock AgentCore Runtime, Gateway and Policy; one
CodeBuild image build; ECR storage for one image; Secrets Manager secrets; KMS; CloudWatch logs,
metrics, Database Insights and Transaction Search; S3 for 57 MB of assets; and Bedrock model calls
for six agent runs and twelve reviews. Prices change, so the page links each pricing page rather
than quoting figures.

## What this proves and does not prove

It proves the page's deploy, lab and teardown steps on one build host (macOS, Python 3.13.14) in
this Region, with assets identical to the Studio release. It does not prove the clone and
remote-readability steps against GitHub (the repository was private at proof time), a Linux or
Windows build host, or a participant's own account's quotas. The remote check is a warning, never a
refusal, because the stack reads the source bundle from the participant's own bucket.
