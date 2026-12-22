# Run AgentEats in your own account

This page deploys the DAT432 workshop stack into an AWS account you own, so you can run the three
labs without a Workshop Studio event. It is a self-service path: no facilitator supports it, and
its costs are yours.

## What you get and what it costs

The stack is the AgentEats app and Incident Lab on one Code Editor host behind Amazon CloudFront;
Amazon Aurora PostgreSQL 18.6 with a writer, a reader and an Amazon RDS Proxy; the AgentEats Agent
on Amazon Bedrock AgentCore Runtime with an AgentCore Gateway and Policy engine; and Amazon Cognito
sign-in. The host and the database run until you tear the stack down, so the cost is per hour of
existence, not per lab. Prices change, so each row links to the current pricing page.

| Resource the stack creates | Pricing |
|---|---|
| Amazon Aurora PostgreSQL (two `db.r8g.large` instances, storage, Database Insights Advanced) | [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/) |
| Amazon RDS Proxy | [RDS Proxy pricing](https://aws.amazon.com/rds/proxy/pricing/) |
| Amazon EC2 (the Code Editor host and its volume) | [EC2 pricing](https://aws.amazon.com/ec2/pricing/on-demand/) |
| NAT gateway and Elastic IP address | [VPC pricing](https://aws.amazon.com/vpc/pricing/) |
| Amazon CloudFront (two distributions, private VPC origins) | [CloudFront pricing](https://aws.amazon.com/cloudfront/pricing/) |
| AWS WAF (us-east-1 only) | [WAF pricing](https://aws.amazon.com/waf/pricing/) |
| Amazon Cognito | [Cognito pricing](https://aws.amazon.com/cognito/pricing/) |
| Amazon Location Service (map key) | [Location pricing](https://aws.amazon.com/location/pricing/) |
| Amazon Bedrock model calls (Claude Opus 5, Claude Sonnet 5) | [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) |
| Amazon Bedrock AgentCore (Runtime, Gateway, Policy, Evaluations) | [AgentCore pricing](https://aws.amazon.com/bedrock/agentcore/pricing/) |
| Amazon CloudWatch (logs, Database Insights, Transaction Search, X-Ray spans) | [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) |
| AWS Key Management Service (KMS) | [KMS pricing](https://aws.amazon.com/kms/pricing/) |
| AWS Lambda | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) |
| AWS CodeBuild (builds the agent image) | [CodeBuild pricing](https://aws.amazon.com/codebuild/pricing/) |
| Amazon Elastic Container Registry (ECR) | [ECR pricing](https://aws.amazon.com/ecr/pricing/) |
| AWS Secrets Manager | [Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/) |
| Amazon S3 (the assets bucket and the evaluations results bucket) | [S3 pricing](https://aws.amazon.com/s3/pricing/) |

Measured deploy time, from `create-stack` to `CREATE_COMPLETE`, in the proof of 30 October 2026:
40 minutes 30 seconds in us-east-1 and 43 minutes 26 seconds in us-west-2, from a clean clone on a
macOS laptop. The build and upload before it took under a minute. Aurora takes about 15 of those
minutes and the Code Editor host, which builds the app, about 20. The proof built the packages on
macOS with Python 3.13.14 and every one of the 16 files matched the Workshop Studio release byte for
byte; a Linux build should match too, because the Lambda wheels are hash-locked manylinux arm64
files, and Windows is untested. If a deploy from another machine misbehaves, compare its build
first.

### What one run costs

List prices in us-east-1 on 6 November 2026, before tax and Free Tier. Your cost depends on Region,
usage and agreements. Check the linked pricing pages or the
[AWS Pricing Calculator](https://calculator.aws/).

**While the stack exists.** These resources bill by the hour, whether or not you are in a lab.

| Resource | List price | Per hour |
|---|---|---:|
| Aurora PostgreSQL, two `db.r8g.large` instances on Aurora Standard storage | $0.276 per instance-hour | $0.552 |
| Database Insights Advanced, for the cluster's 4 vCPUs | $0.0125 per vCPU-hour | $0.050 |
| RDS Proxy, for the cluster's 4 vCPUs | $0.015 per vCPU-hour | $0.060 |
| Code Editor host, `c7g.xlarge` (or the alternative the launcher picks) | $0.145 per hour | $0.145 |
| Host volume, 60 GB gp3 | $0.08 per GB-month | $0.007 |
| NAT gateway | $0.045 per hour | $0.045 |
| Public IPv4 address for the NAT gateway | $0.005 per hour | $0.005 |
| **Total** | | **about $0.86** |

Aurora storage ($0.10 per GB-month) and I/O ($0.20 per million requests), NAT gateway data ($0.045
per GB) and the other services in the table above bill by use, by request or by the month.

**Model calls.** The agent runs on Claude Opus 5. One Claude Opus 5 grader and one Claude Sonnet 5
grader review both of a comparison's answers. The table shows what one comparison per lab cost at
list price each time it was measured: on two Workshop Studio test events on 10 November 2026, with
the agent's prompt cache ([record](evidence/model-usage-2026-11-10.md)), and on a deployed stack
on 6 October 2026, before the agent cached its prompt
([record](evidence/model-usage-2026-10-06.md)). The records hold the token counts and price the
graders' shared total half at each model's price.

| Lab | 10 November 2026, with caching, first event | 10 November 2026, with caching, second event | 6 October 2026, before caching |
|---|---:|---:|---:|
| Midweek Munch | $1.64 | $1.64 | $4.82 |
| Friday Frenzy | $2.39 | $3.42 | $5.62 |
| Super Bowl Sunday | $3.08 | $3.48 | $7.47 |
| **Three labs** | **$7.11** | **$8.55** | **$17.90** |

These are measurements, not a quote. The stack you deploy caches, so the 10 November columns
describe it better, but they are two runs. The agent's answers vary from run to run, and with
them its tool calls and what the graders read: the same lab cost $2.39 on one event and $3.42 on
the other, at the same prices. Your cost will differ. Budget for the 6 October column, which is
the highest measured.

**One run.** The deploy (about 45 minutes), the three labs (about 2 hours) and the teardown keep
the stack up for about 3 hours. That is about $2.60 of hourly resources. With the model calls
measured on 10 November, a run comes to about $10 to $11 in all; with the 6 October figures,
about $20.50. Model calls are most of it either way. A comparison you repeat adds its cost
again, and the optional coding coach also calls Amazon Bedrock and is not counted here.

**Lower the cost.**

- Tear the stack down as soon as you finish ([Tear down](#tear-down)). The hourly resources bill
  until you do.
- Keep one pair per comparison. The Incident Lab also offers 3 or 5 pairs. Each pair repeats both
  investigations and all four reviews, so 5 pairs cost about five times as much.
- The stack already calls the models through global cross-Region inference, whose list price is
  10% below the Regional price.
- Input was 96% of the agent's tokens on 6 October, because each turn sends the instructions,
  the skill and the tool results so far again. The agent now caches that repeated start of each
  request, and Amazon Bedrock lists cached input reads at a tenth of the input price. On the
  10 November runs that took a bit under half off: priced without the cache, the same tokens
  would have cost $12.82 and $16.03, not $7.11 and $8.55. The rest of the difference from
  6 October is that the agent and the graders read fewer tokens in most runs.
  Evaluate's token line shows each comparison's cache reads and writes; writes list at 1.25 times
  the input price.
- Choose the Aurora storage configuration from measured I/O. See the next section.

#### Aurora Standard or Aurora I/O-Optimized

The stack runs on **Aurora Standard**. Its template sets no storage type, and Standard is the
default. The two configurations price the same cluster differently.

| For this stack | Aurora Standard (in use) | Aurora I/O-Optimized |
|---|---|---|
| Each `db.r8g.large` instance | $0.276 an hour | $0.359 an hour, 30% more |
| Storage | $0.10 per GB-month | $0.225 per GB-month |
| Read and write I/O | $0.20 per million requests | No charge |

AWS's rule is to choose I/O-Optimized when I/O is 25% or more of your Aurora spend, and Standard
below that. This stack's prices show where the rule comes from. Moving the two instances to
I/O-Optimized adds $0.166 an hour. That pays off only when the cluster would otherwise bill more
than $0.166 an hour of I/O, about 830,000 requests an hour. At that point, I/O is about 23% of the
cluster's Aurora cost, close to the 25% rule. Below it, Standard costs less. A larger database
moves the point up a little, because I/O-Optimized storage costs more per GB.

| If I/O is | Choose |
|---|---|
| Under about 25% of your Aurora spend (here, under about 830,000 requests an hour) | Aurora Standard |
| 25% or more of your Aurora spend | Aurora I/O-Optimized |

This stack's I/O has not been measured yet. It depends on when the labs' traffic runs, so the
average over the stack's whole life decides, not the busiest minute. Before you switch, add up
the cluster's `VolumeReadIOPs` and `VolumeWriteIOPs` CloudWatch metrics over a full run. AWS
Compute Optimizer recommends a storage configuration from the same metrics. A cluster can move to
I/O-Optimized once every 30 days and back to Standard at any time. On these instances, which have
no local NVMe storage, the switch needs no downtime.

## Before you start

- An AWS account where you have administrator access.
- A Region. `us-east-1` is recommended. `us-west-2` is supported, without the AWS WAF web ACL on
  AgentEats (CloudFront accepts one only from us-east-1); sign-in and the origin header still apply.
- Amazon Bedrock access to Claude Opus 5 and Claude Sonnet 5 through their global inference
  profiles. In a new account, complete the Anthropic first-use form when Bedrock asks for it; see
  [Bedrock model access](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html).
- Three service-linked roles: `rds.amazonaws.com`, `vpcorigin.cloudfront.amazonaws.com` and
  `application-signals.cloudwatch.amazonaws.com`. `deploy.py check` creates any that are missing.
- Quotas for one Aurora cluster with two `db.r8g.large` instances, one 4-vCPU Graviton instance
  (`c7g.xlarge`, or an alternative the launcher tries), one NAT gateway, two CloudFront
  distributions, and Bedrock tokens per minute for the two models.
- On your machine: git, bash, zip, Python 3.13 with pip (the diagnostics Lambda package is built
  for `python3.13` on arm64 from hash-locked wheels, so a 3.13 interpreter is required), AWS
  credentials for that account that boto3 can use (a named profile goes in `--profile`), and
  network access to PyPI and Maven Central during the build.
- If your account patches new instances when they launch (a State Manager association or a Quick
  Setup patch policy that installs patches), expect the Code Editor host to reboot once during
  setup. `deploy.py check` names such associations; see
  [Accounts that patch new instances](#accounts-that-patch-new-instances).

## Prepare the data

There is no dataset to build. Everything the bootstrap expects ships in this repository: the
scenarios, and the map tiles and glyphs with their attribution in
[`docs/map-assets.md`](map-assets.md). The build downloads the JDBC JARs from Maven Central.

## Start from the event archive

If you downloaded `eval-skills-source.zip` in Code Editor, extract it into a new, empty folder on your computer. On macOS or Linux, extract it in a terminal so the shell launchers keep their executable bits:

```bash
unzip eval-skills-source.zip -d agenteats-source
```

An extractor that discards execute bits breaks those launchers. Open the extracted folder that contains `deploy/` and `README.md` (`agenteats-source`, or one folder inside it). Run these commands there before adding any other files:

```bash
git init -b main
git add --force .
git -c user.name="Workshop participant" -c user.email="participant@example.invalid" commit -qm "Import the event source"
git remote add origin .
```

The import creates a new local commit, so its hash differs from the revision your event shipped. The Studio source manifest (`assets/eval-skills-source.json` in the workshop's Studio repository) records the original revision. The deploy tool packages this local commit and uploads it to your own bucket. Run the check in step 2 under **Deploy**, then continue at step 3. The October deployment measurements on this page come from an earlier revision that step 2 describes. Your event archive contains the revision that shipped with your event.

## Deploy

1. Clone the repository.

   ```bash
   git clone https://github.com/aws-samples/sample-eval-driven-agent-skills-for-aurora-postgresql.git && cd sample-eval-driven-agent-skills-for-aurora-postgresql
   ```

   The repository has been public since 7 December 2026. That day a clone made without
   GitHub credentials matched `main` at `4f75260c`, and `deploy.py check --dry-run` from it
   passed, including the check that the revision is readable on the remote without sign-in.

2. Deploy `main` as you cloned it, or a later commit you have reviewed, and confirm that its Code
   Editor template has the SecretReader log fix of 9 November 2026. Do not deploy an earlier
   revision: its template writes the Code Editor token, the AgentEats password and the database
   password in plaintext to a CloudWatch log group. The October measurements on this page come
   from such a revision. The script packages the templates in your checkout, so check the one it
   will upload:

   ```bash
   grep -q '^  SecretReaderLogs:' deploy/templates/eval-skills-code-editor.yml && echo "This revision includes the SecretReader fix."
   ```

   If the command prints nothing, do not deploy that revision. No run of this script from deploy
   through teardown has been recorded for a revision with the fix yet; the proof records in
   `docs/evidence/` cover that full run for the October revision, which lacks the fix.
   The script deploys the commit you have checked out and refuses a dirty tree. It warns, without
   stopping, when that commit is not on a branch of the remote or the remote is not readable
   without sign-in: the stack reads the source bundle the script uploads to your bucket, never
   the repository, so a fork or a private copy deploys the same way.

3. Create a virtual environment and install the deploy script's requirements.

   ```bash
   python3.13 -m venv .venv && .venv/bin/pip install -r deploy/own-account/requirements.txt
   ```

4. Check your account, Region, tools and Bedrock access. This step creates the three service-linked
   roles if they are missing and changes nothing else.

   ```bash
   .venv/bin/python deploy/own-account/deploy.py check --region us-east-1
   ```

5. Build and deploy.

   ```bash
   .venv/bin/python deploy/own-account/deploy.py deploy --region us-east-1
   ```

   This builds the 16 assets (the seven templates, the source bundle and its pin file, the four
   Lambda packages, the JDBC archive, the tool catalog and the asset README) into
   `.local/own-account/<region>/assets/` (measured: about 20 seconds with a warm package cache,
   about 80 seconds the first time, while the diagnostics wheels download), creates the private bucket
   `eval-skills-own-account-<account>-<region>` in that Region with Block Public Access on,
   uploads the assets under `releases/<commit>/`, creates the stack `eval-skills-own-account` and
   waits for `CREATE_COMPLETE`, printing each stack event. It keeps a record of the stack in
   `.local/own-account/<region>/stack.json`, which `status` and `teardown` read. The commit you
   checked out is the one it deploys: the script refuses a dirty tree or any other revision.

6. Read the result back later.

   ```bash
   .venv/bin/python deploy/own-account/deploy.py status --region us-east-1
   ```

For `us-west-2`, pass `--region us-west-2` to every command. The bucket is created in that Region
because Lambda code must be in the same Region as the function. `--dry-run` prints every AWS call
and makes none. `--profile` names the credentials; `--stack-name` and `--bucket` override the
defaults, and `status` and `teardown` need the same values; `publish` builds and uploads without
creating the stack.

### Accounts that patch new instances

Many accounts run AWS Systems Manager Patch Manager through a State Manager association or a
Quick Setup patch policy. Unless it waits for its schedule, State Manager runs such an
association on a new instance as soon as the instance first comes online, and with its default
`RebootOption` of `RebootIfNeeded` it reboots the instance after installing any patch. For this
stack that is the Code Editor host, a minute or two into its 20-minute setup.

The setup survives that reboot. It runs as the systemd unit `eval-skills-setup.service`, which
starts again on every boot until the setup has finished once, and the setup is safe to run again.
The reboot adds a few minutes to the deploy, and the stack event for the host's setup ends with
"setup resumed across 2 boots after a reboot interrupted it". The host then runs packages newer
than the AMI the template pins, which is your account's policy at work, not the workshop's.

`deploy.py check` warns when an association in the Region installs patches on new instances
at launch and may reboot them. If a deploy still fails while the host sets up, the script reads the
host's console and says whether it rebooted, and which association runs at launch. To keep the
host on the pinned packages, schedule that association with a cron expression and
`ApplyOnlyAtCronInterval` while you deploy, or leave the host out of its targets.

## Use the workshop guide

The Workshop Studio guide's Getting started reads the Event outputs panel. In your own account the
same four values are on the stack's **Outputs** tab (CloudFormation console, stack
`eval-skills-own-account`, **Outputs**): `AgentEatsURL`, `AgentEatsUsername`, `AgentEatsPassword`
and `CodeEditorURL`. On the sign-in page, Username already reads `participant`; paste the value of
`AgentEatsPassword` in Password. Then follow the guide from Lab 1, Midweek Munch, through Lab 2, Friday Frenzy,
and Lab 3, Super Bowl Sunday. Where the guide sends you to the Event Dashboard for the AWS
console, use your own console.

The guide belongs to the Workshop Studio event; no public copy of it is linked from this
repository. There is no facilitator for an own-account run. [START_HERE.md](../START_HERE.md) and
[`docs/workshop-exercises.md`](workshop-exercises.md) describe each lab's steps and commands.

### Who can reach the workshop

Anyone who can read this stack can reach all of it, the database included. The `CodeEditorURL`
output carries the Code Editor token, which opens a shell on the host. The host's role reads the
database secret, and the shell's `.env` holds the database password, because the labs run `psql`.
The same password is in the Code Editor host's setup metadata, which CloudFormation returns to
anyone allowed `cloudformation:DescribeStackResource`. The token is also the header CloudFront
sends to the host, which `cloudfront:GetDistributionConfig` returns. Deploy into an account where
only you can read CloudFormation stacks and CloudFront distributions, and tear the stack down
when you finish.

## Tear down

1. Delete everything the script created, including the assets bucket.

   ```bash
   .venv/bin/python deploy/own-account/deploy.py teardown --region us-east-1 --delete-bucket
   ```

The script asks you to type the stack name to confirm (`--yes` skips the prompt), deletes the
stack and waits for `DELETE_COMPLETE`. With `--delete-bucket` it then removes what the stack
retains on purpose: the Runtime image repository in ECR; the evaluations results bucket and its
KMS key (scheduled for deletion, with a 7-day window), which exist only when the stack was created
with `EvaluationProvider=agentcore`; the CloudWatch Logs resource policy
`TransactionSearchXRayAccess-<WorkshopId>`; and Aurora's exported PostgreSQL log group. Last, it
empties and deletes the assets bucket, when the script created it. A bucket of your own that you
named with `--bucket` is left as it is. If you deployed more than once, it also removes what the
earlier stacks of that name left, but not an assets bucket an earlier deploy created under another
`--bucket` name. Without `--delete-bucket` it deletes only the stack and
lists those leftovers with the command that removes them. Measured teardown time, from
`delete-stack` to the bucket gone: 43 minutes 3 seconds in us-east-1 and 37 minutes 20 seconds in
us-west-2, most of it Aurora and the Code Editor host.

Two things stay by design. The CloudWatch Transaction Search account setting stays on, because it
is an account setting other stacks may use; if the stack turned it on in your Region, X-Ray also
created the shared log groups `aws/spans` and `/aws/application-signals/data`, which stay with it.
To turn it off and remove them by hand, follow
[Transaction Search](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/CloudWatch-Transaction-Search.html).
The CloudWatch log groups that Lambda, CodeBuild and the AgentCore Runtime created on first use
stay too. They hold no secrets and never expire on their own; delete them by hand.

A stack deployed from a revision whose Code Editor template has no `SecretReaderLogs` resource
(the check in step 2 under **Deploy** prints nothing) is affected, whenever it was deployed: this
includes the October revision that the proof records below ran and every revision before the fix.
It left a `SecretReader` log group, named `/aws/lambda/<stack>-SecretReader-<suffix>`, that holds
that stack's Code Editor token, AgentEats password and database password in plaintext, and teardown
does not remove it. To find the revision a stack came from, read `revision` in
`.local/own-account/<region>/stack.json` while the stack exists (teardown removes the file), or
the `releases/<commit>/` folder in your assets bucket until the bucket is deleted. Delete that log
group. If such a stack is still running, tear it down and deploy again from a
revision that passes the check, because its passwords were in that log.

To check nothing is left, list your CloudFormation stacks, S3 buckets, ECR repositories and
CloudWatch log groups in the Region, and open KMS to confirm the keys show pending deletion. The
proof records are in `docs/evidence/`:
[us-east-1](evidence/own-account-proof-2026-10-30-us-east-1.md) and
[us-west-2](evidence/own-account-proof-2026-10-30-us-west-2.md).

## Adapt it to your own data

The scenarios, skills and recovery checks live in the repository, and the repository has no
separate adaptation guide. Each lab's runbook, starter skill, starter recovery check,
solutions, inspection SQL and Incident Lab cards are in `labs/<NN>/`; the Incident Lab's three labs
are data-driven from those folders. The live runs, recovery check engine and participant CLI are
in `workshop/`. Start with [`docs/repository-guide.md`](repository-guide.md), then
[`docs/workshop-exercises.md`](workshop-exercises.md), [`docs/incident-lab.md`](incident-lab.md)
and the [testing kit playbook](testing-kit-playbook.md), which explains how to reuse the
evaluation loop on your own agent.
