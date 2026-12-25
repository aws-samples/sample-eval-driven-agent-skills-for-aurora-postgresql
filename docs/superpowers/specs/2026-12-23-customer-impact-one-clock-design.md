# Customer impact: four signals on one clock

Status: approved by the maintainer from a mockup on 22 December 2026, and to build on 23 December.
The second screen of the redesign, after
[Evaluate](2026-12-22-judge-the-investigation-design.md), on the same rule: the left surface holds
what you look at, the right one what you do next.

## Why

Customer impact drew its four live signals as four cards. At 1440 by 900 two of them fell below the
first screen, and no card said when anything happened, so the comparison the page asks for ("over
the same minutes") could not be made by eye. The right side was empty once the incident was live.
Two re:Invent 2026 attendees had asked for more background and for parts to use at work.

## What it does

- **Live signals** is one row for each signal, its line on the same 15 minutes as the others, its
  number at the end. All four numbers and lines fit the first screen at 1440 by 900 once the
  customer's message is answered or dismissed; while it shows, about two do.
- Numbered marks show what this run recorded: Start incident, the customer's own order showing the
  symptom and, on Midweek, the recycle. The numbers are named with their times over the rows.
- A slider shows any minute: each row then reads that minute's number, or "No reading". **Replay**
  moves through the window in seven seconds.
- Once the customer's order has shown the symptom, the right side offers one panel with three
  topics: **New to this?**, **At work**, which holds a read-only command for the participant's own
  systems, and **Real or staged**.
- **Now** and **Your goal** keep their words and take less height.

Operate shows the same rows under How it breaks.

## Rules

- A reading is drawn at its own minute. The sources are read up to 30 seconds apart, so each row is
  placed by its own `latest_at`, never by its index.
- Sunday's dead tuples are counts the run recorded, not minutes. That row says so, takes no marks
  and does not follow the slider.
- For up to five minutes after the customer's order fails, while CloudWatch has not sent the
  readings for that minute, the page says that some are still on their way and how late they can be
  (`arrivingLine`). It does not ask for a comparison it has no readings for.
- A mark needs a time the run recorded. Without one there is no mark. A start that was refused
  changed nothing, so it is not marked, and an advanced track's own incident is.
- While a minute is chosen the readings it was chosen from stay, so the 30-second reads cannot turn
  it into another minute. **Now** goes back to the live readings.
- The page names the minute and what was recorded in it. It does not say what caused what.
- The help explains the mechanism, so it waits for the symptom, after Predict first. It names no
  repair, repair order or option still ahead: `step-help.test.ts` holds it to `answer-leaks.ts`.
- The rows hold still when the first mark arrives, and the help follows the step's last control, so
  neither moves what the participant is using.

## Redrawn on 25 December 2026

The first event that ran it showed what the fake host could not: a young run's few readings sat as
scraps in a 15-minute track, one reading alone was a dot, and late rows ended at different places
with nothing to say why. The owner approved a redraw from a mockup made with that run's readings:

- The clock covers the run, 5 to 15 minutes, with its first and last time under the rows.
- A reading is a step as wide as its minute. Minutes that can still arrive are striped, and the
  page says so ("The striped minutes are still on their way").
- Each mark is one line through every row that is by the minute. Sunday's counts are separate bars,
  with no marks.
- Each row's sentence sits under its name, so the readings are taller.

- The page stops saying readings are on their way once the order's minute is no longer striped, four
  minutes on. A pinned row is not striped while nothing is pinned, because nothing is on its way.

The points above that name 15 or five minutes describe the first version.

## Changed from the mockup

- Its headline "You found the cause: pinned sessions" is not true in the first task, and its advice
  to move the `SET` to the proxy's initialization query is the answer to Operate's Choose the fix.
  The page keeps the observed heading, and the help stops at what to look for.
- Its command read `Maximum` over the proxy's name alone. The lab's own evidence shows that this is
  another series, so the command uses the dimensions and the Sum that `:pins`, the agent and Live
  signals use.
- It drew one lab with example readings. The page draws all three from the participant's run.
- It played once by itself. CloudWatch delivers the proxy's readings one to three minutes late, so
  at that moment there is little to play; Replay waits to be asked.
- Its smooth climb is not what an event shows. On the 30 October, 8 November and 26 November events
  pinned sessions read 394 or nothing: a blank, then a step. The local fake host still climbs
  smoothly. No capture exists of the first minutes after the order fails, so what participants see
  there has been tried only with event-shaped readings.
- Your goal stays, because the tour, the chat and the guide point at it.
