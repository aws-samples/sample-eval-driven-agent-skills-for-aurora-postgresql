# Model usage per comparison with prompt caching, 10 November 2026

The token counts the backend recorded (`usage_summary` in each comparison report) on two Workshop
Studio test events, one in `us-east-1` and one in `us-west-2`, at source
`72d45c6e2815c7ddd7acb5d14fd705ab9450acf6`. The agent ran on `global.anthropic.claude-opus-5`. The
reviewers ran on `global.anthropic.claude-opus-5` and `global.anthropic.claude-sonnet-5`, one of
each for every answer. A comparison was one pair: two investigations, without and with the skill,
and four reviews. A fast track is one investigation with the solution skill and no review. No call
failed and none had unknown usage. This is the measurement the
[6 October record](model-usage-2026-10-06.md) left open: the agent has cached the repeated start
of each request since 6 November 2026 (`docs/live-agent-comparison.md`).

Each figure is one comparison. Agent answers vary, so the same lab differs between the two events;
read a row as one sample, not as the lab's cost.

## Tokens, `us-east-1`

| Run | Agent input, uncached | Agent cache read | Agent cache write | Agent output | Reviewer input | Reviewer output |
|---|---:|---:|---:|---:|---:|---:|
| Midweek Munch | 38 | 211,460 | 41,536 | 24,129 | 68,386 | 24,687 |
| Friday Frenzy | 34 | 350,750 | 89,753 | 28,218 | 181,472 | 18,127 |
| Super Bowl Sunday | 64 | 768,325 | 94,364 | 41,391 | 167,730 | 27,386 |
| Friday Frenzy, fast track | 24 | 337,837 | 54,237 | 14,676 | 0 | 0 |
| Super Bowl Sunday, fast track | 26 | 526,343 | 78,501 | 18,798 | 0 | 0 |

## Tokens, `us-west-2`

| Run | Agent input, uncached | Agent cache read | Agent cache write | Agent output | Reviewer input | Reviewer output |
|---|---:|---:|---:|---:|---:|---:|
| Midweek Munch | 32 | 165,637 | 40,019 | 24,815 | 68,026 | 25,670 |
| Friday Frenzy | 42 | 723,516 | 155,891 | 28,405 | 320,614 | 14,631 |
| Super Bowl Sunday | 54 | 864,453 | 133,888 | 39,103 | 244,804 | 21,549 |
| Friday Frenzy, fast track | 20 | 218,079 | 47,857 | 12,763 | 0 | 0 |
| Super Bowl Sunday, fast track | 30 | 640,272 | 101,827 | 18,264 | 0 | 0 |

The agent's uncached input is a few dozen tokens a comparison: nearly all of its input is read
from the cache or written to it. The reviewers' calls read nothing from the cache; each of the two
reviewers of an answer reads the whole record of that run once.

## Prices

The list prices of the 6 October record, read from the AWS Price List API in us-east-1 on
6 November 2026, per million tokens for global cross-Region inference: Claude Opus 5 at $5.00
input and $25.00 output, and Claude Sonnet 5 at $2.00 input and $10.00 output. Cache reads are
priced at a tenth of the input price ($0.50) and cache writes at 1.25 times it ($6.25), the
ratios `docs/run-in-your-own-account.md` records. The prices were not read again on 10 November.
The report gives one total for both reviewers, so their tokens are priced half at each model's
price: $3.50 input and $17.50 output per million.

## Cost at list price, `us-east-1`

| Run | Agent | Agent at the uncached input price | Reviewers | Total |
|---|---:|---:|---:|---:|
| Midweek Munch | $0.97 | $1.87 | $0.67 | $1.64 |
| Friday Frenzy | $1.44 | $2.91 | $0.95 | $2.39 |
| Super Bowl Sunday | $2.01 | $5.35 | $1.07 | $3.08 |
| Friday Frenzy, fast track | $0.87 | $2.33 | $0.00 | $0.87 |
| Super Bowl Sunday, fast track | $1.22 | $3.49 | $0.00 | $1.22 |
| Three comparisons, one per lab | $4.42 | $10.13 | $2.69 | $7.11 |

## Cost at list price, `us-west-2`

| Run | Agent | Agent at the uncached input price | Reviewers | Total |
|---|---:|---:|---:|---:|
| Midweek Munch | $0.95 | $1.65 | $0.69 | $1.64 |
| Friday Frenzy | $2.05 | $5.11 | $1.38 | $3.42 |
| Super Bowl Sunday | $2.25 | $5.97 | $1.23 | $3.48 |
| Friday Frenzy, fast track | $0.73 | $1.65 | $0.00 | $0.73 |
| Super Bowl Sunday, fast track | $1.41 | $4.17 | $0.00 | $1.41 |
| Three comparisons, one per lab | $5.25 | $12.73 | $3.30 | $8.55 |

One comparison per lab cost $7.11 in `us-east-1` and $8.55 in `us-west-2`, against $17.90 on
6 October. Two things changed, and the cache is only one of them. Priced with no cache, today's
same tokens would have cost $12.82 and $16.03 (the agent's $10.13 and $12.73 at the uncached input
price, plus the reviewers). So the cache saved $5.71 and $7.48, which is 45% and 47% of what
these runs would otherwise have cost, and 56% and 59% of the agent's share. The other $5.08 and
$1.87 of the drop from $17.90 is token counts: in most runs the agent and the reviewers read
fewer tokens than they did in October. The agent's input, cached or not, was 253,034 and 205,688
tokens for Midweek against 600,085, 440,537 and 879,449 for Friday against 732,181, and 862,753
and 998,395 for Sunday against 1,054,338. The reviewers' input, all uncached, was 68,026 to
320,614 tokens a comparison, $0.24 to $1.12 at list price.

These are single measurements, one comparison per lab in each Region, not an estimate of what a
run costs. The same lab differed between the two events (Friday cost $2.39 in one and $3.42 in
the other) because the agent's answers, and so its tool calls and the record the reviewers read,
vary from run to run. Expect your own figures to differ.

## Source

The ten comparison reports were read on the two event hosts (`.local/live-comparisons/`) while the
events ran. The hosts end with their events, and the reports are not published. This is
hosted-event evidence for one participant per account.
