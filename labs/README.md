# Labs

One folder per lab, in the order of the AgentEats week. Workshop Studio leads every step; these
folders hold what each step reads, and your own work goes to `my-work/` under the same folder
name.

| Lab | Folder | Type in commands | Your folder |
|---|---|---|---|
| Midweek Munch | [01-midweek-munch/](01-midweek-munch/README.md) | `midweek` | `my-work/01-midweek-munch/` |
| Friday Frenzy | [02-friday-frenzy/](02-friday-frenzy/README.md) | `friday` | `my-work/02-friday-frenzy/` |
| Super Bowl Sunday | [03-super-bowl-sunday/](03-super-bowl-sunday/README.md) | `sunday` | `my-work/03-super-bowl-sunday/` |

Commands take that name: `.venv/bin/python scripts/workshop.py init midweek`.

## What each folder holds

| File | What it is |
|---|---|
| `runbook.md` | The on-call runbook you turn into your authored skill sections (Midweek) or your one written step (Friday, Sunday). |
| `SKILL.scaffold.md` | The skill `init` copies to your folder. Everything but your authored part arrives written; yours holds `TODO`. |
| `lab.json` | The lab manifest: the skill's sections, the ones you write, its control tags and the recovery check files. `lint` checks your skill against it. |
| `evaluator-starter.py` | The recovery check `init` copies to your folder. It fails on purpose; Friday's and Sunday's differ from the solution by one clause. |
| `inspect.sql` | The read-only queries `psql <lab> --inspect` runs; the same rows are named shortcuts in `psql <lab>`. |
| `psqlrc` | The named read-only queries `psql <lab>` loads (the queries every lab shares are in `labs/psql-common.sql`). |
| `live-operations.md` | Every live command of the lab: what it changes, what it prints and what it refuses. |
| `behind-the-incident.md` | How the lab builds its incident, quoted from the code it runs: what Start incident applies, what each owner does, how the run proves the incident, how the repair works, how Finish proves the recovery, and tips for staging a fault like it. |
| `reference/` | The solution skill and recovery check, hidden from the Explorer. `solution <lab>` saves your `SKILL.md` and `evaluator.py` as `*.before-solution-<id>.*`, then applies the solution skill and recovery check. |
| `actions.json` | The Incident Lab's cards, in click order: each button's command, result line, reason and sourced Go deeper. Hidden from the Explorer, because some of it opens only after your own attempt. |
