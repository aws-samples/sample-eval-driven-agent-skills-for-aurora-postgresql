# Start here: AgentEats

This is the code behind AgentEats, the food-delivery app you keep running this week. Open the
Workshop Studio guide in one browser window and AgentEats in another. Give each window the full
width of your screen. Read a step in the guide, then switch to Incident Lab to do it.
You can complete all three labs in AgentEats. Code Editor is optional for the coding coach,
terminal commands or direct SQL inspection.

If you have not completed **Getting started**, return to that page to open AgentEats and sign in
to the AWS console.

Outside an event, [run AgentEats in your own account](docs/run-in-your-own-account.md) and follow
the [participant exercises](docs/workshop-exercises.md); `init <lab>` creates your `my-work/`
folder.

## The three labs

| Lab | Customer | Your files | About the lab |
|---|---|---|---|
| Midweek Munch | Maya cannot check out | `my-work/01-midweek-munch/` | [README](labs/01-midweek-munch/README.md), [learning loop](labs/01-midweek-munch/eval-loop.md) |
| Friday Frenzy | Omar times out at Red Hook Wings | `my-work/02-friday-frenzy/` | [README](labs/02-friday-frenzy/README.md), [learning loop](labs/02-friday-frenzy/eval-loop.md) |
| Super Bowl Sunday | Alex paid, but the kitchen has no ticket | `my-work/03-super-bowl-sunday/` | [README](labs/03-super-bowl-sunday/README.md), [learning loop](labs/03-super-bowl-sunday/eval-loop.md) |

Each folder holds what you write: `SKILL.md`, `grader.py`, `evaluator.py` between its
`WORKSHOP START` and `WORKSHOP END` markers, and `worksheet.md` for notes. You also write your
rubric line, your calibration labels and your answer grades in the app, which saves them there;
the app writes every other file. The Explorer hides the maintainers' folders and the solutions; that
does not make the public source a private held-out dataset.

## In this terminal

Commands run from `/workshop`. To see whether a lab has a live run:

```bash
.venv/bin/python scripts/workshop.py status midweek
```

`claude` starts the optional coding coach; the guide's **Coding coach** page explains what it
will and will not do. [Terms you'll use](docs/terms.md) names everything the guide and the app
say, and every lab follows the [shared skill-evaluation playbook](docs/skill-evaluation-playbook.md).

When a lab is done, export its testing kit from **6 Return to customer**. Its
`python3 harness.py check` runs on your own computer, without AWS.

## After the event

Save two things before the event ends. Your own work is in the testing kits, one per lab. The
workshop code is this folder, saved as `eval-skills-source.zip`: the guide's Wrap-up shows the
two steps. The event's host is removed with the event, so this archive is the copy of the code
you keep. It holds everything the labs ran:

| To | Open |
|---|---|
| Follow a lab's steps and commands | [participant exercises](docs/workshop-exercises.md) |
| Read a lab's runbook, skill scaffold and starter recovery check | `labs/<lab>/`, with its solution in `reference/` |
| Learn the method | [skill-evaluation playbook](docs/skill-evaluation-playbook.md), [skill comparison guide](docs/skill-comparison.md), [evaluation metrics](docs/evaluation-metrics.md) |
| Check your testing kits on your own computer | [testing kit playbook](docs/testing-kit-playbook.md) |
| Look up a term or a kind of evidence | [terms](docs/terms.md), [evidence and recovery checks](docs/incident-lab.md) |
| Run the labs again | [run AgentEats in your own account](docs/run-in-your-own-account.md), from **Start from the event archive** |
| Find any other document | [documentation index](docs/README.md) |

[README](README.md) describes the app and the source. This file opens once, on your first visit.
