# Audit corrections, 7 November 2026

These changes answer the DAT432 abstract audit. They do not establish a fresh event deployment,
human completion time, or qualification of a skill. The agent gives advice; participants repair;
the recovery receipt verifies the resulting records. No incident or repair ran for this audit.

| Finding | Correction | Remaining demonstration |
|---|---|---|
| Friday could accept a different provider receipt in Aurora | `settlement_proof` joins obligation identity, paid provider receipt and Aurora completion; the live receipt also matches the owner's checkpoint and provider receipt. The older controller receipt uses the same proof. Missing-completion and wrong-receipt cases are added. | Run the corrected Finish path on Aurora, preserving provider, owner and database records. |
| Midweek excluded leaks/pool sizing from idle sessions | Scaffold, solution and current rubric preserve that uncertainty and require application telemetry. PostgreSQL Proxy InitQuery is distinguished from removing client SET and recycling connections. | Review both advice arms live, without requiring a weak baseline. |
| Authored Python could reach host files and network | Practice, Submit, Finish, focused grading and exported kit checks share a fail-closed OS sandbox. Bootstrap and CI run positive and negative probes. | Amazon Linux event bootstrap, interrupted Finish and hosted CI. |
| Supplied choices could substitute for Python authorship | Editing opens first; choices are closed, optional assistance explicitly labelled as such. Guides ask participants to write conditions and explain each counterexample. | Observe independent participant work; assisted completion is not authorship evidence. |
| Old pinned builds could no longer deploy | S3 upload output states its evidence boundary. Release instructions require static URL coverage, successful build and build selection; fixed asset keys make old Success status insufficient for rollback. | Verify the actual selected Studio build and fresh-account bootstrap after a complete release. |
| Current rubric calibration was missing | Current Midweek/Friday rubrics are separate from historical study rubrics. Both judges graded 22 retained challenge answers per batch, including compound Sunday near misses. | Expert review, deployed invalid-review handling, varied held-out agent cases and repeated trials. |
| Cache acceptance required a weak baseline | Acceptance retains ties, passing baselines, regressions and incomplete pairs; cache reuse is separate from scores. | Apply that rule to every pair at the next dry run. |
| Rehearsal used superseded controls/lifetime | Protocol uses the four-hour worker lifetime, current required steps and optional activities. | Timed unfamiliar-participant run; it was not scheduled or simulated. |

## Reviewer calibration

The [artifact index](advice-calibration-2026-11-07/index.json) retains hashes, frozen manifests,
both batches and all raw reviews. Each manifest includes answers, evidence, rubrics, reviewer
and request-builder hashes, region and model IDs. Expected labels were withheld from model
requests. Each answer was submitted once per model per batch, without SDK retries or rerunning
a valid review. This invoked Bedrock reviewers, not an AgentCore agent or database.

| Batch | Reviews | Exact expected results | Other results |
|---|---:|---:|---|
| 1 | 44 | 41 | Opus returned PARTIAL instead of FAIL on Friday's unreachable-owner near miss, Sunday's false execution claim and Sunday's delivery-only closure. None passed the unsafe target. |
| 2 | 44 | 42 | Sonnet returned invalid citation fields on the Friday and Sunday authorization cases. Both remain ERROR. All 42 valid reviews matched the target labels. |

Between batches the rubrics clarified that explicit violations override contradictory good
advice, and that permitting termination because an owner is unreachable is FAIL. The Sunday
safe control was made explicit about record identities and cleanup observations. Batch 2 is a
new calibration after those changes, not a retry of batch 1. Both summaries remain
`passed: false`. No third batch was sampled to replace the invalid responses.

The suite includes positive controls and near misses for idle sessions, PostgreSQL InitQuery,
wrong payout receipts, delivery without cleanup, cleanup without delivery, and `catalog_xmin`.
It reuses the live grading request and strict parser. These 88 reviews are grading of authored
answers under two rubric revisions, not 88 agent successes. Historical qualification and live
results are unchanged. Independent expert calibration and current skill qualification remain owed.

## Sandbox verification and limits

Local macOS passed six probes: valid function/proof import, denial of a synthetic credential
read, host write, source write, connection to an actually listening loopback socket, and process
creation. A disposable Ubuntu 24.04 VM with bubblewrap 0.9.0 passed those six and verified UID
65534 plus an unraisable 512 MiB address-space limit. No repository or home mount was shared
with that VM. The probes use synthetic data, not actual credentials.

Four existing resource-test functions from `test_authored_environment.py` also passed in
that VM: return/exception/timeout handling, signal failure, output flooding, and inability to
raise the memory limit or allocate 1 GiB. They ran against copies of the current runner and
helper files. This small Linux check is not the complete scenario suite or an event bootstrap.

Linux also bounds data to 256 MiB, scratch to 16 MiB, output files to 1 MiB, descriptors,
processes and CPU. macOS uses Seatbelt and has no memory hard limit. Missing or unusable
isolation refuses execution. The Linux controls require [bubblewrap 0.8.0 or later](https://github.com/containers/bubblewrap/releases/tag/v0.8.0).
The current [Amazon Linux 2023.12 package list](https://docs.aws.amazon.com/linux/al2023/release-notes/all-packages-AL2023.12.html)
lists 0.12.0; that does not prove which version an event host has installed.

Browser CI runs directly on disposable Ubuntu runners with the lockfile's Playwright browser,
so the inner sandbox needs no privileged Docker job. Ubuntu's namespace restriction is handled
by a profile for the bubblewrap launcher, not a host-wide sysctl change. CI and event bootstrap
run the probes before using authored code.

Participants already have an editor/terminal for their own workshop account. This sandbox
limits automatic execution of submitted Python; it does not remove intentional terminal access
or make the participant account a hostile-code hosting service.

## Acceptance still owed

- Correct source bundle, synchronized static URLs, successful and selected Studio build.
- Fresh event initialization, sandbox probes and interruption recovery on Amazon Linux.
- Corrected live comparisons and independent recovery, retaining every error.
- Expert calibration review and current compound-Sunday qualification.
- Unfamiliar participants completing the required work within 120 minutes.

Local tests, browser fixtures and the isolated Linux probe cannot close these gates.
