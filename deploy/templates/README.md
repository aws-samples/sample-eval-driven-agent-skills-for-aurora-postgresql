# Workshop Studio assets

Workshop Studio uploads every file in this directory to the build assets
bucket. The parent template in `static/eval-skills-main.yml` resolves these
objects through `AssetsBucketName` and `AssetsBucketPrefix`.

| Asset | Purpose |
|---|---|
| `eval-skills-vpc.yml` | Private Code Editor/app subnet, isolated database subnets, public NAT infrastructure, routing, and security groups. |
| `eval-skills-database.yml` | Aurora PostgreSQL 18.6 on R8g writer plus scenario reader, generated credentials, private networking, Performance Insights, and the scenario cluster parameter group, and a dedicated TLS RDS Proxy for the participant Midweek workload. |
| `eval-skills-agentcore.yml` | AgentCore policy engine, Gateway role, and MCP Gateway. Declares the executor target and its five Cedar permits; the AgentEats Agent's diagnostics target, its ten Cedar permits and the forbid on executor tools for the agent's role; Gateway application-log and trace delivery; and the custom resource that turns on CloudWatch Transaction Search (never off). |
| `agentcore-executor.zip` | The executor Lambda for the AgentCore Gateway target, built by the source script scripts/build-executor-asset.sh; RELEASE_ASSETS.sha256 pins it. |
| `agentcore-diagnostics.zip` | The diagnostics Lambda (python3.13, arm64) behind the `AgentEatsDiagnostics` target, built by the source script `scripts/build-diagnostics-asset.sh`. RELEASE_ASSETS.sha256 pins it, and the parent template's `DiagnosticsCodeSha256` makes the stack refuse any other upload. |
| `diagnostics-tools.json` | The tool catalog the same build writes beside the zip. The target's inline tool schema is generated from it (`scripts/diagnostics_target.py`); it is not read at deploy time. |
| `eval-skills-live-agent.yml` | Builds the source-pinned ARM64 AgentEats Agent, verifies health, authentication and its refusal to start without a Gateway, and deploys a digest-pinned AgentCore Runtime with Cognito JWT authorization. The Runtime role can invoke the model and the Gateway and write its own telemetry, nothing else. |
| `eval-skills-code-editor.yml` | Code Editor, checksum-verified source bootstrap, FastAPI, TanStack Start, nginx, systemd, CloudFront, private CloudFront VPC origins and app WAF, and the restricted Amazon Location map key. |
| `eval-skills-source.zip` | Exact companion source working tree, enforced by `scripts/verify-source-bundle.sh`. |
| `midweek-jdbc.zip` | Four pinned JDBC/runtime JARs. Bootstrap verifies their exact names, sizes and SHA-256 values against the source dependency manifest before compiling the live workload. |
| `eval-skills-source.json` | Exact source revision, archive SHA-256, and file count generated with the ZIP. |

Do not move nested templates into `static/`; Workshop Studio expects the main
template there and uploads nested deployment assets from this directory.

The maintainer must upload the reviewed deployment assets before publication, with the Studio
repository's `scripts/publish-assets.py`: it refuses an upload whose local pin is not the one the
bucket holds unless `--repin` names the new pin, diffs by content hash, deletes only superseded
evaluator and launcher keys and reads every object back. Never run a bare `aws s3 sync --delete`
from a checkout pinned ahead of the published build.
`build-source-bundle.sh` synchronizes `SourceRevision`, `SourceArchiveSha256` and `InfrastructureRevision`
in the main template and contentspec with the archive metadata. Bootstrap checks
that checksum before extraction and writes `/workshop/.source-revision`.
Changing a bundle alone does not update an existing running host; verify or
replace the event deployment using the established event lifecycle.

Both CloudFront distributions use private VPC origins. No per-account DNS or
certificate setup is required; `VPC_ORIGIN_HANDOFF.md` in the Workshop Studio repository
records the accepted internal-HTTP risk and hosted acceptance gate.

The source ZIP also includes the NYC PMTiles archive, six glyph packs, four map
markers and two MapLibre worker modules. No separate map ZIP is required.
See source `docs/map-assets.md` for the integrity and attribution contract.

The complete working copy contains fifteen assets including this README and the versioned
`agentcore-evaluator-<source-revision>.zip`. Never sync with `--delete` from a clone missing
any ZIP. Rebuild the JDBC archive with
source `scripts/prepare-midweek-runtime.py package --output <studio>/assets/midweek-jdbc.zip`.
Rebuild the diagnostics pair from the same clean source commit as the source ZIP, before
the ZIP: source `scripts/build-diagnostics-asset.sh <studio>/assets/agentcore-diagnostics.zip`
(it also writes `diagnostics-tools.json`), then `scripts/build-source-bundle.sh`, which runs
`scripts/set-source-pins.py`. `validate-content.py` refuses a zip whose first-party files or
locked wheels differ from the bundle's. The zip is reproducible only on one build host, so
pin the bytes that are uploaded.

## Managed reviewer package (in test)

`eval-skills-evaluations.yml` provisions two AgentCore code-based evaluators. The source-bundle
build creates `agentcore-evaluator-<source-revision>.zip`; upload that exact versioned asset
with the complete asset set. The validator checks its executable files and rubrics against
the source ZIP. `EvaluationProvider` remains `backend` until deployed parity and Sunday
reviewer timing pass. Select `agentcore` explicitly for that validation. No Runtime prompt
or answer logging is enabled by this stack.

## Static analysis suppressions

Six templates carry per-resource `Metadata` that silences scanner findings the workshop accepts or
that do not apply: `Metadata.checkov.skip` (a check ID and a `comment` each) and
`Metadata.guard.SuppressedRules` (an AWS Guard Rules Registry rule name, with its reason in the
comment lines above it). Metadata is not a resource property, so none of it changes a deployed
setting; a change to this table is a decision to review, not a formality. Hosts run 72 hours in
event accounts, CloudFront serves the default `*.cloudfront.net` hostname, and the secrets are
read by several roles and by CloudFormation dynamic references.

| Rule | Resources | Why |
|---|---|---|
| `CKV_AWS_149`, `SECRETSMANAGER_USING_CMK` | the five generated secrets | A customer managed key needs a key policy grant for every reader, and a missed grant locks participants out of a 72-hour account. |
| `SECRETSMANAGER_ROTATION_ENABLED_CHECK` | the five generated secrets | No rotation Lambda exists, and rotating the Code Editor token, the sign-in password or the database password mid-event breaks participants. |
| `CKV_AWS_174`, `CLOUDFRONT_CUSTOM_SSL_CERTIFICATE` | both distributions | No custom domain, so no ACM certificate; CloudFront fixes the default certificate's minimum TLS version. |
| `CKV_AWS_86`, `CLOUDFRONT_ACCESSLOGS_ENABLED` | both distributions | No log bucket in the stack, and the Code Editor URL carries its token in the query string, which a log would store. |
| `LAMBDA_CONCURRENCY_CHECK` | the eight functions | A reservation can fail stack creation in an event account with a low concurrency quota (see the comment on `ExecutorFunction`). |
| `LAMBDA_DLQ_CHECK` | the eight functions | Gateway and evaluator calls are synchronous, and custom resource outcomes return to CloudFormation. |
| `LAMBDA_INSIDE_VPC` | the eight functions | They call public AWS APIs; the workshop has no VPC endpoints and three stacks have no subnet input. |
| `IAM_NO_INLINE_POLICY_CHECK` | fourteen roles | Each inline policy belongs to its role alone; a managed policy would be another resource with the same permissions. |
| `CLOUDWATCH_LOG_GROUP_ENCRYPTED` | three log groups | Short retention, deleted with the stack; a key would add grants for the RDS export and the diagnostics role. |
| `CKV_AWS_18`, `CKV_AWS_21`, `S3_BUCKET_LOGGING_ENABLED`, `S3_BUCKET_VERSIONING_ENABLED`, `S3_BUCKET_DEFAULT_LOCK_ENABLED` | `ResultsBucket` | A 14-day expiry, no log bucket, and no noncurrent-version rule; versioning and Object Lock would outlast the expiry. |
| `S3_BUCKET_NO_PUBLIC_RW_ACL` | `ResultsBucket` | False positive: no ACL is set, ACLs are disabled and all four public access blocks are on. |
| `CKV_AWS_136` | `Images` | AES256 repository retained at teardown; changing the encryption replaces it. |
| `CODEBUILD_ENCRYPTION_KEY_RULE` | `Build` | The project has no artifacts or cache to encrypt; its logs use the stack's KMS key. |
| `RDS_AUTOMATIC_MINOR_VERSION_UPGRADE_ENABLED` | both instances | `false` is the engine pin the version rules require. |
| `RDS_MASTER_USER_PASSWORD_USES_SECURE_PARAMETER`, `RDS_MULTI_AZ_SUPPORT`, `RDS_STORAGE_ENCRYPTED` | both instances (and `ClusterParameterGroup` for the last) | False positives: instances inherit the cluster's dynamic-reference password, Aurora replicates storage across zones, and `DatabaseCluster` sets `StorageEncrypted`. |
| `EC2_SECURITY_GROUP_EGRESS_OPEN_TO_WORLD_RULE`, `SECURITY_GROUP_EGRESS_ALL_PROTOCOLS_RULE` | `CodeEditorSecurityGroup` | Bootstrap packages and AWS APIs leave through the NAT gateway; ingress is the CloudFront prefix list on port 80. |
| `NO_UNRESTRICTED_ROUTE_TO_IGW`, `SUBNET_AUTO_ASSIGN_PUBLIC_IP_DISABLED` | `PublicDefaultRoute`, the six subnets | The public subnet holds the NAT gateway; the other subnets set `MapPublicIpOnLaunch: false`, which the rule flags by presence. |

Checked here with Checkov 3.4.11 and cfn-guard 3.2.1 on the AWS Guard Rules Registry 1.0.2 rule
text: every Checkov skip, and the cfn-guard rules for which 1.0.2 has a body that reads
`SuppressedRules` and reproduces the finding (`LAMBDA_*`, `IAM_NO_INLINE_POLICY_CHECK`,
`CLOUDWATCH_LOG_GROUP_ENCRYPTED`, `RDS_AUTOMATIC_MINOR_VERSION_UPGRADE_ENABLED`,
`RDS_MULTI_AZ_SUPPORT`, `NO_UNRESTRICTED_ROUTE_TO_IGW`, `S3_BUCKET_DEFAULT_LOCK_ENABLED`,
`S3_BUCKET_LOGGING_ENABLED`, `S3_BUCKET_VERSIONING_ENABLED`), plus `RDS_STORAGE_ENCRYPTED` on the
two instances and `SUBNET_AUTO_ASSIGN_PUBLIC_IP_DISABLED` on `PublicSubnet`.

Not proven, and unverified until a new scan of a published build:

- Rules with no body in registry 1.0.2: `CLOUDFRONT_ACCESSLOGS_ENABLED`,
  `CLOUDFRONT_CUSTOM_SSL_CERTIFICATE`, `SECRETSMANAGER_ROTATION_ENABLED_CHECK`,
  `SECRETSMANAGER_USING_CMK`, `CODEBUILD_ENCRYPTION_KEY_RULE`,
  `EC2_SECURITY_GROUP_EGRESS_OPEN_TO_WORLD_RULE`, `SECURITY_GROUP_EGRESS_ALL_PROTOCOLS_RULE`,
  `RDS_MASTER_USER_PASSWORD_USES_SECURE_PARAMETER` and `S3_BUCKET_NO_PUBLIC_RW_ACL`.
- Findings the 1.0.2 text did not reproduce: `SUBNET_AUTO_ASSIGN_PUBLIC_IP_DISABLED` on the five
  private and database subnets, and `RDS_STORAGE_ENCRYPTED` on `ClusterParameterGroup`.

The entries stay because a newer registry may honor them. Do not assume they silence a scanner
until a scan shows it.
