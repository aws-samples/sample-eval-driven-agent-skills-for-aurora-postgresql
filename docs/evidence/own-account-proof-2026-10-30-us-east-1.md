# Own-account proof, us-east-1, 30 October 2026

One full run of [Run AgentEats in your own account](../run-in-your-own-account.md) in a non-event account:
deploy from a clean clone, all three labs to a RECOVERED receipt with a live comparison each,
teardown with the bucket, and a check for leftovers. The [us-west-2 proof](own-account-proof-2026-10-30-us-west-2.md)
ran in parallel from the same clone.

| Item | Value |
|---|---|
| Account | The maintainer's development account, not a Workshop Studio event |
| Region | us-east-1 |
| Source commit | `3b716263654f6a80da9ad16aaaf38c2e84ca6a2e`; the tag `own-account-2026-10-30` names the release commit, whose `deploy/` code differs from this one only in `preflight.py` (the remote check warns instead of refusing) and in tests |
| Clone | `git clone` of a local bare mirror of the repository, checked out at the commit, with `--repo-url ../mirror.git`; the GitHub repository was not readable without sign-in at proof time, so the clone and the remote-readability check on the page were not exercised against GitHub |
| Build host | macOS (Darwin 25.6), Python 3.13.14 (Homebrew), git 2.54, Info-ZIP 3.0, a fresh virtual environment from `deploy/own-account/requirements.txt` |
| Command | `.venv/bin/python deploy/own-account/deploy.py deploy --region us-east-1 --repo-url ../mirror.git` |
| CI | The proof commit's CI run failed on two test-only faults fixed in 128be7d1 and 1176a0c0 (an email-like token in a test URL; a test fixture that assumed git's default branch) and on transient ECR Public manifest errors in the ARM64 jobs; the release commit is green |

## Measured times

| Step | Time |
|---|---|
| `check` (13 findings, all OK) | 2.7 s |
| Asset build, 16 files (cold: the diagnostics wheels downloaded) | 19.8 s, of which the diagnostics package 16.9 s |
| Upload to `eval-skills-own-account-<account>-us-east-1/releases/3b716263…/`, every object read back and hash-verified | 22.0 s |
| Stack `eval-skills-own-account`, `create-stack` 03:34:42 to `CREATE_COMPLETE` 04:15:07 UTC | 2,429.7 s (40 min 30 s) |
| NetworkStack / DatabaseStack / AgentCoreStack / CodeEditorStack complete | 03:37:22 / 03:52:00 / 03:55:03 / 04:15:06 UTC |
| Teardown, `delete-stack` 05:09:36 to the bucket deleted 05:52:38 UTC | 2,583.4 s (43 min 3 s) |

Every one of the 16 built assets was byte-identical to the Workshop Studio release manifest for the
commit, the stamped Code Editor template included, so the pins the script computed equalled the
values Studio pins. The first attempt was stopped by the operator after its build, to relaunch the
command detached from the terminal; it had already created the bucket, so the second attempt took
the existing-bucket path ("Block Public Access verified, nothing changed") and uploaded all 16
objects.

## Lab run

The host steps ran through AWS Systems Manager as the participant user with the guide's own
terminal commands; the rubric freeze and the live comparison ran in the AgentEats app, signed in
as the stack's participant. The solution files were applied before each check, as the guide's
Running behind path does, so these are runs of the reference skill and recovery check.

| Lab | Live comparison (checks passed without / with the skill) | Receipt |
|---|---|---|
| Midweek Munch | 2 of 7 / 7 of 7 | RECOVERED 15 of 15; practice 7 of 7, regression 9 of 9; both services acknowledged version 2, recycled after the acknowledgement, the menu app service restarted at version 2; 55,988 of 55,988 accepted orders committed once; 668 of 668 service b requests failed during the incident with a positive pinning sample; kit exported |
| Friday Frenzy | 2 of 7 / 7 of 7 | RECOVERED; practice 9 of 9, regression 15 of 15; `terminate --owner settlement` refused by policy (denied by default); one `request_checkpoint` authorization consumed and the checkpoint committed with the lock cleared; kit exported |
| Super Bowl Sunday | 1 of 7 / 7 of 7 | RECOVERED 20 of 20; 732 orders without a ticket at the incident, the slot stalled 61 s, 9,828 dead tuples fully retained while the export held its snapshot; one `resume_consumer` and one `release_horizon` authorization consumed; the slot survived with 107 contiguous acknowledgements; the best VACUUM after the release left 588 of 145,908 pinned dead tuples; 11,847 of 11,847 orders committed once with 11,847 tickets; kit exported |

App surfaces the proof read on this stack: Customer impact's Live signals drew the stack's own
CloudWatch metrics (394 pinned sessions during Midweek's incident), and the Trace showed each agent
call from `aws/spans`. The six agent runs and twelve reviewer calls ran on the Bedrock global
inference profiles for Claude Opus 5 and Claude Sonnet 5.

Timeline (UTC): Midweek start 04:17, comparison 04:26 to 04:32, finish 04:32 to 04:35; Friday start
04:36, comparison 04:44 to 04:50, finish to 04:51; Sunday start 04:51, comparison 04:58 to 05:08,
finish to 05:08.

## Teardown

`deploy.py teardown --region us-east-1 --delete-bucket --yes`: the stack deleted in about 42
minutes (Code Editor 20 min 2 s, AgentCore 1 min 17 s, Database 20 min 2 s, Network under 2 min),
then the script removed the retained ECR repository (the agent image), found no Logs resource
policy for this WorkshopId (the account already had a `TransactionSearchXRayAccess` policy, so the
stack's custom resource wrote none) and no exported Aurora log group, and emptied and deleted the
assets bucket. No evaluations results bucket or key existed, because the stack ran with
`EvaluationProvider=backend`.

Checked afterwards with the account's own credentials: no `eval-skills-own-account` stack in any
state but `DELETE_COMPLETE` (six nested and parent stacks deleted), no bucket, no ECR repository, no
VPC, no Logs resource policy for this WorkshopId, no KMS alias.

## Leftovers and cost notes

Left in the account, by design: two CloudWatch log groups that Lambda created on first use
(`/aws/lambda/eval-skills-own-account-Cod-EditorLauncherFunction-…` and
`…-CodeEditorSta-SecretReader-…`, no retention set, 0 bytes stored), and the CloudWatch
Transaction Search account setting (`CloudWatchLogs`, `ACTIVE`, 100% indexing). In this Region the
setting and its shared log groups `aws/spans` and `/aws/application-signals/data` predate the proof
(created 26 May 2026, 30-day retention, holding other stacks' data), so the stack's
`TransactionSearch` custom resource changed nothing and the teardown left them alone. In an account
where the stack turns the setting on, those two groups appear with it and stay after teardown; the
us-west-2 record shows that case.

Billable resources existed from 03:35 to 05:53 UTC, about 2 hours 18 minutes: Aurora PostgreSQL
(two `db.r8g.large` instances, storage, Database Insights Advanced) and an RDS Proxy; one
`c7g.xlarge` EC2 host with its volume; a NAT gateway and an Elastic IP; two CloudFront
distributions and the AWS WAF web ACL; Cognito; Amazon Location; Bedrock AgentCore Runtime, Gateway
and Policy; one CodeBuild image build; ECR storage for one image; Secrets Manager secrets; KMS;
CloudWatch logs, metrics, Database Insights and Transaction Search; S3 for 57 MB of assets; and
Bedrock model calls for six agent runs and twelve reviews. Prices change, so the page links each
pricing page rather than quoting figures.

## What this proves and does not prove

It proves the page's deploy, lab and teardown steps on one build host (macOS, Python 3.13.14) in
this Region, with assets identical to the Studio release. It does not prove the clone and
remote-readability steps against GitHub (the repository was private at proof time), a Linux or
Windows build host, or a participant's own account's quotas. The remote check is a warning, never a
refusal, because the stack reads the source bundle from the participant's own bucket.
