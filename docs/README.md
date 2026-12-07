# Documentation

The participant path is one guided week: Midweek Munch,
Friday Frenzy, and Super Bowl Sunday. The application, source commands, and
companion Workshop Studio guides use this same scenario set.

Commit IDs and tag names in dated records and evidence (for example in `workshop.md` and
`evidence/`) name revisions of the private development history, which is not published.

| Purpose | Document |
|---|---|
| Canonical customer story, service map and incident contracts | [Workshop scenarios](scenarios.md) |
| Follow the participant exercises | [Participant exercises](workshop-exercises.md) |
| Compare actual model recommendations in every lab | [Skill comparisons](skill-comparison.md) and the [live comparison contract](live-agent-comparison.md) |
| What each criterion, grade, verdict and scorecard count means | [Evaluation metrics](evaluation-metrics.md) |
| What each Incident Lab button runs, the line to expect, why it matters and its sources | [Behind every button](behind-every-button.md) |
| Every psql shortcut in the three labs, what it shows and the SQL it runs | [psql toolkit](psql-toolkit.md) |
| Operate each lab's live incident and prove the repair | [Midweek](../labs/01-midweek-munch/live-operations.md), [Friday](../labs/02-friday-frenzy/live-operations.md) and [Sunday](../labs/03-super-bowl-sunday/live-operations.md) live operations |
| Retained comparison results and qualification limits | [Comparison validation](skill-comparison-validation.md) |
| Recorded live recovery and immutable run identities | [Scenario verification](scenario-verification.md) |
| Detailed repository behavior, architecture and maintenance | [Maintainer reference](repository-guide.md) |
| How the build behaves today: live-run rules, the participant journey, scenario internals, platform, Studio stacks, current evidence and open items | [Build reference](build-reference.md) |
| Run the application | [Setup](workshop-setup.md) |
| Specialist image repairs and remaining vendor advisories | [Container security review](container-security-2026-09-20.md) |
| Facilitation and co-presenter narrative | [Co-presenter brief](../workshop.md) |
| Current implementation and remaining milestones | [Roadmap](roadmap.md) |
| The week's story arc, scenarios and platform (the current definition) | [Definition](superpowers/specs/2026-09-26-dat432-story-arc-and-platform-design.md) and [as-built lane interfaces](design/friday-sunday-mechanics-map.md) |
| Planned click-through labs: every action a button with its reason and depth, the request waterfall, the guaranteed testing kit (built) | [Design](superpowers/specs/2026-10-06-click-through-labs-design.md) |
| Earlier authoring redesign, partly retired | [Authoring loop design](design/dat432-participant-authoring.md), [plan](design/dat432-midweek-slice-plan.md) and [live validation](evidence/midweek-authoring-slice-2026-09.json) |
| Scenario integration, agent roles and table inventory | [Scenario integration](scenario-integration.md) |
| The AgentCore platform as built, its development-account proofs and what is not proven | [Agent platform status](agent-platform-status.md) |
| Historical upstream-agent experiment record | [Baseline validation](agent-baseline-validation.md) |
| Evidence standard for evaluation and release | [Evaluation methodology](evaluation-methodology.md) |
| Abstract audit corrections, reviewer calibration and isolation evidence | [7 November correction record](evidence/audit-corrections-2026-11-07.md) |
| Authorization, receipts and runtime truth | [Runtime truth contract](runtime-truth-contract.md) |
| Aurora configuration and historical calibration | [Aurora runtime contract](agenteats-runtime-contract.md) |
| Incident Lab routes and evidence boundaries | [Incident Lab contract](incident-lab.md) |
| Participant navigation and verification commands | [UI contract](participant-ui-contract.md) |
| Current storefront, incident and fictional customer screenshots | [Application visual guide](media/README.md) |
| Shipped map assets and license attribution | [Map assets](map-assets.md) |

The storefront's healthy opening order and tracker are separate from the incident
harness. Incident scenes are illustrative; retained receipts identify the live run
whose results they summarize. Participant recovery-gate checks are authored local
practice. The live comparison runs the agent against the participant's own incident, which
the participant starts with `live <lab> start` and `inject`; the agent recommends and
executes nothing. None of these surfaces silently injects a fault or applies a participant
skill to a live executor.

The [retained mechanism maintenance reference](storefront-mechanisms.md) covers
compatibility code, acceptance checks, checkpoint recovery and historical timing.
Removed replay guides are not kept in participant navigation.
Raw calibration and evaluation records remain in `evidence/`; historical identities
and adverse results retain their original meaning. Personal correspondence,
credentials, and personal filesystem paths do not belong in shared docs.
