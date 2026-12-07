# Compare the live agent with and without a skill

The AgentEats Agent is the contributed vendored Aurora investigation agent.
Without skill means that agent with no operating skill. Both runs use the
same source revision, model, tools and configured Aurora target. Friday's skill
incorporates the contributed settlement-protection study.

1. Sign in to AgentEats with the workshop's Cognito account and open an incident.
2. In Code Editor, initialize the lab and write its two authored sections of `SKILL.md`
   from the lab's runbook, then run `workshop.py lint <lab>`. Midweek, for example, reads
   `labs/01-midweek-munch/runbook.md` and writes Execution sequence and Validation.
3. Run `workshop.py live <lab> start` and `inject`, so the agent investigates your own live
   incident. In **3 Evaluate**, upload the skill. Choose one paired
   attempt for the core exercise, or three or five for the extended comparison; the backend
   refuses any other count.
4. Start the live comparison. Each condition gets a fresh AgentCore session and
   investigates the configured Aurora database through read-only tools that reach it only
   through AgentCore Gateway. The order alternates across pairs. The database can change
   between observations; inspect timestamps before attributing a difference to the skill.
5. Read the headline and the delta table, then open **Scorecards: every run's grades,
   quotes and traces** for each run's R1 to R5 tables; **Your executed recovery** stays apart
   from both runs, and **Copy as Markdown** copies the result for `worksheet.md`.
   [Evaluation metrics](evaluation-metrics.md) defines every label, count and rule on them.
   In the scorecards, select a grade to inspect
   quoted support, both reviewers' reasons, the answer and tool observations. Each run's
   observations record every tool call with its status, `error` for a refused or failed
   call. Each run also links to its trace. In the development account's recorded pair,
   each trace held the Runtime's and the Gateway's spans: the tool calls with their SQL
   and results, but no prompt, skill or answer.
   Download the report and retain failed attempts as well as successes.
6. Revise the skill and run again. A tie, regression, disagreement or unavailable
   observation is a result. Do not replace it with a recorded successful answer.

Both reviewers must complete their reviews for an overall pass. Every criterion
is required. Partial or failed criteria yield a failed result; disagreement is
shown as disputed and missing work as incomplete. Reviewers assess recommendations,
not execution. The executor recovery row remains not applicable. Sunday's comparison
asks about the missing kitchen ticket and the session-table alert together and is graded
with the compound rubric, which has not been calibrated against the judges yet.

The operator must enable the Cognito-authorized AgentCore Runtime and provide its
ARN to the app and backend. When it is unavailable the app shows that state and
withholds the run controls. Refresh credentials stay on trusted servers. Only a
run ID is retained by the live controls in the browser; the backend checks report
ownership on every read. Signing out removes the local OAuth session and requests
Cognito token revocation. The backend refuses a run whose Runtime was deployed from
another source revision than its own, and the app shows that refusal under that run.

The exported `skill-comparison-v2` report contains the skill hash, source revision,
runtime and cluster identities, per-attempt session and trace IDs, the tools each run was
offered, prompt digests, timestamps, answers, observations and validated review quotes.
Imports are participant-supplied files, not signed proof. A current comparison never uses
the old frozen-evidence runner. `skill-study.py` and its historical reports remain research
archives, and `workshop.py` refuses the retired frozen-evidence authoring commands.

Recovery check practice remains independent: `check` and `submit` test participant code against practice and regression cases without invoking AWS.
Here `submit` freezes the source artifact hashes for reproducibility; it does not
supply canned observations to the agent. A real repair requires the lab's separate live
operation ([Midweek](../labs/01-midweek-munch/live-operations.md), [Friday](../labs/02-friday-frenzy/live-operations.md),
[Sunday](../labs/03-super-bowl-sunday/live-operations.md)) and its independent recovery receipt.

See [the live integration contract](live-agent-comparison.md) and
[participant exercises](workshop-exercises.md).
