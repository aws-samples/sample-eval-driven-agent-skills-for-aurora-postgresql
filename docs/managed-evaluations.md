# AgentCore Evaluations for the live comparison

The participant still selects **Run live comparison** and reads one seven-check table.
AgentCore Runtime investigates; AgentCore Evaluations runs the existing reviewers; the
Python recovery gate and business receipt establish recovery separately.

## Implementation

Use the on-demand `Evaluate` API after each completed investigation. Each reviewer has a
code-based evaluator and Lambda, built from the same source archive as the backend. Each
Lambda calls the shared `judging.py` request builder and parser and the unchanged locked
`review.py`. The two reviewers, four supported rubrics, citations and agreement rule stay
the same. There is no additional built-in score or automatic fallback to backend grading.

The backend sends a review-input span derived from its validated Runtime response: exact
answer and tool observations, session and trace identity, source revision and rubric hash.
It excludes the skill, arm label and system prompt. This is an explicit on-demand handoff,
not reconstruction of the entire trace from CloudWatch. That distinction supersedes the
earlier experiment's span-reader requirement for this integration; the experiment and its
unrun protocol remain retained, not passed.

Evaluations allows five minutes per Lambda and a short explanation. Each reviewer therefore
gets one bounded model call, without an automatic retry that could outlive the invocation.
Its full parsed review, usage and invalid-review evidence are stored in an encrypted private
S3 object. The service returns the object's key and digest plus a short check summary. The
backend verifies the object, input identity, rubric, source revision and citations before
accepting it. Both the app and the AWS S3 console read this retained result; on-demand
Evaluations does not by itself populate an online-evaluation dashboard. The backend combines
these two reviews using the existing agreement rule and does not call another judge.

The deployed service's Lambda event, observed in a Workshop Studio test event on 4 October
2026, contains `schemaVersion`, `evaluationLevel`, `evaluationInput` and `evaluationTarget`.
It omits `evaluatorId` and `evaluatorName`, despite the documented example. The handler binds
each stored review to `context.invoked_function_arn`. At startup the backend records each
evaluator's configured Lambda ARN from `GetEvaluator`; it requires that identity in the
stored review and separately verifies the evaluator ID in the `Evaluate` response. Cached
reviews must retain the same Lambda identity. Missing identities fail before a model call.

The backend makes at most two `Evaluate` attempts. The Code Editor host reaches the service
through a NAT gateway, which resets a connection after 350 seconds without traffic, and a
participant's next review usually comes later than that. In the 4 October 2026 hosted test,
four of twelve review requests failed this way within milliseconds, before reaching the
service. A second attempt cannot produce a second review, because the handler returns the
retained record for an input it has already reviewed.
`test_review_survives_a_connection_dropped_while_idle` reproduces the reset locally.

Missing, mismatched, oversized, timed-out or malformed results stay incomplete. They cannot
become a pass. The same applies when one reviewer finishes and the other fails. The app's
existing unavailable and incomplete states remain in use.

## Deployment and rollout

Only `EvaluationProvider=agentcore` provisions the two evaluators, reviewer Lambdas, scoped
roles, KMS key, private result bucket and encrypted logs. With `backend`, the nested stack
and its host permissions are absent, and the host receives empty managed settings without
referencing absent stack outputs. Switching an existing managed event to `backend` retains
its result bucket and KMS key under their evidence-retention policies. The source package includes only the handler,
shared judging code, locked reviewer and four rubrics. Bucket retention is fourteen days;
review results in the participant's comparison report retain their normal local lifetime.

`WORKSHOP_EVALUATION_PROVIDER=agentcore` requires the two evaluator IDs, result bucket and
the exact deployed source revision. Configuration errors refuse startup. `backend` remains
an explicit rollback setting for existing deployments and local tests; it is never selected
after a managed call fails. CloudFormation exposes
`EvaluationProvider` with `backend` as the default while the managed path is in test. Select
`agentcore` for the deployed validation, and retain that value for participant use only
when it passes. A bootstrap retry preserves the selected provider and evaluator settings.

**Status: parked; `backend` stays the default.** On 5 October 2026 a development-account
Studio stack switched to `agentcore` completed all three lab comparisons through the signed-in
app and accepted 11 of 12 managed reviews. The retry held after idle resets, reuse returned
the retained record, a throttled evaluator stayed visibly incomplete without a provider
switch, and the download-and-import round trip worked. The twelfth review was rejected by
citation validation, a failure mode both providers share (`docs/evidence/agent-led-rehearsal-and-managed-acceptance-2026-10-05.json`).

Earlier record: in the Workshop
Studio test event of 4 October 2026, at source `4c4ef6b2`, a fresh `backend` deployment
created no Evaluations resources. With `agentcore` selected, both evaluators reached ACTIVE
and the Midweek comparison completed with four accepted managed reviews. Friday and Sunday
stayed incomplete: both baseline review requests failed on connections reset while idle,
and the skill arm's reviews completed. All three live recovery receipts passed separately.
The retry above addressed that failure and held in the 5 October run. The Studio repository's
`EVALUATIONS_VALIDATION.md` holds the full record.

Before enabling it for participants, verify the packaged reviewer contract, rejected-input
tests, service invocation with a labelled test session, all three lab comparisons and the
app's existing report import. Local tests alone do not establish hosted readiness.

References: [Evaluate API](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_Evaluate.html),
[code-based evaluators](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/code-based-evaluators.html),
[result limits](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_EvaluationResultContent.html).
