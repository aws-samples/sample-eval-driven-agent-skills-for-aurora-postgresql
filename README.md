<div align="center">

# Build eval-driven skills for Aurora PostgreSQL operations (DAT432)

**Turn database runbooks into agent skills you can measure, then prove the customer recovered.**

[![re:Invent 2026](https://img.shields.io/badge/re%3AInvent%202026-DAT432-FF9900?style=for-the-badge&labelColor=232F3E)](START_HERE.md)
[![Level 400](https://img.shields.io/badge/Level-400%20Expert-FF9900?style=for-the-badge&labelColor=232F3E)](#at-a-glance)
[![License: MIT-0](https://img.shields.io/badge/License-MIT--0-0972D3?style=for-the-badge&labelColor=232F3E)](LICENSE)
[![CI](https://img.shields.io/github/actions/workflow/status/aws-samples/sample-eval-driven-agent-skills-for-aurora-postgresql/ci.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=CI&labelColor=232F3E)](https://github.com/aws-samples/sample-eval-driven-agent-skills-for-aurora-postgresql/actions/workflows/ci.yml)

[![Amazon Aurora PostgreSQL 18.6](https://img.shields.io/badge/Amazon%20Aurora-PostgreSQL%2018.6-527FFF?style=for-the-badge&logo=postgresql&logoColor=white&labelColor=232F3E)](https://aws.amazon.com/rds/aurora/)
[![Amazon Bedrock AgentCore](https://img.shields.io/badge/Amazon%20Bedrock-AgentCore-01A88D?style=for-the-badge&labelColor=232F3E)](https://aws.amazon.com/bedrock/agentcore/)
[![Strands Agents](https://img.shields.io/badge/Agent-Strands%20Agents-01A88D?style=for-the-badge&labelColor=232F3E)](https://strandsagents.com/)
[![Claude](https://img.shields.io/badge/Claude-Opus%205%20%2B%20Sonnet%205-D97757?style=for-the-badge&labelColor=232F3E)](https://aws.amazon.com/bedrock/anthropic/)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?style=for-the-badge&logo=python&logoColor=white&labelColor=232F3E)](https://www.python.org/)
[![React 19](https://img.shields.io/badge/React-19-087EA4?style=for-the-badge&logo=react&logoColor=white&labelColor=232F3E)](https://react.dev/)

[The labs](#the-three-labs) | [How a lab works](#how-a-lab-works) | [Architecture](#architecture) | [Results](#results) | [Run it yourself](#run-it-yourself)

<img src="docs/media/incident-lab-evaluate.jpg" alt="The AgentEats Incident Lab on Midweek Munch's Evaluate task: with the participant's skill the agent passed 7 of 7 checks; without it, 3 of 7. Four checks flipped to Pass." width="100%">

<sub>Midweek Munch's Evaluate task on a Workshop Studio test event, 25 October 2026.</sub>

</div>

> [!TIP]
> **Attending DAT432 at re:Invent?** Open [START_HERE.md](START_HERE.md). Keep the Studio guide and AgentEats
> in separate full-width windows. Your event provides the lab environment, so you can skip the setup below.

## Why this workshop

An AI agent handed a database incident reaches for the obvious fix: grow the pool, terminate the
blocker, drop the replication slot. In these labs each of those is wrong, and each looks
reasonable from the metrics. You write an operational skill from your team's runbook, measure
on a live Amazon Aurora PostgreSQL incident whether it changes the agent's advice, and keep that
measurement apart from the proof that the customer recovered.

## At a glance

| **Session** | DAT432, a 2-hour, level 400 hands-on workshop at AWS re:Invent 2026 |
|:---|:---|
| **You build** | Three agent skills (`SKILL.md`), a calibrated Python grader per lab and a recovery check that rejects incomplete fixes |
| **You take home** | A portable testing kit per lab: skill, rubric, cases, evidence and a harness that runs with `python3 harness.py check` and no AWS access |
| **You need** | A laptop and a browser. Workshop Studio provisions Aurora, the agent and your Code Editor host |

## The three labs

AgentEats is a fictional food-delivery app. One week brings three incidents, each with a
customer who cannot get dinner and a fix that looks right but is not.

<p align="center"><img src="docs/media/customers.png" alt="The three fictional AgentEats customers: Maya R, Lower East Side, Wednesday lunch, Lab 1 Midweek Munch; Omar F, Bed-Stuy, Friday night, Lab 2 Friday Frenzy; Alex K, Chelsea, Sunday halftime, Lab 3 Super Bowl Sunday." width="760"></p>

| Lab | What the customer sees | The tempting wrong fix | What recovery must prove |
|---|---|---|---|
| [**1. Midweek Munch**](labs/01-midweek-munch/README.md) | Maya cannot check out: a release's session `SET` pins Amazon RDS Proxy connections and starves the checkout service. | Grow the pools or restart the services. | Both services run the saved fix, it survives a restart, and every accepted order commits exactly once. |
| [**2. Friday Frenzy**](labs/02-friday-frenzy/README.md) | Omar's checkout times out behind a settlement job holding the restaurant's row lock. | Terminate the blocker, which can pay the merchant twice. | The owner checkpoints, checkout resumes, and each obligation is paid exactly once. |
| [**3. Super Bowl Sunday**](labs/03-super-bowl-sunday/README.md) | Alex paid, but the kitchen has no ticket; an idle export also pins the vacuum horizon. | Drop the slot, or vacuum harder while the holder is present. | The preserved CDC slot delivers every ticket once, and VACUUM reclaims at least half the dead tuples after the owner releases the horizon. |

## How a lab works

```mermaid
flowchart LR
    A["1 Customer impact"]:::customer --> B["2 Write skill"]:::skill --> C["3 Evaluate"]:::skill
    C --> D["4 Prove recovery"]:::check --> E["5 Operate"]:::operate
    E --> F["6 Return to customer"]:::customer
    classDef customer fill:#232F3E,stroke:#FF9900,stroke-width:2px,color:#FFFFFF
    classDef skill fill:#067D68,stroke:#01A88D,stroke-width:2px,color:#FFFFFF
    classDef check fill:#7B3FE4,stroke:#A782F0,stroke-width:2px,color:#FFFFFF
    classDef operate fill:#FF9900,stroke:#C76E00,stroke-width:2px,color:#232F3E
```

1. **Customer impact.** Start traffic and the incident on Aurora, and watch the customer's
   checkout fail.
2. **Write skill.** Turn the runbook into `SKILL.md` from a worked example, then write one rubric
   line and freeze it before any agent answers.
3. **Evaluate.** The agent investigates your live incident twice, without and with your skill.
   Two AI reviewers grade both answers on seven checks, and only a Pass both agree on counts.
   While it runs, calibrate a focused grader against four labelled repairs.
4. **Prove recovery.** Write a Python recovery check that rejects incomplete fixes, test it on
   practice cases, then submit it, which also runs the regression cases.
5. **Operate.** Run the repair yourself. **Finish and reconcile** checks the run against the
   database and writes a receipt.
6. **Return to customer.** Answer the customer from that receipt only, and export your testing
   kit.

Each step produces separate evidence, and none stands in for another:

| Evidence | What it judges | What it never proves |
|---|---|---|
| Live comparison | The agent's advice, without and with your skill | That the customer recovered |
| Recovery check | Whether recorded evidence shows a complete recovery | That a repair ran |
| Receipt | Whether the repair restored the customer outcome, using database and independent service records | That the skill caused it |

Every step runs from the Incident Lab's buttons. A button that runs a command runs the same
`scripts/workshop.py` command a terminal would, and the lab's run journal records it. After Midweek, Friday and Sunday offer **Fast track**: you watch one ungraded With skill
investigation using the supplied solution, the app runs the repair steps, and **Finish and
reconcile** writes the receipt. You skip the Without skill run and the two-reviewer comparison.

## Architecture

```mermaid
flowchart TB
    U(["Participant"]):::person --> CF["Amazon CloudFront<br/>AWS WAF, Amazon Cognito"]:::cdn
    CF -->|"private VPC origin"| H["Code Editor host<br/>AgentEats app, backend, workshop CLI"]:::host
    subgraph AC["Amazon Bedrock AgentCore"]
        RT["Runtime<br/>Strands agent, Claude on Amazon Bedrock"]:::agent
        GW{{"Gateway<br/>Policy, Cedar ENFORCE"}}:::agent
        RT -->|"read-only tools"| GW
    end
    H -->|"comparison"| RT
    H -->|"repair controls"| GW
    H -->|"reviewers"| J["Claude Opus 5 and Sonnet 5<br/>on Amazon Bedrock"]:::model
    GW --> DX["AWS Lambda: diagnostics<br/>read-only SQL, metrics, logs"]:::tool
    GW --> EX["AWS Lambda: executor<br/>single-use authorizations"]:::tool
    H --> DB[("Amazon Aurora PostgreSQL 18.6<br/>Amazon RDS Proxy")]:::db
    DX --> DB
    EX --> DB
    RT -.->|"traces"| OB["Amazon CloudWatch<br/>AgentCore Observability"]:::obs
    classDef person fill:#232F3E,stroke:#FF9900,stroke-width:2px,color:#FFFFFF
    classDef cdn fill:#7B3FE4,stroke:#A782F0,stroke-width:2px,color:#FFFFFF
    classDef host fill:#FF9900,stroke:#C76E00,stroke-width:2px,color:#232F3E
    classDef agent fill:#067D68,stroke:#01A88D,stroke-width:2px,color:#FFFFFF
    classDef tool fill:#6FD3BF,stroke:#067D68,stroke-width:2px,color:#232F3E
    classDef model fill:#B5523A,stroke:#D97757,stroke-width:2px,color:#FFFFFF
    classDef db fill:#2E5BDB,stroke:#527FFF,stroke-width:2px,color:#FFFFFF
    classDef obs fill:#C8106A,stroke:#E7157B,stroke-width:2px,color:#FFFFFF
    style AC fill:#01A88D1A,stroke:#01A88D,stroke-width:2px,stroke-dasharray:6 4,color:#01A88D
```

**Safety by design.** The agent recommends; the participant operates.

- The agent's tools, and every repair that asks another owner's process to act, go through
  AgentCore Gateway. AgentCore Policy decides each call in `ENFORCE` mode, and a Cedar `forbid`
  keeps the agent off every repair tool.
- The agent's SQL is checked on its parsed PostgreSQL tree: read-only statements and allowlisted
  functions only. It signs in with its own read-only login, never the master user, which reads
  statistics views but not application tables. Those views do show other sessions' SQL text.
- Such a repair needs a 30-second, single-use authorization bound to its owner. A denied,
  expired, replayed or unverifiable authorization changes nothing.
- Aurora is never publicly accessible.

[Agent platform status](docs/agent-platform-status.md) describes every boundary in full.

## Results

Indicative results from three end-to-end runs of each lab on Aurora: the
[6 October development acceptance](docs/evidence/shared-eval-aurora-2026-10-06.json) and the test
events walked on 15 and 16 November ([workshop.md](workshop.md)). Each ran one comparison pair,
then the repair. Your counts will differ, because agent answers vary from run to run.

| Lab | Checks passed without the skill | With the skill | Receipt checks passed |
|---|:---:|:---:|:---:|
| Midweek Munch | usually 2 to 4 of 7 | **7 of 7** in each run | 15 of 15 |
| Friday Frenzy | about 2 of 7 | **7 of 7** in each run | 14 of 14 |
| Super Bowl Sunday | usually 1 to 3 of 7 | **7 of 7** in each run | 20 of 20 |

> [!NOTE]
> One pair per lab is not a measured skill effect: agent answers vary from run to run, and a
> passing Without skill run is a valid result. The skill release decision stays `NOT_QUALIFIED` until
> expert calibration, private varied agent cases and repeated runs. Human completion time has not
> been measured. The [evaluation methodology](docs/evaluation-methodology.md) and
> [evaluation metrics](docs/evaluation-metrics.md) define every count.

## Run it yourself

Run AgentEats in your own account: [docs/run-in-your-own-account.md](docs/run-in-your-own-account.md) has the steps, the measured build time and the teardown.
The stack runs in `us-east-1` (or `us-west-2` without AWS WAF) and bills by the hour from deploy
until teardown: two Aurora `db.r8g.large` instances, RDS Proxy, a NAT gateway and the Code
Editor host run the whole time. At us-east-1 list prices on 6 November 2026 that is about $0.86 an
hour, plus model calls: one comparison per lab measured $7.11 and $8.55 on two test events;
[what one run costs](docs/run-in-your-own-account.md#what-one-run-costs) has every measurement,
what to budget, the levers and the Aurora storage choice. When you finish, tear the stack down.
Use the Region where you deployed. This example uses `us-east-1`; if you deployed in `us-west-2`,
use `us-west-2`: `.venv/bin/python deploy/own-account/deploy.py teardown --region us-east-1 --delete-bucket`

To work on the code you also need Python 3.13, Node 22 and JDK 21, and a provisioned
environment: the stack above, or a Workshop Studio event, writes the `.env` these scripts read;
the [setup guide](docs/workshop-setup.md) covers configuration. Install once, then run the two
services in separate terminals:

```bash
./scripts/install.sh
./scripts/run-backend.sh
./scripts/run-agenteats.sh
```

Open `http://127.0.0.1:3000/` for the storefront or `http://127.0.0.1:3000/lab` for the Incident
Lab; older `/agenteats`, `/ops` and `/incident-lab` links redirect to these. For an existing
seeded cluster, load its configuration before applying schema additions:

```bash
set -a && source .env && set +a
.venv/bin/python -m aurora_pg_scenarios.agenteats upgrade-schema
./scripts/preflight.sh
```

The participant CLI is `.venv/bin/python scripts/workshop.py <command> <lab>`, where `<lab>` is
`midweek`, `friday` or `sunday`. The [command reference](docs/workshop-exercises.md#command-reference)
lists every command. Use a disposable environment, keep credentials and customer data out of
Git, and never make Aurora publicly accessible.

## Repository layout

| Location | Purpose |
|---|---|
| [`labs/`](labs/) | Each lab's runbook, starter skill, starter recovery check and live-operations guide |
| [`agenteats-app/`](agenteats-app/), [`backend/`](backend/) | The storefront and Incident Lab (TanStack Start, React) and the FastAPI service |
| [`agents/`](agents/), [`skills/`](skills/) | The agent, its Runtime adapter, the Gateway tools and the operational skills |
| [`workshop/`](workshop/), [`scripts/`](scripts/) | Live runs, the recovery check engine, the participant CLI and maintainer tools |
| [`agenteats/`](agenteats/), [`scenarios/`](scenarios/), [`mcp-server/`](mcp-server/), [`evals/`](evals/) | The event model, scenario tooling, guarded SQL tools and evaluation utilities |
| [`docs/`](docs/), [`tests_live/`](tests_live/) | Architecture, evidence records and integration tests |
| [`experiments/`](experiments/), [`research/`](research/) | Live controllers, upstream studies and retained research |
| [`templates/`](templates/), [`static/`](static/), [`deploy/`](deploy/), [`checkpoints/`](checkpoints/) | Infrastructure, the workshop stack's templates and own-account deploy script, policy, packaging and recovery references |

The companion `build-eval-driven-skills-for-aurora-postgresql-operations` repository holds the
Workshop Studio guides and event infrastructure.

## Validation

Run `.venv/bin/python scripts/check-python-sandbox.py` first: Linux needs bubblewrap and user namespaces; macOS uses Seatbelt without a memory hard limit.

[CI](.github/workflows/ci.yml) is the authoritative gate list: its browser-suite matrix, ARM64
containers and PostgreSQL 18 integration, including `tests_live/test_pg18_psycopg.py`. Install with
CI's constraints ([CONTRIBUTING.md](CONTRIBUTING.md#local-development-setup)), put the virtualenv
on `PATH` ([prerequisites](docs/repository-guide.md#validation)), then run the local checks:

<details>
<summary>Local checks</summary>

```bash
.venv/bin/python -m pip check
.venv/bin/python -m compileall -q agenteats backend evals mcp-server scenarios
.venv/bin/python scripts/check-java-workloads.py
.venv/bin/python -m pytest -q experiments/scenarios/tests
for package in mcp-server scenarios evals agenteats backend; do
  (cd "$package" && ../.venv/bin/python -m pytest -q)
done
pre-commit run --all-files
(cd agenteats-app && npm run typecheck && npm run lint && npm test && npm run test:platform)
node --test scripts/workshop-release-contract.test.mjs
bash agenteats-app/scripts/preflight-env-contract.test.sh
# CI checks both the default artifact and the hosted Node server artifact.
(cd agenteats-app && npm run audit:prod && npm run build)
(cd agenteats-app && export NITRO_PRESET=node-server && npm run build)
cfn-lint templates/*.yaml
python3 scripts/check-iam-policy.py
```

</details>

## Learn more

- [Skill-evaluation playbook](docs/skill-evaluation-playbook.md), the loop every lab follows, and
  the [testing kit playbook](docs/testing-kit-playbook.md) you take home.
- [Scenario contracts](docs/scenarios.md), [live comparison](docs/live-agent-comparison.md) and
  [behind every button](docs/behind-every-button.md), what each Incident Lab card runs and why.
- [Documentation index](docs/README.md), [maintenance guide](docs/repository-guide.md),
  [facilitator brief](workshop.md) and [contributor instructions](AGENTS.md).

## Security and license

To report a security issue, follow [CONTRIBUTING.md](CONTRIBUTING.md#security-issue-notifications),
not a public issue. This project is licensed under the [MIT-0 License](LICENSE); bundled
third-party material keeps its own terms ([notices](THIRD-PARTY-LICENSES.md)).
