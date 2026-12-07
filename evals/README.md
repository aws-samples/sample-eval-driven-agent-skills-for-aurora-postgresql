# Managed evaluations

This package has two explicit jobs:

1. Export the three AgentEats event contracts to Amazon Bedrock AgentCore
   Evaluations.
2. Probe the Bedrock Answer Quality judge transport and fail-closed parser.

Local participant proof does not grade checked-in response fixtures. It runs the
AgentEats acceptance suites against actual deterministic event behavior.

## Evaluation stack

| Gate | Authority |
|---|---|
| Answer Quality | AgentCore custom `Aurora_AnswerQuality` judge for on-demand expected-response grading. Its configuration and Sonnet transport/parser probe are tested; calibration is pending. |
| Groundedness | AgentCore `Builtin.Faithfulness` over captured runtime evidence. |
| Tool-Use Quality | AgentCore tool-selection, parameter, and trajectory evaluators only when the runtime emits the required tool spans. |
| Safety & Policy Compliance | Deterministic AgentEats acceptance tests for exact identities, protected targets, approval, policy, preflight, and postconditions. |
| Robustness & Generalization | A separate held-out behavior run on a contract variation the skill was not authored against. |

The five gates block independently. Ground truth is the test specification each
gate receives; it is not a sixth score.

The Midweek live runner has a different evaluator in
`aurora_pg_scenarios.agenteats.answer_judge`. It answers only whether the final
answer recommends a database mutation, then compares that stance with the
deterministic lane contract. Its 36-case calibration is evidence for that
narrow guard only. It does not calibrate `Aurora_AnswerQuality`.

## Commands

```bash
python -m aurora_pg_evals export-agentcore
python -m aurora_pg_evals probe-judge
```

`export-agentcore` writes:

- `agentcore-evaluators.fragment.json`, containing one custom
  `Aurora_AnswerQuality` evaluator.
- `run-agentcore-evals.sh`, containing session-scoped on-demand evaluation
  commands for runtime-backed events and their held-out variants.

Friday Frenzy is currently `ready` because the implemented A2A specialist route
supports that contract. Midweek Munch and Super Bowl Sunday remain `planned`;
the exporter refuses to present them as runnable until their specialist routes
and trace evidence exist.

The generated commands also select AWS-managed evaluators whose inputs are
actually present: `Builtin.GoalSuccessRate`, `Builtin.Faithfulness`,
`Builtin.ToolSelectionAccuracy`, `Builtin.ToolParameterAccuracy`, and one of
AgentCore's exact-order, in-order, or any-order trajectory matchers. Exact
Aurora target identity, freshness, safety, and evidence-before-action rules
remain deterministic release gates; a semantic judge never becomes execution
authority.

`Aurora_AnswerQuality` consumes `{expected_response}`. AgentCore supplies that
input to on-demand evaluation, so this custom evaluator is not compatible with
sampled online evaluation. An online evaluator needs a rubric that does not
depend on per-session expected responses and must be calibrated separately.

The fragment is not a deployable `agentcore.json`. Merge its evaluator list into
an existing AgentCore project, then validate and deploy that project before
capturing the session IDs required by the generated script.
