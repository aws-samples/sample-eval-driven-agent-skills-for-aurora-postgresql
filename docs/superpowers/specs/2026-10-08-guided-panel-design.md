# Guided panel: one step at a time

Status: direction agreed 7 October 2026 from a first event run; not yet built. A clickable
prototype comes before the plan (see the maintainer's rule: prototype before a UI spec).

## Problem

A participant who ran Midweek on a fresh event stack lost the 45-minute live run to steps they
could not find or understand:

- Every action of a task is a card on one scrolling panel, 32 cards in the lab, each with its
  own Why, Behind the scenes and Go deeper.
- Hidden prerequisites sit far from the button they block: the frozen rubric (Write skill),
  the incident capture (Customer impact) and the diagnosis box.
- "Use my SKILL.md" loads automatically, so the button looks dead.
- While the comparison runs the panel shows only "Comparison running…", with no phase, no
  estimate and no sign that the live run expires (4 minutes left at the time).
- How it breaks says "Via service B", which means nothing to a newcomer.
- Lab hints is a second popover with competing questions.

## Decisions

1. **One step at a time.** The panel shows the current action, large, with its one-sentence
   Why. Finished actions fold to one result line above it. Later actions are hidden.
2. **Fewer actions.** About 14 visible actions for Midweek instead of 32:
   - Customer impact: one "Start the incident" action that starts traffic, places the order,
     starts the incident, tries an order and captures it, then reports one result line.
   - Write skill: write the two sections, paste the expectations, "Check and freeze".
   - Evaluate: "Run the comparison" (diagnosis optional); grader work under "Optional".
   - Prove recovery: write the check, "Check and submit", "Grade the answers"; the solution
     under "Stuck?".
   - Operate: "Fix both services" (configure and recycle), "Restart and verify", "Finish".
   - Return: "Answer Maya", "Download testing kit"; Reset and Finish under "Done".
3. **One Behind the scenes and one Go deeper per task**, not per card.
4. **Forms stay empty.** The lab guide carries the copy-and-paste text, in a copy box at the
   step that needs it. Expected behavior has one box, "I reviewed the operating requirements"
   (built: `586fccce`), with the list folded under it.
5. **Blocked buttons say what to do and link to it.** A satisfied button says so
   ("Using your SKILL.md ✓").
6. **A running comparison shows progress.** A bar with the phase ("Without skill",
   "With skill", "Reviewers"), an estimate from the lab's measured durations, the run's
   expiry beside it, and a warning when the expiry is closer than the comparison's typical
   length.
7. **No staring at a screen.** While the comparison runs the panel shows a live trace of the
   agent's tool calls (the data `watch` reads) and a short list of things to do meanwhile:
   write the recovery check, label four examples, check the grader. These move out of Evaluate's
   own list and become the "While you wait" step.
8. **Lab hints become one "Stuck?" line** in the step, with the single most useful question
   and a link to the guide. The popover goes.
9. **Plain How it breaks.** A sentence instead of "Via service B": for example "Service B
   waited two seconds for a database connection and gave up", with a one-line "what this
   means". Technical names stay in the full view.
10. **How it breaks opens in its full view and animates once.** The marks on each hop show at
    once from the participant's latest test order; the motion plays one time when the view
    opens, then stops. A Play button replays it, labelled "Animation is an illustration".
    No looping. Reduced motion shows every state without the animation, as now.
11. **The Incident Lab is the guide.** A participant should not need the lab guide while the
    lab is open. Every step that asks for text shows it in the panel with a Copy button (for a
    whole file, not a block between markers, so indentation cannot go wrong). Every error from
    a check names the failing case in plain words and the one next click.
12. **A fallback after a failure.** When Check my skill or Check my recovery check fails
    twice, the panel offers "Use the solution for this file". It runs
    `solution <lab> --only <file>` (built: `54260e50`), keeps the participant's copy, and says
    so. The solution stays hidden until a check has failed, and the offer needs a confirmation.
13. **Open <file> opens that file.** First run: every Open button linked to `/code-editor`
    with no file, so the editor reopened whichever file was last open. A `payload=openFile`
    parameter was tried once against the event's Code Editor and did not visibly open the file
    (unverified); until a file link is proven, the button copies the path and the step says
    "press Cmd+P and paste".

14. **The current action is the one filled orange button, on its own card.** Every card whose
    turn it is (Start traffic, Place order, Start incident, Try the reserved case, Finish and
    reconcile) is filled orange. A finished card goes grey with its result line. A later card is
    not shown. First run: those cards were outlined, so the participant could not tell which
    button to press.
15. **Confirmations match the design.** The hard-to-undo confirmation (Start incident, Finish
    and reconcile, Reset) is a solid raised card in the panel's own surface colour with an orange
    primary button and a plain Cancel. The first run's translucent mustard box is removed.
16. **No waiting at the start.** The 3 to 4 minute incident start (60 s healthy traffic, service
    relaunch, up to 240 s for pinning evidence) must never leave the participant looking at a
    spinner. Start the incident on the first click, move straight to Write skill, and show a
    small status chip ("Incident starting, ready in about 3 min") that turns green when it is
    verified; capture runs by itself at that moment. Open decision: whether the 60 s healthy
    baseline can shrink, which needs a measurement.
17. **The map belongs to Customer impact and Return to customer only.** Every other task gets
    its own left panel, like How it breaks in Evaluate: Write skill shows the shape of a skill
    and of one step; Prove recovery shows the evidence a recovery check reads; Operate shows
    How it breaks as live data. The map returns at Return to customer.
18. **Animate illustrations once; live data updates by itself.** An illustration plays once
    with a Play button (item 10). A panel fed by the live run (How it breaks during Operate)
    updates as the data changes, with no replay control.
19. **Name the services in words.** "Via service A" and "service B" become what each does
    ("the first checkout service", with the lab's real service name in the detail line only).
20. **Every wait shows progress.** Finish and reconcile, Start incident and the comparison all
    show the phases they pass through ("Draining services", "Reconciling orders",
    "Writing your receipt") with the step in progress marked, and something to read or do
    underneath.

21. **The eval loop is a labelled optional path.** Test your grader and Record a release
    decision sit under one "Go further" fold after Return to customer. The lab finishes at
    Return to customer, and Finish never points back at an earlier task ("Next: Evaluate" did).
22. **Say what a decision is.** If the workshop expects every participant to record one, the
    panel says so before the lab starts and the loop shrinks to one screen (grade, reserved
    case, decision). Otherwise it stays optional and out of the main path.
23. **Name the run a comparison belongs to.** After a second run the Return screen said
    "Your agent comparison is still incomplete" although the comparison had finished, because it
    belonged to the earlier, expired run. The panel should say "The comparison was for an earlier
    run" and offer Reopen.
24. **Sessions expire silently.** After about an hour the loaders answered "Sign in to load
    your files" and How it breaks said it was unavailable. The panel must say "Your session
    ended. Sign in again" with one button, not a per-card warning.

25. **A step fits one screen.** First run: every step needed scrolling, and the active card
    often sat below the fold. At 1280 by 720 each step shows its header, the current card and
    its result without a scroll; finished cards fold to one line, folds hold the rest, and the
    stepper and the Do next bar never scroll away. Verified at 1280 by 720 and at phone width
    in the browser suites.

26. **Teach why the agent misses.** The comparison reveal says what the skill added, from the two
    answers of the first event run (one pair, one model, not a statistical claim). Both answers
    found the same evidence: the proxy pool 100% pinned, a client `SET statement_timeout` about
    once per checkout, Aurora nearly idle. They differed in what they knew to do about it:
    - PostgreSQL and RDS Proxy facts: the answer without the skill proposed
      `EXCLUDE_VARIABLE_SETS`, which is MySQL-only; RDS Proxy has no pinning filter for
      PostgreSQL, so the redundant `SET` has to leave the application.
    - Procedure and ownership: persist a new generation, collect every acknowledgement, then
      retire connections; the owner executes. The answer without the skill raised the proxy
      allowance first and treated the `SET` as a later follow-up.
    - Proof standard: exact order-ID reconciliation and a restart on a new process, not
      pinned-connection graphs.
    Neither answer lacked investigation skill; the gap is operating knowledge.
27. **Every action carries one PostgreSQL line.** Next to each action's Why, one sentence of the
    engine behaviour behind it (for example: "In PostgreSQL a client SET changes the session, so
    RDS Proxy must pin that connection to its client; pinned connections cannot be shared").
    One line per action, in the step's own words, never a second fold.

28. **A side-by-side "What your skill changed" table for the participant's own comparison.**
    Rows are the lab's rubric checks. Each row shows the participant's Without skill and With
    skill grade (the reviewers' agreed grade, "Reviewers disagree" when they split) and one line
    of what the check teaches, which is authored per lab, never generated from a run. The
    reviewers' validated quotes open from each grade, as in the scorecards. It is a read step
    after the comparison ("See what your skill changed"), with the line "One comparison of one
    incident; more runs are needed before you rely on it". Built from data the comparison
    report already holds; no new backend call.

29. **Say why a participant writes each file.** One sentence in the action's Why, in plain words:
    SKILL.md is the agent's procedure (without it the agent improvises); the expectations and
    rubric line are your definition of a good answer, written before you see the agent's and
    frozen so you cannot grade to fit it; evaluator.py is your definition of recovered as code,
    run on the live repair at Finish, so it must reject a fix that only looks done; grader.py
    tests the reviewers' yardstick so you know whether to trust their grades.

30. **"While you wait" says what each thing is.** First run: the wait list said "write your
    recovery check", which meant nothing to a newcomer. Each item now says what it is in a
    sentence with an example ("30 orders accepted but 29 saved is not recovered"), what it is
    for, and that the run keeps going.
31. **Friday and Sunday follow the same panel**, after Midweek is built and run once on a real
    event: one step at a time, the same learning mechanics (predictions at the lab's surprises,
    choose the fix with the tempting wrong answer, the what-your-skill-changed table), a
    PostgreSQL line per action, and a reason per authored file. Their tempting wrong answers are
    terminating the payout job (Friday) and dropping the slot or vacuuming first (Sunday).

32. **The Write skill panel is generated from the real scaffold.** It shows the participant's
    own `SKILL.md` sections exactly as Code Editor does, prompt comments and TODO included, read
    from the file, never copied by hand. Friday and Sunday show only the one step that is theirs
    to write beside the prefilled ones.
33. **"Just observe", not "just watch".** The wait list's third option says "Just observe".

34. **The wait list is clickable.** While the comparison runs, "Write your recovery check"
    (filled orange, the default), "Read what a skill step looks like" and "Just observe" are
    buttons, headed "Start here", not "Pick one". The first opens Prove recovery's first action
    over the running comparison with the file path to copy, and a "comparison running" chip
    stays in view. Writing the check is local and opens no database session. **Check and
    submit** stays disabled until the comparison ends; whether it contends for the lab's
    command lock is untested and must be tried on localhost.
35. **The colours are annotation.** The panel's four step colours (tag, owner, what finishes
    first, what is never done) are not in the real `SKILL.md`; the legend says "colours are
    only in this panel".

36. **A finished step stays open, then folds.** After a click the card keeps its result on
    screen for about 1.2 seconds (2.6 when it reveals a Predict first answer or a fix's outcome,
    which folds away with it), folds in about 0.2 seconds on an ease-out curve, and the next card
    eases in as the fold begins (measured locally on 23 October 2026, after the maintainer found
    the fold slow: folding at 1.4 s, one-line row at 1.5 s, next card fully shown at 1.6 s; before,
    with a 2.6-second hold and a slow-starting curve, 2.8, 3.3 and 3.3 s). A reopened finished row shows its result alone, with no disabled button or reason.
37. **Confirmations are premium.** The Reset, Start incident and Finish confirmations are a raised
    surface in the page's own colours with generous padding, an orange confirm in the guided view
    and a quiet Cancel. The mustard translucent panel is gone.
38. **The map shows the day's own customer.** In the guided view Midweek shows Maya, Friday
    Omar and Sunday Alex, alone, in the pins, strip and status line, so it is clear whose day it
    is. The story card is compact (three lines) and the camera keeps a 40 px margin above it.
39. **No dividers in the guided view.** Sections are separated by space and surface colour, not
    grey rules.


## Open decisions for the maintainer

- Start the 45-minute worker clock at Start incident instead of Start traffic? It changes the
  lane lifetime logic.
- Whether the comparison pair count (1, 3, 5) stays visible.
- Midweek's 35-minute budget cannot include the full eval loop for a first-time participant;
  decide whether it stays optional (items 21 and 22).
- Whether the `solution` fallback may be a button. AGENTS.md keeps `solution` a terminal
  command so no answer is one click away; item 12 relaxes that after two failed checks.
- How much of the trace a participant sees before the comparison finishes, since the trace
  must not reveal the agent's answer.

## Evidence this rests on

One development-stack run through the buttons on 8 October 2026 (UTC), one participant.
The comparison (7 of 7 with the skill, 2 of 7 without, one pair) and the recovery (run
`midweek-20261008T011326Z-368cf519`, RECOVERED, 30,957 of 30,957 accepted orders committed, 0
missing, 0 ambiguous, 0 unexpected, restarted at generation 2 on a new process) came from two
different live runs, because the first run expired before the comparison finished.
Not an event, not a timed human rehearsal.
