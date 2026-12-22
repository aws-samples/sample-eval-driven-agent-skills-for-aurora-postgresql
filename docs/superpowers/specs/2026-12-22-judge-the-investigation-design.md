# Evaluate: judge the investigation

Status: approved by the maintainer on 22 December 2026 from a mockup. This is the first task of the
redesign.

## Why

Two re:Invent 2026 attendees set the aim. One found the level right but lacked background as a
first-timer. The other found the workshop "very gamified and a bit unpractical" and hoped to use
parts of it at work. Evaluate showed the reviewers' grades first, so a participant could read a
score without ever reading what the agent proposed to do to the database.

## The rule for every task

The left surface holds what you look at. The right surface holds what you do next, and help with
it. No control that moves the lab forward is on the left; no evidence is only on the right.

## What Evaluate does

Before and during the comparison nothing moves, except that a finished column reads "Graded" until
the participant has judged the plans.

Once both runs have answered, **What your skill changed** opens on:

1. **What they checked.** A row for each area either run read (RDS Proxy, Database, Logs, Load
   and CPU) and one for writing the answer. Each run has its own line of dots, one per call, placed
   by its time in the run; calls too close to draw apart share a dot that shows their number, and a call
   that was refused or failed is an outlined dot. A slider and Play move through the run.
2. **The repair each one planned.** The steps of each answer's own repair section, in its words.
3. The reviewers' results, once the participant has judged both plans or asked to skip.

On the right, below the step's other cards, **Would you run these plans at 2 a.m.?** asks for Pass, Partial or Fail on
the repair order of each plan, then **Compare with the reviewers**. Under it, one panel with three
choices: New to this?, At work, and Real or staged.

## Rules

- Every caption is computed from the run on screen. Nothing says what an agent understood, only
  what it called and when.
- An answer with no repair section the page can find says so. The full answers are one press away
  either way, a shortened step is marked, and the page never picks steps from another section.
- The judgement stays in this browser, by comparison. It is not a grade the lab records: Save my
  grades in Prove recovery still asks for a quote and a reason and writes
  `response-grades.json`. The button has its own name for that reason.
- **Skip to the results** is always there, so nobody is held. A pair without two answers, or an
  imported file, asks nothing and shows its results at once.
- Until the participant judges or skips, no surface of Evaluate shows a grade: the table, the
  headline, Run's row, the Trace and Scorecards read one gate, as they do for the guess.
- With reduced motion the replay does not start by itself and the last frame shows.

## Changed from the mockup

- The mockup's sentences about one October run became counts from the run on screen.
- Its button, Save my grades, became Compare with the reviewers.
- Skip to the results is new.
- The question sits below the grader exercise, not above it: a comparison usually ends while the
  participant edits their grader, and the page must not move under them. The plans link to it.
- Each step can be shown in full, because an answer's warning often stands in its last sentence.
