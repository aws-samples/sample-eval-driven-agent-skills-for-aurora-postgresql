# Contributing Guidelines

Thank you for your interest in contributing to our project. Whether it's a bug report, new feature, correction, or additional
documentation, we greatly value feedback and contributions from our community.

Please read through this document before submitting any issues or pull requests to ensure we have all the necessary
information to effectively respond to your bug report or contribution.


## Reporting Bugs/Feature Requests

We welcome you to use the GitHub issue tracker to report bugs or suggest features.

When filing an issue, please check existing open, or recently closed, issues to make sure somebody else hasn't already
reported the issue. Please try to include as much information as you can. Details like these are incredibly useful:

* A reproducible test case or series of steps
* The version of our code being used
* Any modifications you've made relevant to the bug
* Anything unusual about your environment or deployment


## Contributing via Pull Requests
Contributions via pull requests are much appreciated. Before sending us a pull request, please ensure that:

1. You are working against the latest source on the *main* branch.
2. You check existing open, and recently merged, pull requests to make sure someone else hasn't addressed the problem already.
3. You open an issue to discuss any significant work - we would hate for your time to be wasted.

To send us a pull request, please:

1. Fork the repository.
2. Modify the source; please focus on the specific change you are contributing. If you also reformat all the code, it will be hard for us to focus on your change.
3. Ensure local tests pass.
4. Commit to your fork using clear commit messages.
5. Send us a pull request, answering any default questions in the pull request interface.
6. Pay attention to any automated CI failures reported in the pull request, and stay involved in the conversation.

GitHub provides additional document on [forking a repository](https://help.github.com/articles/fork-a-repo/) and
[creating a pull request](https://help.github.com/articles/creating-a-pull-request/).


## Local development setup

Use Python 3.13.18 and Node 22.23.5, as CI does: `.python-version` and `.nvmrc` name them
(`uv python install 3.13.18`, `nvm install 22.23.5`), and the checks fail on any other release.
Install the five Python packages editable, with their dev extras, under the same constraints
file and with the live-week requirements CI installs, plus both frontend dependency trees:

```bash
"$(uv python find 3.13.18)" -m venv .venv && source .venv/bin/activate
python -m pip install --constraint constraints-reinvent-2026.txt \
  -e "mcp-server[data-api,dev]" \
  -e "scenarios[data-api,dev]" \
  -e "evals[bedrock,dev]" \
  -e "agenteats[dev]" \
  -e "backend[agent,dev]" \
  pre-commit
python -m pip install --constraint constraints-reinvent-2026.txt \
  -r experiments/scenarios/live-week/requirements.txt

cd agenteats-app && npm ci && cd ..
```

### Run the checks

```bash
# Every Python test: the repository's own, the own-account package and the five packages
.venv/bin/python scripts/run-tests.py

# Lint, format, type check, YAML/JSON/TOML, private-key scan, bash -n
pre-commit run --all-files

# The AgentEats storefront and Incident Lab
cd agenteats-app && npm run typecheck && npm test && npm run build
```

CI also runs the browser suites in its `agenteats-browser` matrix
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)), so check that matrix for the current list.
To run them all locally, build with `NITRO_PRESET=node-server` exported, then `npm run test:browser`
in `agenteats-app/`.

### Pre-commit hooks

Install them once so the same checks CI runs also run on every commit. `pre-commit` came with
the install above:

```bash
pre-commit install
```

Configuration lives in three root files, shared by all five packages:

| File | Governs |
| --- | --- |
| `ruff.toml` | Lint rules and formatting (line length 100, import sorting, `flake8-bandit`) |
| `mypy.ini` | Type checking. The guardrail core (`allowlist`, `validation`, `executor`) additionally requires full annotations, because an unchecked type there means an unverified safety contract |
| `.pre-commit-config.yaml` | Which hooks run, and in what order |

Everything must be clean before a pull request: CI runs `pre-commit run
--all-files` as a required job, so a warning is a failure, not a note.

### Security expectations for this repository

This is a public teaching repository. Two rules are absolute:

* **No credentials, ARNs, account identifiers, PII, or customer data** in any
  file, including docs, skill definitions, and test fixtures. The
  `detect-private-key` hook is a backstop, not a substitute for judgment.
* **Changes to `mcp-server/aurora_pg_guardrails/allowlist.py` need tests both
  ways.** A new blocking rule needs a test proving the dangerous statement is
  rejected *and* a test in `TestNoOverBlocking` proving legitimate reads still
  pass. A rule that over-blocks breaks the workshop; one that under-blocks
  hands participants a false lesson about defense in depth.


## Finding contributions to work on
Looking at the existing issues is a great way to find something to contribute on. As our projects, by default, use the default GitHub issue labels (enhancement/bug/duplicate/help wanted/invalid/question/wontfix), looking at any 'help wanted' issues is a great place to start.


## Code of Conduct
This project has adopted the [Amazon Open Source Code of Conduct](https://aws.github.io/code-of-conduct).
For more information see the [Code of Conduct FAQ](https://aws.github.io/code-of-conduct-faq) or contact
opensource-codeofconduct@amazon.com with any additional questions or comments.


## Security issue notifications
If you discover a potential security issue in this project we ask that you notify AWS/Amazon Security via our [vulnerability reporting page](http://aws.amazon.com/security/vulnerability-reporting/). Please do **not** create a public github issue.


## Licensing

See the [LICENSE](LICENSE) file for our project's licensing. We will ask you to confirm the licensing of your contribution.
