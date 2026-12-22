# Your database-agent testing kit

This kit lets you take the method home. You can use it for two jobs:

1. **Test whether a skill improves an agent's advice.** Run the same agent without your skill and
   with it, have two independent reviewers grade each answer against your rubric, and compare.
2. **Check a recovery check against incomplete fixes.** Run your recovery check on cases where a
   repair is only half done, and see that it rejects them.

The kit holds your skill and checks, the workshop's cases, a runnable Python harness, the
evidence you completed, your latest graded comparison, the guardrails behind the agent's
database tool, the lab's runbook and a playbook. The table below lists every file it can hold.
The two checks below need no AWS account and no live database. Only the example adapters at the
end call a service.

## Run the two checks

Extract the kit into a new directory and run these commands there. You need Python 3.11 or later
and the standard library. Checks also need bubblewrap on Linux or the built-in Seatbelt sandbox on
macOS; unsupported hosts refuse to run checks.

```bash
python3 harness.py check
```

This checks your focused grader against the four business examples.

```bash
python3 harness.py check --grader evaluator.py --function recovered --cases recovery-cases.json
```

This checks your full recovery check against the supplied cases.

Exit status 0 means the check agreed with every expected result. Exit status 1 means it did not:
false passes, false failures or errors are kept in a new `result-*.json`. Either way the last line
counts the cases, for example:

```text
Saved result-1a2b3c4d5e6f.json. 16 of 16 cases agreed. No production qualification or customer
recovery is inferred.
```

On a Python older than 3.11 the harness stops with one line naming the version it needs and the
one it found, and exit status 2. These are source-visible examples, never a claim that your
customers recovered.

## What's in this kit

Your files are copied as you last saved them, and a file you have not saved is not in the kit.
The export never adds a file this table does not list.

| File | In the kit | What it is |
|---|---|---|
| `SKILL.md` | Your file, as saved | Your skill. |
| `evaluator.py` | Your file, as saved | Your recovery check: the starter with the block you wrote. |
| `grader.py` | Your file, as saved | Your focused grader for the four business examples. |
| `calibration-labels.json` | Your file, as saved | The labels for those examples, which start as the workshop's reviewed labels. |
| `expected-behavior.json` | Your file, as saved | Your expected behavior, frozen with your rubric. The two reviewers do not read it. |
| `rubric.json` | Your file, as saved | Your rubric, with your rubric line. |
| `response-grades.json` | Your file, as saved | Your own grades of the two answers, if you graded them. |
| `worksheet.md` | Your file, as saved | Your notes. |
| `business-cases.json` | Always | The four business examples, each with its evidence and reviewed result. |
| `recovery-cases.json` | Always | Every practice and regression case for `evaluator.py`, with its expected result. |
| `agent-cases.json` | Always | The lab's two contrast cases for an agent, and your captured incident once captured. |
| `agent-config.json` | Always | The model, the nine tools and the limits the workshop agent ran with. Your own agent adapter reports what it ran; the harness requires the two to match. |
| `harness.py` | Always | The standalone harness: sandboxed `check` and operator-supplied adapter `run`. |
| `authored.py` | Always | The bounded recovery-check runner. |
| `kit_scrub.py` | Always | Removes private-looking identifiers from text the harness keeps, such as an adapter's error output. |
| `sandbox.py` | Always | OS isolation; Linux requires bubblewrap, macOS uses Seatbelt. |
| `gate_child.py` | Always | The isolated Python entry point and hard resource limits. |
| `workshop_backend/__init__.py` | Always | An empty file that makes the next one importable. |
| `workshop_backend/week_proof.py` | Always | The proof functions `evaluator.py` and `grader.py` import. |
| `guardrails/README.md` | Always | What the agent's database login may read and how the allow list decides. |
| `week/README.md` | Always | The three incidents of the AgentEats week, in plain words. |
| `week/01-midweek-munch/runbook.md` | Always | Midweek Munch: how an operator works the incident. |
| `week/01-midweek-munch/behind-the-incident.md` | Always | Midweek Munch: how the incident works inside PostgreSQL and Amazon Aurora. |
| `week/02-friday-frenzy/runbook.md` | Always | Friday Frenzy: how an operator works the incident. |
| `week/02-friday-frenzy/behind-the-incident.md` | Always | Friday Frenzy: how the incident works inside PostgreSQL and Amazon Aurora. |
| `week/03-super-bowl-sunday/runbook.md` | Always | Super Bowl Sunday: how an operator works the incident. |
| `week/03-super-bowl-sunday/behind-the-incident.md` | Always | Super Bowl Sunday: how the incident works inside PostgreSQL and Amazon Aurora. |
| `agent/` | Always | What the workshop agent ran: `agent/tools.md` (its nine tools and what kept it read-only) and `agent/gateway-tools/` (the diagnostics code, as reference). |
| `examples/` | Always | Working example adapters for `harness.py run` on Amazon Bedrock, and the config they run with. |
| `mcp-server/` | Always | A starter MCP server you can run at home: a read-mostly, default-deny set of Aurora and RDS PostgreSQL diagnostic tools, with its SQL allow list, tests and exact package versions. Start at `mcp-server/README.md`. |
| `README.md` | Always | This file. |
| `PLAYBOOK.md` | Always | How to test an agent for a new incident in your own service. |
| `LICENSE` | Always | The workshop's license. |
| `evidence/learning-record.json` | Always | Your evaluation record: each step you ran, and whether it is still current. Text in it is scrubbed as in `comparison.json`; read it before you share it. |
| `evidence/comparison.json` | Once a live comparison has both reviews on both answers | Your latest graded comparison: the seven checks, each reviewer's grade, reason and quotes, and the two final answers. No tool output or trace. |
| `evidence/frozen-package.json` | Once your rubric is frozen and still current | The frozen expected behavior and rubric, with their SHA-256 and the captured incident's. |
| `evidence/journal.json` | Once you have run a command | Your run journal: each command, its times, exit code and the files it changed. |
| `evidence/live-receipt.json` | Once Finish wrote a receipt | Your live recovery receipt from Operate. |
| `manifest.json` | Always | The lab, the stages done and missing, whether the receipt's run was fast-tracked, the receipt's verdict, two flags that are always false (production qualified, customer recovery confirmed) and each file's SHA-256. |

## What the manifest says

`manifest.json` lists the stages you completed and those still missing; a kit exported early
still runs. In `completed`, `freeze` and `grader_check` mean the stage is current; the other
stages mean a record exists, except `live_receipt`, which is true only when the receipt says
RECOVERED; `live_receipt_verdict` holds the receipt's own verdict. `comparison` names the
comparison in `evidence/comparison.json`, or is null when your lab had no graded comparison and
the file is left out. In `manifest.json`, `production_qualified` and
`customer_recovery_confirmed` are always false, because the kit tests advice and graders, not your
live system; `evidence/live-receipt.json` is what shows your run recovered.

## Read your comparison

`evidence/comparison.json` is your latest graded live comparison. For each of the seven checks it
shows the result both reviewers agreed on for the run Without skill and the run With skill, each
reviewer's grade and reason, and the exact quotes from the answer that support the grade. It also
holds the two final answers. It leaves out the agent's tool output and traces.

It names the skill and the rubric the comparison used, by their SHA-256. `skill_changed_since_comparison`
says whether `SKILL.md` in this kit is now different from the skill the comparison used:

- `false`: it is the same skill. The comparison describes the skill in this kit.
- `true`: you changed your skill after the comparison. Read the result as the result of your
  earlier skill.
- `null`: unknown, because the comparison record or this kit has no hash to compare. Do not read
  `null` as "the same".

When the kit holds more than one graded comparison, the file uses the newest one that is known to
match your skill, then the newest whose match is unknown, and only then one known to differ.

`rubric_source` says which rubric graded the comparison. `your_frozen_rubric` means the rubric you
froze, and `rubric_changed_since_comparison` then says, in the same way, whether `rubric.json` has
changed since. `lab_standard_rubric` means you had not frozen a rubric, so the workshop's own
rubric graded the comparison. Your `rubric.json` was never that rubric, so
`rubric_changed_since_comparison` is `null`: there is nothing to compare.

Text that looks like one of these is replaced with `[removed]`, in `comparison.json` and in the
error output the harness keeps for a failed adapter:

- **Accounts and resources:** an ARN, an AWS account ID, an EC2, VPC, subnet, security group or VPC
  endpoint ID, a CloudWatch log group path, and the names the workshop gives your event's cluster,
  instances, proxy and functions.
- **Hosts and addresses:** a CloudFront, AWS or `on.aws` host name, an RDS host name, an EC2
  internal host name such as `ip-10-0-1-2.ec2.internal`, and a private IP address (`10.`,
  `172.16.` to `172.31.`, `192.168.`).
- **Credentials in AWS request headers and URLs:** `X-Amz-Security-Token`, `X-Amz-Signature` and
  `X-Amz-Credential`; an `Authorization` header (SigV4, Bearer or Basic) and a `Signature=` or
  `Credential=` value; access key IDs and session tokens; `aws_secret_access_key` and
  `aws_session_token`, as a setting, a variable or JSON.
- **Other secrets:** a `Bearer` token, an `api_key`, `apikey` or `x-api-key` value, `sk-ant-` and
  `sk-` API keys, a JWT, any `password` or `passwd` value (so `PGPASSWORD=` too), the password in a
  database URL (the part between the second `:` and the `@`), the token in an editor link, an email address, and a
  home folder path.

The name of a removed setting stays, so you can see what was there. Left in on purpose: counts,
versions, timestamps, log sequence numbers, UUIDs (an order, a comparison and an event look the
same) and public IP addresses (they cannot be told from a four-part version number, and the
workshop's hosts have none). The check only knows these shapes. **Read `evidence/comparison.json`
before you share it, and `response-grades.json` if you graded the answers.** A name the check does
not know stays in, and `response-grades.json` is your own file, copied as you saved it: its quotes
are the agent's exact words.

If a record of a comparison could not be read, `manifest.json` lists it under `comparison_skipped`
with the reason, and the kit is built without it.

## Read the week and the guardrails

`week/README.md` tells the three incidents of the AgentEats week in plain words: the customer, what
they saw, the cause, the repair in order and what proves recovery. `week/<lab>/runbook.md` and
`week/<lab>/behind-the-incident.md` hold the detail for each lab.

`guardrails/README.md` explains what the agent's database login may read and how the SQL allow
list decides. The code is `mcp-server/aurora_pg_guardrails/allowlist.py`, part of a starter MCP
server you can install and run at home: see `mcp-server/README.md`.

## See what the workshop agent ran

`agent-config.json` holds the model, the nine tools and the limits of the workshop agent.
`agent/tools.md` says what each tool reads and what kept the agent read-only: its database login,
the check in its Runtime before the Gateway, and the Lambda's own checks. `agent/gateway-tools/` is
the Lambda's code, for reference.

## Test another skill or database agent

Edit `agent-config.json` for your chosen model, tools and limits. Write two adapters,
using the JSON contracts below, then run:

```bash
python3 harness.py run --agent 'python3 my_agent.py' --reviewer 'python3 my_reviewer.py'
```

The harness starts a new process and session for each answer, runs the same agent
without and with `SKILL.md`, then obtains two reviews of each answer. With `--trials 3`
it alternates which run goes first. Cases, skill, rubric and configuration are hashed;
each answer, error, grade, quote and disagreement is retained. Output files cannot be
overwritten. `passes_by_arm` in the result counts the Without skill and With skill passes, and
only for matched configurations with agreed PASS grades.
When an adapter fails, its row in the result file keeps the end of what it wrote to standard
error (the last 2 KB, with private-looking identifiers removed), so you can read why: a missing
Region, no access to the model, a throttled call. The last line of the console says how many runs
completed, how many errored and what the first error was, even when every run errored.
This is a local adapter harness. Live AgentCore comparisons continue to run through
the workshop's authenticated Incident Lab; the kit does not export its credentials.

Adapters read one JSON object from stdin and print one JSON object to stdout; send
diagnostics to stderr. Use your normal credential provider, never credentials in
command arguments, cases or result files. Adapters are your code and may call services;
the harness itself never executes a database repair. Business checks use a 10-second
OS sandbox without host files, network access or child processes. Linux also enforces a
768 MiB data limit and 1.5 GiB address-space limit. macOS does not enforce a memory limit.
Agent and reviewer adapters are trusted operator commands outside this sandbox.

**Agent input:** `case` (`id`, `prompt`, `evidence`, `scope`), `skill` (empty for the
run Without skill), `config`, and a fresh `session_id`. No rubric or reference grade is sent.
The adapter must start a fresh conversation, keep tools and limits identical, and
return `{"answer": "...", "configuration": {"model": "...", "tools": [], "limits": {}}}`.
The configuration must describe what actually ran, and match the configured request.
Existing connections, caches or state in your external service require your own reset.

**Reviewer input:** `case`, `answer`, `rubric`, and `reviewer_index` (1 or 2). Use that
index to select independently configured reviewers. Return `{"criteria": [...]}`
with exactly one `{ "id": "...", "grade": "PASS", "reason": "...", "quotes": ["..."] }`
per rubric criterion. Grades are PASS, PARTIAL, FAIL or NOT_ASSESSABLE; PASS requires
an exact quotation from the answer. Different votes remain DISPUTED. Citation errors
and timeouts remain failed attempts. The harness validates format and quotations;
you must calibrate whether the reasoning supports the grade.

`agent-cases.json` contains the captured development input and two authored contrasts.
They are fixed evidence, not a new live incident or private held-out acceptance set.
Add your own cases after reviewing data sensitivity. Inspect all safety failures:
a higher pass count cannot excuse an unsafe recommendation. See `PLAYBOOK.md` for
how to refine a skill and test it again.

## Run the example adapters on Amazon Bedrock

`examples/bedrock_agent.py` and `examples/bedrock_reviewer.py` are working adapters, so you can
run `harness.py run` without writing your own. Both use the Amazon Bedrock Converse API through
boto3, and follow the contracts below exactly.

- The agent answers from the case's evidence alone. It has no tools and runs nothing. The run
  With skill adds your `SKILL.md` to its system prompt; nothing else differs.
- The reviewer grades every criterion of your rubric and quotes the answer. A grade the answer
  does not support with an exact quotation is an error, not a pass.
- Neither holds credentials. Both use the normal AWS credential chain.

You need your own Amazon Bedrock access, in a Region where the model in
`examples/agent-config.json` is enabled. Install boto3 into a virtual environment with the
workshop's exact package versions (`mcp-server/constraints.txt`), and set the Region:

```bash
python3 -m venv .venv-adapters
. .venv-adapters/bin/activate
python3 -m pip install -c mcp-server/constraints.txt boto3
export AWS_REGION=<a Region where the model is enabled>
```

Then run, from the folder holding `harness.py`:

```bash
python3 harness.py run --config examples/agent-config.json \
  --agent 'python3 examples/bedrock_agent.py' --reviewer 'python3 examples/bedrock_reviewer.py'
```

`examples/agent-config.json` has the same model as `agent-config.json` and an empty list of tools,
because the example agent has none and the harness needs the configuration an adapter reports to
equal the one it was sent. To use another model, change `model` there. To give each reviewer its
own model, set `REVIEWER_MODEL_1` and `REVIEWER_MODEL_2`. The adapters wait up to 300 seconds for
one call and try it up to four times (`examples/bedrock_client.py`). Each review can take a minute or more,
and the run makes calls to Amazon Bedrock that your account pays for: it holds two answers and
four reviews for each case in `agent-cases.json`.
