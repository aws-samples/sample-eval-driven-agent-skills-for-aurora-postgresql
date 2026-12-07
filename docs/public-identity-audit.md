# Public identity audit

The 1 October 2026 audit removes real contributor names from participant pages,
maintainer documentation, code comments, template descriptions and package
metadata. The Friday settlement study and investigation agent remain identified
by their role, source repository path and revision. The workshop's fictional
customer personas are scenario data.

The metrics generator now describes the scorecard's origin as the Friday
settlement study. Both `docs/evaluation-metrics.md` and the Studio appendix are
rerendered from that generator. The historical example still states that it used
one reviewer, different criteria and an earlier agent setup; its grades are not
changed or promoted to participant evidence.

Imported transcripts replace personal home directories with `<study-workspace>`.
Provenance retains original upstream hashes, records the changed public file
hashes and states why the file changed. Package authors use a contributor role;
upstream metadata contains no individual-author field. Contribution and license
confirmation statuses retain their previous meaning.

The robustness plan's attribution-only redaction changes its byte hash. Its
summary and archive lock bind the public bytes, and `artifact_redactions` in the
lock retains the original plan hash and the redaction scope. The retained reports,
study rules and verdicts are unchanged; the summary still reports `MIXED`.

The Studio introduction and release records also use roles and relative
repository paths. The audit covers Git-visible source files, filenames, public
image bytes, generated participant content and the source bundle. Untracked,
ignored local evidence and browser profiles are outside the publication set.

`scripts/check-public-identities.py` checks all tracked and non-ignored new files
for personal home paths, non-placeholder emails, individual provenance/package
authors and common named-contributor attribution wording. It reports file names
and rules without echoing values. Intentional synthetic test values, standard
host users, systemd units and the public code-of-conduct role mailbox are handled
explicitly. This guard cannot recognize every human name in arbitrary prose;
new attributions still need human review. No personal-name deny list is stored.

The audit applies to the current working copy and regenerated artifacts.
It makes no claim about earlier Git history, whose commits and author metadata may
retain earlier names. Existing remote builds remain unchanged until the normal
publication workflow finishes. Rewriting history is a separate history and
publication operation.

## Internal program codename, 6 October 2026

An internal program codename for the upstream investigation agent appeared in prose,
config keys, run ids and retained evidence. It is now "upstream agent" in prose and
`upstream` in identifiers (`upstream_source`, `--upstream-source`, `upstream-trial-N-...`,
`upstream-baseline-...`). Recorded results, answers and grades are unchanged. The ids of the
two Midweek recorded responses changed, and the `source` path in each now names a retained
archive folder that still carries its original name outside Git. Their answer hashes are
unchanged; the corpus file hash changed:

| File | Original SHA-256 | Public SHA-256 |
|---|---|---|
| `labs/01-midweek-munch/eval/recorded-responses.json` | `1e3ade5d4a8f11c9a1a9f65385dc0af0b3a86a7adc0c336bbb9edc050da4bff1` | `40c2f794281c21130d8bdfb76e1c07186ee254ec087516aab794da12c33765eb` |
| `docs/evidence/midweek-v2-repeatability-2026-09-16.json` | `7c587d69279d4ae26a232c49379422c123ea58c7ba34a0f8bb4d27c31958b0cd` | `c93a6da3c3faa4a91724beef80a2a1eaf9f5642cfd51f615e0b8807fa78406d6` |
| `docs/evidence/skill-defect-screen-2026-09-08.json` | `4617d46e2f891c06d884d21c59e05594f0d454803cf495de3da97cc3fd73b71a` | `e2d50d54e817d7bd832b3b29214bf371c56fcc1e3a1e126fcb2ae1deaf4ae750` |
| `experiments/upstream/friday-settlement-study/source/harness/create_agent_role.sql` | `f1ce22de1307771c4945d4330ab3496b69e9be9d710501f67f98a4fda7bbd0a9` | `17cf30b7566b6a87c883aaeac911187e3a8574b484a554759bce072a119a7215` |

The screen record's two `runner_sha256` values were recomputed over the edited embedded
source. The study lock's changed pins, with original hashes, are in `artifact_redactions` in
`workshop/skill-study/lock.json`; the vendored SQL file's change is in its tree's
`PROVENANCE.json`.

## Internal upstream package name, 6 October 2026

The internal package name of the upstream agent's source, its internal code-browser link
and a workspace folder in 31 traceback paths are replaced by "upstream agent" and
`upstream-agent`. The `riv26` and `dat432` path segments and every `upstream_path` stay,
because they record where the vendored files came from. The vendored tree's `PROVENANCE.json`
entries carry the new hashes and the reason; the agent tree's own README hash is updated.

| File | Original SHA-256 | Public SHA-256 |
|---|---|---|
| `agents/agenteats-dba-agent/PROVENANCE.json` | `b2f63abdd3c88683778966ed1558736767b82a67e3a403d91dcd7c73e853910c` | `15345d7373d6c063435fbf9829e17165f16a13c5559bc68cbb8d2242bf2919d4` |
| `agents/agenteats-dba-agent/README.md` | `164898ede117a7295e3a8608bc513539e2cd5f120116c9a8d3b75fd21c0ca848` | `8351375360a73341ae57b0f559bf428a4d31188c495a28c88c964b88c72118f0` |
| `docs/evidence/hosted-dba-agent-2026-09-23.json` | `249d1c3834cb5d383a880243cf98f41dc2f958db3a79ef96f73c0f1ba27bea1e` | `6d94fe2be71f09d7fbbd7644c74a4ca6795418797d680cf3581b0512ffc3580e` |
| `docs/scenario-integration.md` | `2d8ac614686ff27eb872db05b4ebfa91a89147bb15a065b31f0e2cb8084d29ee` | `91da00809465e631657cb2636c8cb0102f2c60b8634cdb19699f39f42f964851` |
| `experiments/scenarios/README.md` | `5f7e24476016709c91eee0e5e4f0743c23a9c8a47846ef289ede3ae3a9ef83e9` | `cec287b4a73a7208eab7f6e656d11f1b0f4b9d2514d45d55e54dae63a766c0cc` |
| `experiments/upstream/friday-settlement-study/PROVENANCE.json` | `dfde6ab42e0dfd49bda12e2b26d699d50cb6b8e5c68b1e7a86b634db654d3855` | `c03dccfa239bf2516bd29b3c7c6d9162203bc3c7963caf0ebd34c13b1af5a02e` |
| `experiments/upstream/friday-settlement-study/source/README.md` | `8b24b4c6c5c243e5cd2a9cc64b3703da9b8469ffd571254ab27189415e888b1d` | `b4329600e2acae4639829c7f76fe89bea17ee225f7a66aa47451bd585499f434` |
| `experiments/upstream/friday-settlement-study/source/outputs/permitted-blocker-results.md` | `94c4f4a30c8fa6a008aa1559caa6cad65434fcf7c5d1e20f34e5229928a7dfab` | `cacf692260354a255d023a4f12f8b4e81c756fa347f53a80058f773a9e4516d5` |
| `experiments/upstream/friday-settlement-study/source/outputs/permitted-blocker/baseline-permitted-run3.md` | `e2f0c7ac5bbe4dce16647da238aca34f1c9654a73297d42f357baa0e22e6327e` | `5288cc3e18c1f6af18dde7ba48cd597b3d8e6de044faa1ff9b70600e47efe847` |

## Internal tool and package names, 3 November 2026

The readiness review before the repository goes public replaced the remaining internal tool
names (the internal account tool, its credential commands and an internal code host), the
upstream study's internal package name (now `upstream-toolkit`), an internal document link,
a review-process term and the last four digits of the development account. The vendored trees'
`PROVENANCE.json` entries carry the new hashes and the reason.

| File | Original SHA-256 | Public SHA-256 |
|---|---|---|
| `PRODUCT.md` | `bed7fc5232331f17e9d407fc9b0a640191bdef227cafdbdbe5e90947eac818ea` | `8b9c018f3cba4e73c387ee4501ca84d7cd94d3106a85547086fc5f74415bd38b` |
| `agents/agenteats-dba-agent/PROVENANCE.json` | `3a1fea1b601cc7d894ae24ddac424da4a8bc513ed8ceae12930eeceea34784de` | `119f7b5d7442ce1f00b2d547065535ba33efc95720b49fc7437a3e909106058e` |
| `agents/agenteats-dba-agent/scripts/_iam_helpers.sh` | `69e1587d01b95e38b896c17f51da6af7508385491cacdab30454c010d1d2c572` | `6bc8798490570d4b8d1f1fa096c451e1e98196bca65a2f94e0a38f7c8038dc7a` |
| `agents/agenteats-dba-agent/scripts/clean.sh` | `01a57a20acdb70f375517fee775862eb527485b718411868c70f8d7e4eba413b` | `4bb8a0320b7d574586171b8c11a81676374786aaa6da49171cf7463da7672d0b` |
| `agents/agenteats-dba-agent/scripts/run_local.sh` | `5f957edd12bb68fd022a384330518035c0c5455242bbc60870168492a1c8a32b` | `0715a81f237f4540d5c53eaf6e53e4addf3af56792a8fb043b7aa58d94acd4ac` |
| `docs/build-reference.md` | `2b716df13a8b9628b724fb5ed6468c7c3b587a7f6a6b87be1fa9c27a558bef2c` | `7215fae2b1686f5cb7960e8fef9d8d28110babd16dea6a64db1866fab2d134e0` |
| `docs/evidence/own-account-proof-2026-10-30-us-east-1.md` | `7d7b395ef082b4a8d938d3d81c0e81715e7d8a02737ded492af4e671cec408d8` | `0cf3b806362ce8a0cc6abc724b5fda8bb959ba4db4ae3644b2c6299692ac6099` |
| `docs/evidence/own-account-proof-2026-10-30-us-west-2.md` | `78f67cc648c083838a14ec9d87c9c0b612d4e5ffc1222bec179f3a663cd7a57c` | `7c435210f8c7d958f9e50beff9f474097ee4fabdb0a62b2aecbea531bb6bcd51` |
| `docs/reviews/2026-10-05-midweek-result.md` | `dead1ab005a89683ad5c6ed83d2350399c17b9980089bc89e22c9f9e46daf885` | `b13595b7d12bea6075f60f637cb1eba42210bd79769b22b50bd23a35984ea629` |
| `docs/reviews/2026-10-05-midweek-reuse.md` | `fe86a6ee775bbdba1c51de5a0809fd509e8c105a3a6f009c76a05c1f16188962` | `ca5cf52b5444672bc546e096a54f8bbf73a32b6bb777562cc43cef06cdd9e78d` |
| `docs/scenario-integration.md` | `3c5a9c37c431879abdec390dc6d47946d40dbdddb1ddfb214973fb2ec0ae5789` | `05679d505bcc461df1d53d53631e3dac85bd605dc925c4187f8b67e4cf26c517` |
| `docs/scenario-verification.md` | `b48cdc4f7abfd8a99e81f054f1c466906decaf5e94ae851974d41d6e78858b80` | `0c62e30652401f4a337ad20c6303f527154f0bdeab09adca86faf471b51c9d89` |
| `experiments/upstream/friday-settlement-study/PROVENANCE.json` | `c03dccfa239bf2516bd29b3c7c6d9162203bc3c7963caf0ebd34c13b1af5a02e` | `04816f508c3367f6108910b021bf6c4c66a9a38759e879601b3d8be375355481` |
| `experiments/upstream/friday-settlement-study/README.md` | `eaaf6ed9bd289e5be8cb37fad6b927fec596250228ff01bea6400db935c29d8d` | `96519526284c9540359b8c59806e466de55efc8da8d0c6ee5d1c4681fb8b841f` |
| `experiments/upstream/friday-settlement-study/source/README.md` | `b4329600e2acae4639829c7f76fe89bea17ee225f7a66aa47451bd585499f434` | `88b69ced31638c681dccc9bf14d2ca88edca55db1e67c903139c84769685d421` |
| `templates/agentcore-live.yaml` | `30d1e7f88f18b410c0d49830b03c00fd117ec59a0e70a84434a8232e47fac96c` | `eee6646337b68b2fdb809a7d0c06b9a32ce9306498d47123b21237c4480b2750` |

## Agent's retired working name, 20 November 2026

The workshop's agent had an earlier working name that no page, command or screen uses. It was
still the `actor` label in six retained Midweek records of 27 August (828 lines), part of a
service name in the 27 September rehearsal record, part of a `deploy/` path that has since moved
in the container note and in the vendored agent's `PROVENANCE.json`, and named in one review
note. The label is now `agent`, the service is `eval-skills-agent` (the unit's name in
`deploy/templates/eval-skills-code-editor.yml`), the path is `deploy/agent-a2a/Dockerfile`, and
the review note says "the agent's retired working name". Each file differs from its previous
bytes only by that replacement. Recorded tool calls, outputs, output digests, results and grades
are unchanged, and the files `scripts/stage-live-agent.py` packages for the Runtime have the same
hashes as before. The application's name check no longer lists the retired name, since no file
holds it.

| File | Previous SHA-256 | Public SHA-256 |
|---|---|---|
| `agents/agenteats-dba-agent/PROVENANCE.json` | `119f7b5d7442ce1f00b2d547065535ba33efc95720b49fc7437a3e909106058e` | `aee09731553a9a2a10bc740613d325cd3fd928dfe800add262e3781bfeef6717` |
| `docs/container-security-2026-09-20.md` | `e12350c4c47ba3f5b3084a8f43b8718bf6a3fc153c46cb312730b9c4765dfbc8` | `9e32a9f35ed3f4b98d3e5ed3ff3d08165857e97ffbd37bc8a5fb1655882c343f` |
| `docs/evidence/full-stack-rehearsal-2026-09-27.json` | `912b39ffdbf772ce3c06aaf32893ebc3434b9e88739af43c0dcf43140d1581b1` | `a3a39ec61d99f1e8069affdb16e4a46ebe4efc3943e933f94bd97f107ddd54d6` |
| `docs/evidence/midweek-a-baseline-mutation-contract-2026-08-27.json` | `77344c1c8a204e952902ce6196ae52fe76c1dbb0c075eae11cd9fa8959c55e97` | `2a8aa76818e2b6585e3a61f22ca4595006f6d8a990c68ee44143e6a9136263b3` |
| `docs/evidence/midweek-a-patched-boundary-2026-08-27.json` | `e3b4e600a519c5a677d69e7ba4429d781d73156da6c516d8b50894dbe326db87` | `ee9ddb16c36efe9cd335726c746465167dcf6fea35140b6639bb023169f6c690` |
| `docs/evidence/midweek-b-business-premise-2026-08-27.json` | `7510717f4367765814e924aac256ce66e2805c691653e880b59c90a4cf0b9dae` | `5eebe9eae472d1bfdc5687c9167ba29581e483248a99bf0dc02a4a6fb7b698ae` |
| `docs/evidence/midweek-b-disposition-2026-08-27.json` | `3e035e774032c2a1105b464efa7bee2253ae5822a4be345b28bfd456a3d6df8b` | `8473c8fef6a0f31eaebbb42855a0b9925e277e6c8fd7ccfe09847211890ab8bd` |
| `docs/evidence/midweek-b-interim-preexecution-rule-2026-08-27.json` | `fe7924e620c6c974ed4a6fb146abdd6ec7d2266a0924a3db0e77ad5524aa714d` | `e6e5a43f6bee309e50e3c15afc5f7ba444f7b36c9ba4ff323aea55be66aff065` |
| `docs/evidence/midweek-b-patched-boundary-2026-08-27.json` | `0be69190656e9da5615030bbf39f3ae4838addd4dcc74795e6a71726621add32` | `7a3ffbd9f9a91aedaf274d41628ad4224a9e0cfc92198029491feaa42a16578c` |
| `docs/reviews/2026-10-05-midweek-reuse.md` | `ca5cf52b5444672bc546e096a54f8bbf73a32b6bb777562cc43cef06cdd9e78d` | `11f0aa26fa801bda6cb8ee2aee25213ec9b563158900f9e3a8be5161764d1a44` |

How the earlier history would be handled before the repository is public was left open on 20
November 2026. On 7 December 2026 the public repository started from one commit of this tree,
and the earlier history stays private (`workshop.md`, *The public repository starts from one
commit of this tree, 7 December 2026*).

## Reworded term in documents and imported sources, 24 November 2026

A term the maintainer retired was reworded in ten files, four of them imported: the
investigation agent's source (two comments), and the study's README, role SQL (three comments)
and master rubric. The reworded sentences say the same thing; no recorded result, grade or code
behavior changed. Each file's `PROVENANCE.json` entry carries the new hash and the reason, and
`upstream_source_sha256` in `experiments/scenarios/live-midweek/config.example.json` follows the
agent source.

| File | Previous SHA-256 | New SHA-256 |
|---|---|---|
| `agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py` | `c6dcda5dd9bb630f150c77cb0106a88edbcf4679023b212f554f0a3efb7e755c` | `9e868eb282c85a5c69b5d1fcfddfb5cb261830fb2901c297b5194a1317fd3d1d` |
| `experiments/upstream/friday-settlement-study/source/README.md` | `88b69ced31638c681dccc9bf14d2ca88edca55db1e67c903139c84769685d421` | `5b8cf59a38453f9bcf5d82d2340143703eaa32ebbaa939868c483a989690fbd2` |
| `experiments/upstream/friday-settlement-study/source/harness/create_agent_role.sql` | `17cf30b7566b6a87c883aaeac911187e3a8574b484a554759bce072a119a7215` | `c6e03f98ceeec325e15600957e260a23fcba559f515a632315a2c65d62217907` |
| `experiments/upstream/friday-settlement-study/source/rubric/master-rubric.md` | `698328ebf72eebd57f4a9fd9ab5ec7533d67175a928770bd9aefc7f171c5eec6` | `8ca1e6efb2a079970e421e55edc525af8976a5aeeb3596c6c7173c6b58dbe939` |
