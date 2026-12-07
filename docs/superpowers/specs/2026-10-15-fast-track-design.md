# Fast track for Friday and Sunday

Decided with the maintainer on 15 October 2026, from the clickable prototype
(claude.ai/artifact/SQUdQDkPV5uumDem4MndFW). Built on 15 October 2026 with local tests and a
fake-host browser run (`test:e2e:fasttrack`); no event has run it yet.

## Why

A participant who has done Midweek Munch has written a skill, compared the agent without and
with it, written a recovery check and made a live repair. Friday and Sunday repeat those motions
on new incidents. Fast track lets a participant who does not want to repeat them see each
incident, watch the agent investigate it and finish the repair, in well under 20 minutes per lab.

## What was decided

- **Friday and Sunday only.** Midweek has no fast track: it is where the participant writes the
  skill and compares the agent without and with it.
- **One entry point:** an outlined **Fast track** button in the lab's title row, beside How it
  works, available until Finish has run. It never takes the view's one filled action.
- **Two presses.** **Fast track** confirms what it will run, then runs the lab's remaining steps up
  to the agent's answer and opens the Trace. **Finish for me** appears when the agent answers and
  runs the rest through Finish and reconcile.
- **One live agent run, not graded.** The agent investigates the participant's live incident once,
  with the solution skill, and the Trace shows it as it works. There is no without-skill run and no
  reviewer, so no grades: that comparison is Midweek's. The maintainer chose this over a recorded
  comparison (the agent would not be on the participant's incident) and over both runs live (about
  13 to 15 minutes for Friday and 30 for Sunday).
- **What it runs:** Start traffic, Place order, Start incident (and the automatic retry of the
  order), the solution's step in `SKILL.md` and Check my skill, the one agent run, the solution
  recovery check and Submit, then each lab's repairs in order (Friday: Try terminating the payout
  job, refused by Policy, Ask the owner to checkpoint, Try order again; Sunday: Repair the consumer,
  Ask the export to end its transaction, Vacuum sessions, Try order again) and Finish and reconcile.
  It skips the rubric freeze and `grader.py`, which only grading needs. Any step already done is
  not run again, so fast track can start from wherever the participant is.
- **Stays live and real:** the incident on Aurora, the agent's run on it and the recovery receipt.
  Each file a solution replaces is saved first, as `solution` already does.
- **Says so:** Return to customer, Your week so far and the testing kit's manifest mark the lab
  fast-tracked: the skill step and recovery check were the solutions, and the agent ran once, not
  graded. A fast-tracked lab never counts as a comparison.
- **Stoppable:** the running card offers Stop fast track; the participant carries on by hand from
  the step it reached.

## Time

From the 15 October 2026 test event (one event; moderate confidence): Friday about 10 minutes
(Start traffic 1, Start incident 3, the agent's run about 4 with no reviewers, repairs and Finish 2);
Sunday about 16 to 17 (Start traffic 1, Start incident 4.5, the agent's run about 6 to 8, repairs and
Finish about 5, shorter than in the full lab because a shorter incident leaves the kitchen less to
catch up). Sunday's comparison that day took 18 minutes for both runs, so its single run needs
timing on the next event.

Measured on the 16 October 2026 event, from no run: Friday 7 min 18 s (the agent's run 179 s) and
Sunday 6 min 54 s (236 s). The sheet and guide now say about 10 minutes for each.

## Guide

On the Friday and Sunday pages, after the opening paragraph and before step 1:

```text
::alert[Select **Fast track** in the lab's title row. It runs the lab with the workshop's solutions and opens the **Trace**, where you watch the agent investigate your live incident once, with the skill; it is not graded. When the agent answers, **Finish for me** makes the repair and reconciles it. About 10 minutes. Your receipt is real, and Return to customer marks the lab fast-tracked. Midweek Munch has no fast track: it is where you write the skill and compare the agent without and with it.]{header="Short on time?" type="info"}
```

## To build

- **Backend:** a one-run mode for the live comparison route: only the with-skill arm, no reviewers,
  retained as a fast-track run (not a comparison), so the agent-calls feed and the Trace work as
  they do for a comparison's running row, and nothing that counts comparisons counts it.
- **App:** the title-row button, the confirm sheet listing only the steps still to run, a runner
  that derives its next step from the run's state and journal (so a reload resumes it) and drives
  the existing relay actions, the running card on Evaluate, Finish for me, and the fast-tracked
  marks on Return, Your week so far and the kit.
- **Tests:** unit tests for the step derivation and the marks; a fake-host browser run of Friday
  and Sunday fast-tracked to the receipt; a backend test that a one-run job never reaches a
  reviewer and never counts as a comparison; then a timed run of both labs on an event.
