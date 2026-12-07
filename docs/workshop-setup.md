# Workshop setup

Read [Terms you’ll use](terms.md) for the shared introduction to evals.
The [shared skill-evaluation playbook](skill-evaluation-playbook.md) separates learning records from live recovery in all three labs.

> Scope: running the shipped product locally and in Workshop Studio. The
> participant path is the three-incident guided week in
> [the participant exercises](workshop-exercises.md); the deterministic scenario
> tooling under `scenarios/` and the [retained mechanism reference](storefront-mechanisms.md)
> remain maintainer material.

The repository has three deliberately separate operating modes. Do not infer
one mode's proof from another.

| Mode | Purpose | Aurora required | What it proves |
|---|---|---:|---|
| **Offline product and acceptance** | Develop the storefront, Incident Lab, skills, deterministic scenarios, and release gates. | No | Product behavior and deterministic contracts. |
| **Live mechanism calibration** | Measure retained mechanisms and specialist evidence against a disposable Aurora PostgreSQL cluster. | Yes | The mechanism and guarded tool behavior actually exercised in that run. |
| **Workshop Studio** | Host the participant path, Code Editor, and private Aurora resources. | Yes | The deployed event surfaces that were actually exercised. |

No supported mode requires a publicly accessible database.

## Storefront pricing and checkout

Menu prices and the bag use the same applied promotion. Before a participant
applies `GAMEDAY40`, show regular prices; applying it updates the menu, dish page,
and bag together. An invalid replacement code leaves an existing valid promotion
intact. The backend calculates the final price from its trusted catalog.

Checkout feedback appears beside **Place order**, including connection failures.
Keep the bag when an order cannot be confirmed, prevent duplicate submissions,
and disable edits while a request is in flight. A timeout is not proof that an
order failed to commit; check order history before submitting again.

A preview serving recorded incident receipts still needs its own live storefront
database configuration. Verify the selected Aurora transport and existing
storefront tables before enabling checkout; displaying a receipt does not prove
that new orders can be placed. Never reset incident data to repair this connection.

## Prerequisites

- Python 3.13+
- Node.js 22+
- `npm`
- AWS CLI v2 and AWS credentials only for live rehearsal or hosted validation
- Live storefront operation needs the configured Aurora transport: private
  writer connectivity and credentials for psycopg, or the provisioned cluster
  ARN, secret ARN and IAM permissions for Data API. Use the generated private
  `.env`; do not copy credentials into commands or participant reports.
- Participant model comparisons need the event's AgentCore Runtime, Gateway and
  Bedrock access. Authored Python practice is offline and does not inject a live
  incident; the `live <lab>` runs do, on the event's Aurora writer.

Install the five Python packages:

```bash
./scripts/install.sh
```

Install frontend dependencies when the lockfile changes:

```bash
(cd agenteats-app && npm ci)
```

## Canonical Product Path

Start the backend against the provisioned workshop environment, then start the
canonical storefront and Incident Lab:

```bash
./scripts/run-backend.sh
./scripts/run-agenteats.sh
```

Open the storefront at `http://127.0.0.1:3000/` and Incident Lab at
`http://127.0.0.1:3000/lab`. `/agenteats` redirects to the storefront for
compatibility.

For a local production-build check, build and start from `agenteats-app/`:
`NITRO_PRESET=node-server npm run build`, then
`HOST=127.0.0.1 PORT=3000 node .output/server/index.mjs` with the same server-only
relay configuration. The map archive route resolves its file from that working
directory. Starting from the repository root falls back to static delivery and
does not satisfy the partial-download acceptance check.

The scripted replay routes are a developer surface enabled only with
`AGENTEATS_ENABLE_REPLAY=1` on the backend; they are not a participant proof
surface. The canonical `/` and `/lab` routes show live data, an empty state,
`Not run`, or `Unavailable`; they do not substitute replay values.

This keyless development path is accepted only through the supported local
launchers, which explicitly declare local mode and bind to loopback. Do not
persist `WORKSHOP_LOCAL_AUTH_BYPASS` in an environment file. The AgentEats app
server uses the server-only `WORKSHOP_BACKEND_URL` and `WORKSHOP_API_KEY`;
neither may use a `VITE_` prefix. For local checks that require multiple browser
identities, configure the same nonempty `WORKSHOP_API_KEY` on backend and relay.
Keyless loopback development scopes requests to the network peer and cannot prove
separate browser ownership. Hosted relay requests require a verified
same-origin application session. A deployment dedicated to exactly one
participant may explicitly set
`WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT=1`; shared or ambiguous hosted
deployments fail closed instead of minting an anonymous participant.

The hosted Workshop Studio deployment sets `WORKSHOP_AUTH_REQUIRED=1` together
with `COGNITO_ISSUER`, `COGNITO_CLIENT_ID`, `COGNITO_CLIENT_SECRET`,
`AGENTEATS_PUBLIC_URL`, and `AGENTEATS_AUTH_SECRET`. The app then sends every
unsigned-in browser to `/login`, which redirects to the Cognito hosted sign-in
page and returns through `/api/auth/callback/cognito` with a signed
twelve-hour session cookie. Relay calls without that session receive `401`.
Opening `/logout` clears that cookie and, when the user pool publishes an
`end_session_endpoint`, ends the Cognito hosted session as well; the app client
must therefore list `AGENTEATS_PUBLIC_URL` followed by `/` as an allowed
sign-out URL, alongside `/api/auth/callback/cognito` as the callback URL. The
callback verifies the ID token's signature against the pool's published keys
in addition to its issuer, audience, expiry, and nonce.
`AGENTEATS_PUBLIC_URL` is also the browser origin the relay trusts behind
CloudFront, where the server otherwise sees only the origin host. With none of
those variables set, sign-in stays disabled and the local launchers behave as
before.

The lab pages use the same-origin **Open Code Editor** link at `/code-editor`.
The server reads private `WORKSHOP_CODE_EDITOR_URL` at runtime and authenticates
the participant before redirecting to the provisioned editor. The target includes
a shell-session token, so it must never be compiled into public JavaScript, a
`VITE_` variable, or page data. When no editor is configured, the route reports
that the event's Code Editor is unavailable; use its Event output when supplied.

The two above-the-fold commitments on the workshop laptop viewport (the lab's
first step, **1 · Customer impact**, and the bag's Place order inside the
first 720 px at 1280 wide) are checked against a running app with:

```bash
(cd agenteats-app && node scripts/verify-lab-fold.mjs http://127.0.0.1:3000)
```

Run the participant practice runner end to end, exactly as the Workshop Studio
guides do, to verify the authored exercise runner:

```bash
.venv/bin/python scripts/workshop.py init midweek
.venv/bin/python scripts/workshop.py check midweek
```

The first check fails by design; see
[the participant exercises](workshop-exercises.md) for the full sequence. The
three acceptance suites under `agenteats/acceptance/` cover the retained
deterministic scenario tooling and run with the package tests; they are not
participant commands.

When an already-seeded workshop environment was created from an older source
revision, add new owned tables and indexes without truncating or reseeding:

```bash
set -a && source .env && set +a
.venv/bin/python -m aurora_pg_scenarios.agenteats upgrade-schema
./scripts/preflight.sh
```

`upgrade-schema` also gives every participant order that predates the
`storefront_order_status` table its five-stage timeline, timed from the order's
own `placed_at`, so old orders read as delivered rather than as placed forever.
Orders that already have a timeline are left alone. The backend's readiness
check reports the storefront schema as incomplete until this has run.

Use `provision --profile ...` for a new disposable cluster, not as an upgrade
path for participant state.

The backend intentionally exposes no legacy fixture-eval, generic scenario
injection, browser agent-chat, or PID-termination routes.

## Retained live mechanism calibration

Use only a disposable workshop account and private or API-mediated access.

The standalone template creates Aurora Serverless v2 with the RDS Data API:

```bash
# Read the caller identity first, then type the disposable workshop account id
# and intended stack name as explicit confirmations.
aws sts get-caller-identity
export EXPECTED_AWS_ACCOUNT_ID=123456789012
export EXPECTED_STACK_NAME=aurora-workshop
./scripts/deploy-aurora.sh
set -a && source .env && set +a
./scripts/preflight.sh
```

The template creates isolated subnets and a security group with no inbound
rule. Data API calls use IAM-authenticated HTTPS and do not require PostgreSQL
network ingress.

Inspect the operator CLI before running a scenario:

```bash
.venv/bin/python -m aurora_pg_scenarios --help
.venv/bin/python -m aurora_pg_scenarios profiles
```

Example live sequence:

```bash
.venv/bin/python -m aurora_pg_scenarios prepare \
  --event midweek --variant a --profile workshop
.venv/bin/python -m aurora_pg_scenarios inject \
  --event midweek --variant a
.venv/bin/python -m aurora_pg_scenarios reset
```

Scenario setup is an operator action and may mutate synthetic workshop state.
The agent remains read-only. The standalone MCP server's reversible mutation
tools are disabled unless `AURORA_MCP_ALLOW_MUTATIONS=1` is set before startup;
that process switch is not a human approval receipt.

Delete the standalone stack when the rehearsal is complete:

```bash
aws cloudformation delete-stack \
  --stack-name aurora-workshop \
  --region us-east-1
```

## Workshop Studio

The sibling
`build-eval-driven-skills-for-aurora-postgresql-operations` repository, which is private,
owns the hosted event infrastructure and content. Its nested stack provides:

- private VPC networking, Aurora PostgreSQL and the Midweek RDS Proxy;
- the AgentEats URL and Cognito credentials;
- Code Editor, which runs the participant CLI and the live runs;
- the AgentCore Runtime that hosts the agent, and the AgentCore Gateway and policy
  engine with the executor and diagnostics targets;
- the packaged source bundle used by the application host.

Outside an event, [run AgentEats in your own account](run-in-your-own-account.md) deploys the
same stack. Hosted events have run this platform since 29 September 2026; the
[build reference](build-reference.md#current-state-29-september-2026) records each event's
evidence, and [platform status](agent-platform-status.md) what each part has proven.

Participants use Event Outputs. They do not run `deploy-aurora.sh`, modify a
security group, or open PostgreSQL to their workstation.

The source bundle is a separate release gate. Rebuild and verify it from the
exact source commit intended for the event; a valid CloudFormation template
does not prove source parity.

## Runtime boundaries

- The participant comparison runs the AgentEats Agent on AgentCore Runtime against the
  participant's live incident. Its tools reach Aurora and its telemetry only through the
  AgentCore Gateway's read-only `AgentEatsDiagnostics` target, and AgentCore Policy forbids
  it every executor tool. It recommends; it executes nothing. See
  [the live comparison contract](live-agent-comparison.md).
- Authored Python checks test business recovery gates. A passing local report
  does not prove model behavior or independent live customer recovery.
- The `live <lab>` runs operate isolated, run-tagged traffic on the event's Aurora
  writer. Friday and Sunday controls that act on another owner's work are authorized by
  AgentCore Policy through the Gateway's `AgentEatsExecutor` target, which issues bound,
  single-use records and executes nothing; the owner acts on its own session. There is
  no local Cedar engine and no fallback. The development-account proof of that boundary is
  recorded in [platform status](agent-platform-status.md).
- Retained live investigation scripts load an externally supplied, pinned
  read-only agent. The general Strands service and Friday A2A specialist are
  distinct implementations, detailed in [the integration inventory](scenario-integration.md).
  The retained Friday typed contract, its SSM approval receipt and its
  `test-harness` approval belong to that retained tooling, not to the participants' live runs.

The retained scenario runner (`python -m aurora_pg_scenarios`) can inject the deterministic retained Midweek missing-index incident into a disposable cluster for calibration. It is maintainer tooling. The participant Incident Lab never injects an incident, and `check` never contacts Aurora; only the `live <lab>` lanes do.

## Validation

The gate list lives in one place: the **Validation** section of the repository
[`README.md`](../README.md), which names every gate `.github/workflows/ci.yml`
runs and the two jobs a clean checkout cannot reproduce. Run those.

Continue with [`workshop-exercises.md`](workshop-exercises.md) for the
participant flow and [`evaluation-methodology.md`](evaluation-methodology.md) for
evaluator authority.

### Opt-in live storefront check

Against an already authorized synthetic workshop environment, start the real
backend and the built app, then run:

```bash
cd agenteats-app
export AGENTEATS_UI_TEST_URL=http://127.0.0.1:3000
export AGENTEATS_LIVE_UI_TESTS=1
npm run test:e2e:live
```

This creates one real synthetic purchase, drops the first response after commit,
retries the same bag after reload, checks the persisted tracker and rejects a
second participant. It retains a receipt and screenshots in the configured capture
directory. It requires an isolated participant deployment; hosted Cognito needs a
separate authenticated session check. It neither resets the database nor establishes
a fresh Workshop Studio rehearsal.
