# Model usage per comparison, 6 October 2026

The token counts the backend recorded (`usage_summary` in each comparison report) for one
comparison per lab on a deployed stack at source `0d0e2ed3638c401800e381fb119f790d357c6df1`. The
agent ran on `global.anthropic.claude-opus-5`. The graders ran on `global.anthropic.claude-opus-5`
and `global.anthropic.claude-sonnet-5`. Each comparison was one pair: two investigations, without
and with the skill, and four reviews, because each grader reviews both answers. No call failed, and
no prompt-cache tokens were read or written: the agent did not cache its prompt until 6 November
2026 (`docs/live-agent-comparison.md`), so these counts are the uncached baseline.

| Lab | Agent input | Agent output | Grader input | Grader output |
|---|---:|---:|---:|---:|
| Midweek Munch | 600,085 | 28,373 | 199,870 | 23,312 |
| Friday Frenzy | 732,181 | 30,064 | 255,850 | 17,591 |
| Super Bowl Sunday | 1,054,338 | 42,291 | 193,488 | 26,220 |

Input is 96% of the agent's tokens. The source files are the three deployed comparison reports in
the maintainer's scratch folder, `.local/test-captures/2026-10-06-shared-eval/deployed/`, which is
not published. The 27 September full-stack rehearsal
([`full-stack-rehearsal-2026-09-27.json`](full-stack-rehearsal-2026-09-27.json)) recorded lower agent
counts at an earlier source (276,483, 574,260 and 655,695 input tokens for both sides), before the
skills and tool results grew. The own-account cost table shows this record as its figures from
before caching, beside the 10 November 2026 ones. Every
comparison report carries `usage_summary`, so the next event can re-measure it. The 10 November
2026 test events did, with caching: [record](model-usage-2026-11-10.md).

## Prices

List prices from the AWS Price List API in us-east-1, read on 6 November 2026, per million tokens
for global cross-Region inference: Claude Opus 5 at $5.00 input and $25.00 output, and Claude
Sonnet 5 at $2.00 input and $10.00 output. The Regional (not global) prices are 10% higher. The
report gives one total for both graders, so the table prices grader tokens half at each model's
price: $3.50 input and $17.50 output per million.

| Lab | Agent | Graders | Comparison |
|---|---:|---:|---:|
| Midweek Munch | $3.71 | $1.11 | $4.82 |
| Friday Frenzy | $4.41 | $1.20 | $5.62 |
| Super Bowl Sunday | $6.33 | $1.14 | $7.47 |
| Three labs | | | $17.90 |
