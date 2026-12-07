# Specialist container security repair, 20 September 2026

## Completed checks and repairs

The earlier tool/Finch blockers were rechecked and resolved without restarting the engine or touching unrelated images. Read-only export works. Installed official Trivy 0.74.0 into ignored task storage and verified the release asset against both GitHub asset digest and publisher checksums. The initial scan hit an absent Docker Desktop credential helper; a separate empty task-local DOCKER_CONFIG allowed anonymous access to the public vulnerability database without copying or changing existing credentials. The database was updated2026-09-20T19:19:55Z and downloaded22:19:08Z.

Built the exact published5d1ca7990183ccef2ea05d90e7ca6ab13644da77 specialist from a minimal Git-object context. Its scan returned183 package/advisory occurrences: Debian3critical/54high/63medium/58low/2unknown and Python2high/1medium. Earlier-image and exact5d scans remain separate JSON evidence.

Repaired two source files only:

- `.dockerignore`: default-deny context with explicit inclusion of all Dockerfile COPY inputs, plus nested private-file/cache exclusions. A real scratch COPY/export test retained all six representative required inputs and Dockerfile and excluded15 root/nested private/generated canaries. No actual secret was used. The initial fixture used a relative Dockerfile path that Finch resolved against the calling directory; that failed attempt is retained, and the corrected absolute-file test passed.
- `deploy/agent-a2a/Dockerfile`: updated the immutable official Python3.13-slim index to `sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0`, published19September. The verified arm64 child is `sha256:e2a5fce94bd761967528a12f16d707c2613e1522f3f2d77fa45766f45962547f`. [Official tag metadata](https://hub.docker.com/v2/repositories/library/python/tags/3.13-slim), [official Dockerfile](https://github.com/docker-library/python/blob/master/3.13/slim-trixie/Dockerfile).

No global Python constraints changed. Current pip26.2.1 is the latest release according to PyPI; installing separate newer msgpack/setuptools would not change pip's private vendored copies.

The repaired workingtree image is Debian13.7, image config identity `sha256:9b0d040167c7666fe91c442401657eab82441cffacb49118436ae53f82393863`. It builds, passes pip dependency consistency, nonroot UID10001, guarded specialist imports and prompt loading, and responds through real loopback HTTP on /ping and /.well-known/agent-card.json. The first detached-run attempt used Docker's accepted --rm/-d combination, which this Finch rejects; the corrected detached run passed and its own container was removed. No AWS credentials or mutations were supplied.

This is a workingtree Dockerfile repair on source parent5d, not the final report-inclusive published image. Rebuild, rescan and check the exact final source SHA after publication. Raw scan, summary, source hashes, image identity and archive digest are recorded in `container-security-repair-summary.json`.

## Remaining findings: scan remains FAIL

The base update removes all3critical findings and all OS findings for which this distribution has a supplied fixed version. The unsuppressed repaired-image scan still returns155 occurrences: OS44high/49medium/57low/2unknown, Python2high/1medium. No severity filter, ignore-unfixed flag, ignore list, vulnerability suppression or scanner-data edit was used.

The44high OS occurrences represent eight CVE IDs across binary packages. Current Debian trixie records retain these vulnerabilities, with no trixie fixed version. A fix in Debian unstable is not a supported backport for this base:

| Advisory | Upstream component/boundary | Current vendor position |
|---|---|---|
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | ncurses infocmp tool processing terminal descriptions | Trixie vulnerable; no DSA planned for the minor issue. |
| [CVE-2026-16742](https://security-tracker.debian.org/tracker/CVE-2026-16742) | systemd-homed local privilege path | Trixie vulnerable; systemd-homed binary is absent in this image. Source-package attribution alone does not establish this component is installed. |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | libacl pathname/symlink operations | Trixie vulnerable; vendor plans a point-release update rather than individual backports. |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | util-linux privileged mount hooks | Trixie vulnerable, fix exists in unstable; no DSA for trixie. |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | nsenter cgroup descriptor/privilege handling | Same vendor status. |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | authorized subdirectory mount path resolution | Same vendor status. |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | restricted bind mounts and ownership changes | Same vendor status. |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | Perl Archive::Tar unbounded input allocation | Trixie fix postponed pending upstream regressions. This minimal image cannot import Archive::Tar. |

Nonroot execution and zero effective capabilities were observed in the local test container. NoNewPrivs was0; do not infer an additional control that was not configured. These observations do not prove arbitrary deployment configurations are immune, and no exploit or production-container mutation was attempted. Remaining library/tool warnings are not waived. The smallest external resolution is a reviewed supported vendor update or explicit security-owner disposition of applicable remaining findings; changing to unstable, patching vendor libraries ad hoc, or marking the scan green is not justified.

The three Python findings derive from pip's bundled SBOM rather than installed top-level msgpack/setuptools distributions. [Pip26.2.1 vendoring configuration](https://github.com/pypa/pip/blob/26.2.1/pyproject.toml) drops msgpack compiled extensions and the setuptools implementation, keeping pkg_resources. Actual image checks confirm: msgpack uses `pip._vendor.msgpack.fallback`, no msgpack shared object exists, no setuptools import/code exists, and pkg_resources remains. This gives bounded component-absence evidence, not a rewritten scan:

- [GHSA-6v7p-g79w-8964](https://github.com/msgpack/msgpack-python/security/advisories/GHSA-6v7p-g79w-8964) describes an out-of-bounds crash after reusing an errored streaming Unpacker. The image uses pip's pure-Python fallback, not the affected compiled extension; applicability is therefore not established for this image.
- [CVE-2025-47273](https://github.com/pypa/setuptools/security/advisories/GHSA-5rjg-fvgr-3xxf) affects PackageIndex.download. The setuptools implementation containing that method is absent.
- [CVE-2026-59890](https://github.com/pypa/setuptools/security/advisories/GHSA-h35f-9h28-mq5c) concerns setuptools source-distribution inclusion rules on Unicode-normalizing filesystems. That implementation is absent, and this is a Linux runtime image, not the macOS sdist-building environment described by the advisory.

Keep all raw results visible. No patched pip release is currently available, and unsupported edits to vendored implementation/SBOM are not an authorized-quality repair. This triage does not justify reporting zero container vulnerabilities.

## Evidence

`dockerignore-context-check-corrected.json`, `container-final-build.json`, `os-scan-5d1ca799{,-summary}.json`, `container-security-base-{inspect,runtime,transport,reachability}.json`, `os-scan-security-base.json`, `container-security-repair-summary.json`, `trivy-tool/installation.json`, and `owned-image-archive-cleanup.json` contain exact identity, commands, status and cleanup proof. Initial failures are retained in the corresponding earlier logs/receipts. The scalar raw totals count package/advisory occurrences, not unique CVEs.
