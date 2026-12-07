# Scenario verification record: 17 September 2026

These are bounded development-account rehearsals using published source, actual Aurora and
RDS Proxy traffic, checksum-pinned upstream agent, and independent business
receipts. They are not a guarantee against every failure, a participant-scale
rehearsal, or evidence that a skill improves model quality.

This is a dated record of the controller-host path, which the participant lanes have since
replaced. Those runs used an EC2 controller, a local Cedar engine and a delivery-only Sunday
incident; none used AgentCore Gateway. The participant lanes' own evidence is newer: the
[policy-boundary proof](evidence/policy-boundary-20260927T093848Z.json), two
[Sunday runs](evidence/superbowl-aurora-2026-09-27.json) at `5e892ed` and one
[Friday run](evidence/friday-aurora-2026-09-27.json) on Aurora through the Gateway, and one
[agent comparison pair](evidence/agent-gateway-2026-09-27.json) through it, all from 27
September 2026 and listed in [platform status](agent-platform-status.md). The records
below keep their original meaning.

| Scenario | Retained result | Business and recovery proof |
| --- | --- | --- |
| Midweek Munch | PASS | 35,874 accepted requests exactly matched committed Aurora order IDs. A recovery window produced 5,705 successful checkouts with no errors. The persisted correction survived a process restart and a fresh checkout committed exactly once. Four started processes completed their drains. |
| Friday Frenzy | PASS | 2,790 accepted requests exactly matched Aurora order IDs. One due obligation had exactly one independent test-provider payment. Fresh Cedar authorization preceded the protected owner's committed checkpoint. The recovery window added 1,497 successful checkouts without new errors. |
| Super Bowl Sunday | PASS | 490 accepted requests exactly matched 490 Aurora orders and 490 effective kitchen acknowledgements. A schema mismatch paused delivery while checkout stayed healthy. The agent-selected consumer resume closed the gap without dropping the required slot. Checkout had no errors, and both delivery processes drained. |

Friday's payment service is an independent test provider, with real durable
effects and deliberately no payout idempotency. These are not real financial
transfers. The local Cedar engine enforces the supplied policy; this is not a
managed AgentCore policy deployment.

## Immutable run identities

| Run | Published source | Independently verified evidence archive SHA256 |
| --- | --- | --- |
| `recovery-midweek-20260917T130046Z` | `95d408fa17a1abf639f1f1787de18770a9a040f5` | `b4c1c0746f38f52a16a2776c09fe64835e7c85f507990c2aac80751e0249df68` |
| `week-friday-20260917T133736Z` | `ba8296443653ce0d0774b09d770aeea8710f9cb7` | `2595a4df59e405c13b7f4c72c645f35593255eea2ce3a5071828c666e81622e3` |
| `week-superbowl-20260917T135441Z` | `ba541faab4b072e02012e1cbf678fa68e116f649` | `50b772ed6712bcca2a127a428550f4863f83614c049e67d7f09ddcfdafda8e95` |

All three passing runs completed cleanup, encrypted S3 archive readback, ownership
release and actual controller shutdown. The first Midweek refusal and first
Friday infrastructure failure remain retained, with their original source and
outcomes. Their corrected runs have new declared identities; no failed trial
was replaced or relabelled as successful.

The initial Midweek proposal cited tool names instead of exact observation
references and was refused before execution. The adapter now exposes exact
references without loosening authorization. The initial Friday baseline exposed
an incorrect Proxy certificate trust configuration and a release callback
shadowed by a path attribute. Both are fixed. Friday's original release was
completed with an independently audited release-only finalizer and no trial or
model replay. Invalid first week proposal attempts are now frozen before
validation; the passing Friday trace contained only one proposal attempt.

## Hosted UI proof

The private AWS Incident Lab presents the guided week and verified exported
receipts. An unmocked browser acceptance suite compares actual backend responses
and downloaded summaries against independently reconciled exports. It exercises
the full scenario navigation, notebook disclosures, copied skill paths, refresh,
desktop/mobile layouts, 320-pixel overflow and browser errors. The API returns
bounded summaries rather than raw order identities. Separate labelled fixtures
cover absent, refused, failed, unavailable and malformed evidence.

The final hosted run passed with all three actual receipts marked verified,
including desktop and mobile summary-download parity for every scenario. The
runtime revision's full CI passed,
including 289 experiment tests, package tests, Java compilation/draining,
PostgreSQL transport checks, infrastructure validation and the built UI suite.

This dated proof covers the facilitator-run notebook and receipt journey.
Customer-storefront ordering, participant launch/reset controls, and a hosted
Code Editor link were outside that deployed surface. Later application changes
require their own artifact-specific verification. Archived replay behavior remains
maintainer compatibility code. See [the UI evidence contract](incident-lab.md).

## Remaining qualification

Separate work remains for the held-out scenario matrix, sustained and room-scale
reliability, participant-written gates on Aurora, comparisons beyond one pair, storefront
integration, Workshop Studio publication and a fresh-account rehearsal. The protected
comparison batch's two failures remain in its evidence; these recovery runs do not resolve
the earlier mixed skill-quality results.

The required `orders_cdc` slot remains preserved after the completed run, with no
active consumer after its verified drain. The final observation retained 11,016
WAL bytes; that is a timestamped observation, not an ongoing size guarantee. An
idle retained slot requires a continuing consumer or separately authorized
decommission with a verified delivery/backfill contract. Another trial must not
silently drop or replace this owned stream.
