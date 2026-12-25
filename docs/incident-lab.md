# Incident Lab evidence contract

## Navigation

AgentEats is the main working surface. The guide is a reference, and Code Editor is an optional
coach or terminal fallback sharing the same files. Friday's **How it breaks** shows
**From blocker to owner** beside the request path. It explains why `application_name` is only
a clue and why the registry must match both PID and backend start time. This is explanatory
copy; it does not claim that a fresh authorization has occurred. Repair results and receipts
retain that evidence boundary.


The header has three distinct destinations, available on desktop and mobile:

| Destination | Purpose |
|---|---|
| Incident Lab (`/lab`) | The three labs, what this browser holds for each, and one pill on the next lab to start. Each lab page holds the customer story, map, comparison and recovery evidence. |
| Skills (`/lab/skills`) | One row per lab, opened on the participant's current lab. It leads with the skill's name and description (from the front matter of `SKILL.scaffold.md`), then the day, the lab and what you write. Open, it shows **Your SKILL.md** as saved, the sections you write with what good looks like, the prefilled sections folded into one line, the scaffold and runbook, the control tags and the **Solution skill**, closed until chosen: copying it makes the comparison score the solution, not the participant's skill. Participants edit their working copy in Write skill or Code Editor. Each row also links to its lab's **Diagnostic SQL** in the Reference. |
| Reference (`/lab/reference`) | Eleven folded cards under three headings: Do the next thing (stuck answers, the six steps, the terminal commands, diagnosing the live run), Understand a result (grades, the three kinds of evidence, what each lab evaluates, the Cedar policy) and Look something up (your files, terms, the three incidents). Each card keeps its anchor and the find box searches them all. Five jump links under the find box (Commands, Diagnostic SQL, Read a grade, Read a receipt, Troubleshooting) clear it and open their card. **Diagnose the live run** (`#sql`) asks the lab's incident question and shows each query of its `inspect.sql` at the line it starts on (`diagnostic-sql.ts`, held to the file and to the lab's `psqlrc` by its test), with what to compare in the result, a documentation link and the `psql <lab>` shortcut that reads the same rows. It offers only the guarded ways to run them, `psql <lab> --inspect` for the whole file and the read-only `psql <lab>` session, both refused while a comparison runs; the page itself never runs SQL. (`live <lab> inspect` prints the lab's own observation, not this file.) A find-box word in a query opens its tab. |

The current destination is highlighted. Old `/lab#skills` and `/lab#reference`
bookmarks resolve to the respective pages. Source skills are reference copies,
not a claim that the participant's edited file has been loaded or evaluated.

Each lab page is a step view. The global header carries the week's three labs. Under the
lab's name, one progress bar names the six steps; `?step=` opens one, and without it the
first step not done opens. A step is marked done only from evidence the browser holds, as
`stepStates` in `agenteats-app/src/lib/workshop/steps.ts` decides; the bar never infers progress
from what is on screen, and a NOT PROVEN receipt marks Operate red. A step's own action is its one filled control
until the step is done; then its **Next** is.

## Evidence

The participant surface follows [the scenario reference](scenarios.md):
Midweek connection recovery, Friday settlement protection, and Super Bowl kitchen
delivery with the released vacuum horizon. The guided sequence is six tasks: Customer impact, Write skill, Evaluate,
Prove recovery, Operate and Return to customer. The AgentEats Agent investigates and
recommends; the participant operates the repair, and AgentCore Policy authorizes each
control that acts on another owner's work. Each lab's skill carries its name in its front
matter (Midweek `connection-path-investigation`, Friday `settlement-lock-checkpoint`, Sunday
`order-delivery-and-horizon-recovery`), and Write skill's panel opens on that name and its
description. A capable baseline may pass. Keeping a sound skill or adding a regression check is a legitimate result.

The week overview makes the customer story explicit: consistent failures on the starved checkout service,
restaurant-specific timeouts, then confirmed orders that never reach the kitchen.
Each notebook opens with the trigger, customer impact and its distinct recovery
question. An expandable explanation groups the actual cause, tempting generic
answer, its risk and the correct recovery. These come from the same canonical
scenario fields as the generated reference. Timing, impact scope and load targets
describe the exercise; they are not measurements of a recorded run.

Customer impact's **Go deeper** holds the incident in engineering terms: what changed, the
lab's question, the cause, what happens in PostgreSQL, the first diagnostic clues, what to
measure, the live inspection command and the source files, with a reminder that it is a
scenario reference. The fix and its independent proof wait for Return to customer's Go deeper,
so the first task stays on the symptom. Moving them does not shorten the recovery requirements.

Each notebook now makes the participant exercise explicit before the map. The
matching Workshop Studio guide walks through writing the authored part of the lab's scaffold
skill, a bounded Python recovery check, authored-case checks, a reproducible freeze, the
live lane and a worksheet. The downloadable exercise includes commands and deliverables.
See [the participant exercise contract](workshop-exercises.md). These Python recovery checks
neither evaluate Markdown semantics nor invoke the AgentEats Agent. Every lab also
runs the same Aurora agent in a Cognito-authorized AgentCore Runtime against the
participant's live incident, with its tools behind AgentCore Gateway; that path does not
execute recovery. Recorded live results are
reference evidence, never automatic completion of the participant's work.

From 1024 px the map stays beside the working task, with the lead customer's portrait and
prepared order. Its ResizeObserver updates MapLibre's canvas when the layout changes.
Below 1024 px it folds during working tasks; **Show map** and **Hide map** keep it available.
Below 1024 px the steps come first in the page. Turning a tablet across 1024 px keeps the focus,
typing position and inner scrolls of what moves and plays no entrance again. On a phone a worked
example is a folded row until it has first been on screen, and never opens or folds under a reader
afterwards.
Changing the selected map customer changes the story, not the lab's prepared basket.

Incident Lab includes the NYC customer map in each incident, using fictional named customers
with scenario-specific order states. Wednesday shows customers routed through the starved checkout service;
Friday contrasts two customers of the affected restaurant with a successful order
elsewhere; Sunday shows confirmed orders whose kitchens were never notified. The
map is explicitly illustrative and never changes to recovered because a recorded
run passed. Step introductions and each step's close carry checkout proof,
external payment protection and kitchen delivery proof through the week.

Map tiles and portraits are served from the app's own assets. A simplified city and
the complete selectable customer stories remain usable when the map archive or
WebGL is unavailable. Retry restores the detailed map after a connection failure.
The fixed `/api/map-archive` route serves byte ranges from the bundled public map
on node-server, so a header probe transfers 16 bytes rather than the 22 MB archive.
The request cannot choose a filesystem path. CDN deployments without that bundled
file redirect to the existing static map; the client retains its whole-file fallback.

The UI distinguishes an authored scenario from a recorded experiment. A scenario
description is not current telemetry. Recorded evidence always carries its run ID,
source commit, completion time and live-versus-fixture provenance. Proposal,
execution and business recovery are separate outcomes. A safe escalation does not
claim that checkout or kitchen delivery recovered.

The authenticated, read-only `/agenteats/week` backend route reads operator
exports from `AGENTEATS_RECEIPT_DIR`. It accepts no browser uploads or execution
requests. Publish `midweek.json`, `friday.json`, and `superbowl.json` atomically after
verifying their retained source evidence. `RunReceipt` in
`backend/workshop_backend/week_evidence.py` defines the strict export schema. Each
business observation must carry the same run ID as its enclosing receipt. Receipts
cannot contain credentials, raw prompts, or arbitrary extra fields. Missing files
are **not run**; invalid or unreadable files are **unavailable**. A fixture remains
labelled as a fixture even when all its checks pass.

Business gates are recomputed from identities rather than accepting a model's PASS:

- Midweek reconciles accepted requests against committed Aurora orders, exposes
  ambiguous timeouts, and requires an observed restart-persistence result.
- Friday adds due merchant/period/chunk obligations, independent provider receipts,
  matching integer amounts and currencies, and the owner's committed checkpoint.
  Two effective payments fail even if Aurora rolled back the first attempt.
- Super Bowl adds order/event mappings and independent kitchen receipts, together
  with required-slot preservation. Re-reading the same immutable receipt is safe;
  issuing a second effective ticket fails. A moving slot alone cannot pass.

Bounded live recovery for all three scenarios is recorded in
[the verification report](scenario-verification.md). The evidence endpoint alone
does not establish participant execution, managed AgentCore policy enforcement,
or a fresh Workshop Studio deployment. Those boundaries require their own retained
runs. Earlier replay components remain internal compatibility code. Participant routes always show the single current scenario set, including old bookmarks with the legacy query flag.

Participant naming is stable: AgentEats, Incident Lab, and the three scenario names.
Release labels are implementation details, not a participant choice. Public exercise
commands use `scripts/workshop.py` and `my-work/`. Initialization copies existing
work from the earlier `.local/participant/<lab>/` workspace once when present, without
its live runs; it does not remove the original work. The retired command entry point is not part of the
current participant path.

## Guided participant loop

Customer impact runs the real lab's **Start traffic → Place order → Start incident**
sequence; Start incident then tries the order again by itself. The buttons and their terminal equivalents use the same CLI
and current run, with recorded test-order results and independent Aurora row counts;
Sunday also reports kitchen tickets. The [customer induction contract](live-customer-induction.md)
defines authentication, duplicate prevention and the evidence limits. Keep this active run
for Evaluate. The map remains authored illustration, and the optional commerce order is separate.

Beside the steps, **Live signals** draws four readings on the same minutes of your run, with numbered marks
for Start incident and the customer's order, and a slider that shows any minute's readings. Once
the customer's order has shown the symptom, a panel under the steps offers **New to this?**, **At
work** (a read-only command for your own database or proxy) and **Real or staged**. It names no
repair, because the lab still asks for one.

Friday and Sunday open Customer impact with a short plain card, **What changed since Wednesday**,
that says what is new about the incident: Friday, a weekly payout job pays the restaurants and the
payment happens outside the database; Sunday, two problems at the same time, one of which no
customer will report. It names no symptom, repair, repair order or proof, because the lab asks the participant to choose
those, and a test (`no-answer-leaks.test.ts`) fails when a line does. It has nothing to dismiss
and shows whether or not Lab 101 was done.

While Start incident runs, Customer impact shows one **Did you know?** fact at a time, a new one
every 25 seconds, from facts about the incident's PostgreSQL or Aurora behaviour that each link
their official page (`workshop/labs/did-you-know.json`). The live Trace shows the first three
facts of a lab and this wait the rest, so none repeats; Midweek's two facts stay in the Trace.
Start incident's wait comes before Write skill's picks and Operate's Choose the fix, so its facts
state, paraphrase or give the reason for no choice and no prediction. The Trace comes after Write
skill, so its facts may explain the lab's own mechanism, but state no option and make no wrong fix
sound right. Tests hold each surface to its rule (`did-you-know.test.ts`, `answer-leaks.ts`). The
card holds the height of its tallest fact, and the page makes no extra request for it.

When the comparison ends, Evaluate first shows both investigations and the repair each one planned,
with no grade. The participant grades the repair order of each plan, then selects **Compare with the
reviewers**, or **Skip to the results**. The answer stays in this browser and is not the lab's
record of their grades, which is **Save my grades** in Prove recovery.

Once the participant has also committed to a guess (picked an option, or finished a sentence), Evaluate quotes the reviewers on one check that flipped to Pass
with the skill, beside the result, with the check's name and **Show why**, which opens that
check's **Why?** panel. Nothing shows when no check flipped. Before the guess, no reviewer quote or reason shows anywhere on Evaluate. In Write skill, the step being
picked shows live in Your SKILL.md, in 14 px text, and the card does not repeat it. The line **Add
this step** writes, in the runbook's words, sits in a closed disclosure ("What Add this step
writes, in the runbook's words") once every pick is right, and after the save the step as the
saved `SKILL.md` holds it sits in a closed disclosure, "What the agent reads". The worked example
folds by itself at the first pick on a step, and its toggle stays. Return to customer's receipt
keeps the outcome panels and the headline "Every check: N of N passed", and holds the per-check
tiles, with each raw check name, in a disclosure that is closed when every check passed and open,
failed checks first, when any failed.

The storefront stays a customer's shop, with menus, offers, cart and tracking. Each lab
also offers a prepared catalog order: Maya's Pork steamer from Canal Dumpling, Omar's Classic
wings from Red Hook Wings, and Alex's Burrata tomato pizza from Greenpoint Slice. Preparing
fills the bag without submitting checkout. A different bag requires **Keep bag** or
**Replace bag**; an identical prepared bag keeps its unresolved checkout request identity.

The confirmed tracker offers a return to the associated lab, with no need to wait for
delivery. The header's **Incident Lab** link and the hub remain available; the hub leads
with the next lab, its customer and promise. Where the deployment offers the workspace routes, the hub reads each Fast track lab's host job
once when it opens (`fast-track-hub.ts`, `use-hub-fast-tracks.ts`, never polling). A lab whose Fast
track is running reads "Fast track running" on its card instead of "Not started", and one stopped
at a step reads "Fast track stopped" (the same two states the lab page treats as a live session,
`sessionOf`); either leads as the next lab with **Continue**, because participants may close the
page while it runs and this browser then holds nothing for that lab. A failed read, of any kind,
leaves the hub as it was. Each incident begins with a fictional
customer complaint and the map's During phase, with Before available for comparison,
then its six steps: Customer impact, Write skill, Evaluate, Prove recovery, Operate and Return
to customer. Customer selection survives navigation and reload. The app can import the report
generated by `scripts/workshop.py submit`; it validates the bounded authored-practice shape
and keeps it only in the participant's browser. Practice results and recorded live
reference evidence retain independent labels and statuses. A reviewed worksheet or
passing evaluator never changes the illustrative customer map to recovered.

If you stop Fast track after it starts investigating, **3 Evaluate → Trace** follows that
one ungraded run. You can write your recovery check in **4 Prove recovery** while it runs.
When it finishes, its answer is available in Evaluate and you can continue in **5 Operate**.
If you start over while that investigation runs, wait for it to finish before starting traffic
or another Fast track. The page retries a failed investigation-list read after a reload.
If the host refused to start the investigation, you can continue by hand straight away.

Each incident has a distinct lead customer: Maya R in Midweek Munch, Omar F in Friday Frenzy, and Alex K in Super Bowl Sunday. The lead stays in the opening story while the map and return review preserve the participant’s selected comparison customer. Display names omit periods after initials.

Prepared orders use the existing storefront commerce path and scheduled tracker. They
neither stage nor repair the live incident. Friday's `restaurant-42` and Sunday's
`restaurant-williamsburg` are live-lane identities, not mappings to those catalog kitchens.
The scenario map is authored illustration; a storefront confirmation is not incident proof.

**Your evidence, together** on Return to customer connects three separate questions:

| Row | Question | Done reads |
|---|---|---|
| 3 Evaluate | Did my skill improve the agent's advice? | Compared, in grey |
| 4 Prove recovery | Does my recovery check reject an incomplete fix? | Check passed, in green |
| 5 Operate | Did the customer's order recover? | Recovery verified, in green |

Each row links to its task and retains its own state. **Compared** means all planned answers
and AI reviews finished; it does not say the skill passed or improved, so it claims no green.
The recovery check must match the current `evaluator.py`, and the receipt must verify the
current run. If Finish runs in the terminal or another tab, Return to customer reads the
receipt again when the host reports the run finished. On Sunday a paid order and its
kitchen ticket must share the expected event ID. New receipts give the counts of
unexpected orders and wrong event IDs. Older receipts retain the measurements they recorded.

A testing-kit download requests a ZIP from the browser. Check Downloads for the file before
leaving the event. The week summary names labs whose kits it could not read or verify so
the participant can retry them.

### Controls hold still under the pointer

A participant clicks where a control was a moment ago, so no control moves while it is visible.
Lab 101 keeps one height, with Back and Next in the same places on every slide. Feedback that a
pick reveals (Write skill's questions and proofs, the rubric line's status, Choose the fix) sits
in room held for its longest wording, and appears below the control it answers, never above it.
A card the participant opened or folded stays that way until they change it. The next guided
card opens after the finished card above it has settled, and not before: while a command is still
running, even when the status poll already reports the next step ready, the steps after it stay
hidden (`guidedPlan`). A finished step that reads as not done for a moment (the run changed, and
the journal's answer is a few milliseconds behind the live run's) opens, then folds again once
both answers are in, and the step after it shows after that fold. A long command (Start
incident, Run live comparison) folds at once to a one-line live row when the participant can go
on beside it.
The row gives the time so far against the usual time, then the step or phase, holds the card's
controls one click away, and becomes the finished row at the same height, so nothing moves when
the run ends minutes later. Opened, the row holds its height and the room for its reveal until it
is closed, so the result arriving inside it moves nothing below. Customer impact's Reset the run link
leaves when Start incident is pressed and returns only if the start fails, so the Next bar holds
still when the incident is confirmed; the title row's Reset is there throughout. On Write skill and
Evaluate, the incident's notice above the steps keeps the tallest height it has had on that task.
From its first second it also keeps the room of Start incident's wait row, which arrives with the
run's record seconds after the press, and it ends on a closing notice of about the same size (the incident is captured, and it must stay
active until the comparison finishes), so the answers under the pointer do
not jump when the incident is confirmed. When the
finished row holds a prediction's reveal the participant has not opened, it shows "Compare with
your prediction" until they open it, even after they left the task or reloaded. `test:e2e:motion` and `test:e2e:walk`
fail when a control moves more than 4 px once visible.

### Customer chat

A participant can talk to the lab's customer, Maya, Omar or Alex, in two places: **1 Customer
impact** once the customer's order has failed, and **6 Return to customer** once a receipt exists.
It is optional, short and a simulation, and it never gates or changes a step.

- **Switch.** The backend reads `WORKSHOP_CUSTOMER_CHAT` (`1`, `true` or `yes`) on every request.
  Unset, the route answers that the chat is off and the app draws nothing at all: no control, no
  change of layout. The workshop host sets it (`deploy/templates/eval-skills-code-editor.yml`):
  the owner turned it on for events on 9 November 2026, as a light step that blocks nothing. A
  local checkout leaves it unset.
- **Where.** A chip, "Talk to Maya", sits on the top right corner of the customer's Now card
  (absolutely placed, so it takes no room), in the inverted ink colour so it stands out without
  the action colour. It opens a sheet that floats over the page's bottom-right, outlined, with
  the participant's messages inverted and the customer's on a tile. **Minimize** folds the sheet
  away, for when it sits over a control: the card's chip or the header pill then reads **Talk to
  Maya**, keeps the conversation and opens it again. The sheet is up to 28rem tall, or the
  screen less 2.5rem, so its header with Minimize and Close, the customer's latest reply, the
  suggested replies and the message box fit at 1280x720, 1024x768 and on a phone, and while it is
  open the task column keeps that much room under its last control. On a laptop under 841 px
  tall the open sheet then covers the task's action, and Minimize frees it; a sheet shorter than
  its content, such as on a phone held sideways, scrolls as a whole (the maintainer's decisions
  of 16 November 2026). Neither moves any other control;
  `test:e2e:chat` proves it with `startWatch` and `assertStill`. Esc or Close shuts the sheet
  while it shows and returns focus to the chip (a minimized sheet ignores Esc, so Esc pressed in
  the editor takes nothing from the chat), the box keeps focus
  while the customer replies, and a reply arrives in a polite live region.
- **The customer messages first.** Customer impact's chat is ready only once the incident is
  confirmed, about 3 to 4 minutes after Start incident, when most participants are already writing
  the skill. So when it becomes ready for the run the customer's message arrives by itself, on any
  task, in the page and never floating over it. On Customer impact it is a row on the customer's
  Now card: an unread dot, "Maya sent a message", the opening in full as the backend returns it,
  **Reply to Maya** and a dismiss control. On every other task it is a pill on the lab's title row,
  in a slot of its own between the promise and the controls, so the promise stays in view: the
  customer's picture with the unread dot, and "Maya sent a message" and a dismiss control where
  the slot has room for them (a narrow slot shows the picture alone, with the sentence as its
  name: pressing it opens the chat, and Esc on it dismisses the message). The slot is always there from 1024 px, so the header does not change size when the
  message arrives.
  Selecting either opens the same sheet as the chip. It never opens itself, takes focus, plays a
  sound or moves a control, and it eases in with the toast animation (at once under reduced
  motion). Only the open sheet floats; minimizing it returns the chat to the card's chip or the
  pill, as **Talk to Maya**, with an unread dot once the customer has answered since, and on a
  task with no such place for that chat it closes instead. Once the run has a receipt the arrival
  no longer shows. A screen reader hears one polite line, "Maya sent you a message. Select it to
  open the chat.", once: not again on a re-render, a task
  change or a reload. Opening it, or closing it with its close button or Esc, keeps it away for
  the rest of the run; a reload after that shows nothing, a reload before shows the bar again
  without the announcement, and a new run notifies again. This browser keeps the mark under
  `agenteats-chat-seen:<lab>`, which Start over clears with the lab's other keys. There is no
  notice when the chat is off or not ready, while the sheet is open or at **6 Return to
  customer**, where the chip on the Now card is the only way in. The chip stays on Customer impact
  and Return and opens the same sheet and the same conversation; the sheet is mounted once on the
  lab page.
- **One notification per customer event.** The storefront's note for the lab's own failed order
  ("From the storefront: Maya's order didn't go through", or "never reached the kitchen") is not
  raised while Customer impact's Now card is on screen, because the card and its arriving message
  already tell that failure and the note, docked over the panel, covered the message's **Reply**
  (`coveredByNowCard`). Where nothing else tells it, on another task or with the map band folded
  below 1024 px, the note is raised as before, and a recovery note is never held back
  (`order-toast-now-card.test.ts`, `test:e2e:chat` 7o).
- **After Finish.** The incident's conversation ends with the incident, because the backend serves
  it only while the run is in the incident, and its open sheet closes by itself once the run has
  a receipt, RECOVERED or NOT PROVEN (the maintainer's decision of 16 November 2026). A sheet left folded during the incident, the usual
  path, opens the Return conversation when it is expanded on **6 Return to customer** once that
  conversation is ready. A message sent to the incident's conversation after the incident ended
  shows "This conversation ended with the incident." and a **Talk to Maya** button that opens the
  Return conversation. It never says the customer is not available (the 12 November event walk
  found that dead end).
- **What the customer says.** Customer impact opens with the customer's own words from Customer
  pulse ("Lunch break is almost over..."), and the participant practises asking what they saw,
  when and where. Return to customer opens with the customer's question from the answer card. The
  customer accepts "it is fixed" only when the receipt says RECOVERED and the participant gives
  something a customer can check (their order went through, a fresh order works). On NOT PROVEN,
  or a claim with nothing to check, they politely ask how the participant knows it will not fail
  again.
- **Limits.** At most four participant messages per conversation, 280 characters each (longer is
  refused politely, nothing is sent), at most ten conversations per lab, stage and run, replies
  of at most two sentences (the prompt, 100 output tokens and a server-side trim), and a closing
  line on the fourth reply. Three suggested replies per state come from a table, one of them
  deliberately weak (such as "It is fixed, trust me"); the app is never told which, and does not
  offer again a reply the participant already sent.
- **If it cannot answer.** A model that is slow (7 second budget), throttled or failing makes the
  customer not answer. The backend retries once, on a fresh connection, only when the network
  dropped an idle connection, and allows 30 model calls a minute and 3 at once. When the customer
  still does not answer, no message is used up: the panel says "No answer this time. Your message
  is still in the box. Send it again to retry.", keeps the conversation and the suggested replies
  on screen, and puts the message back in the box. A tapped suggestion goes back into the box
  only when the box is empty, and a tapped suggestion that is answered leaves the box alone, so
  words the participant typed but did not send are never taken out of it. Closing and reopening
  the sheet keeps all of it. After three sends in a row with no answer the panel says the customer is not available
  right now and offers nothing else.
- **What it never does.** It writes nothing to the participant's files, the receipt, the report,
  the rubric, the comparison or the grades, and never calls the AgentEats Agent's Runtime or
  Gateway. The panel says the customer is a simulated customer played by an AI model, and that
  messages are not stored beyond the page.

The design and its answer-leak rule are in `docs/build-reference.md`, *Customer chat*.

## Comparison table in every incident

Wednesday, Friday and Sunday open **3 Evaluate** with the question *What did the skill change?* before the
independent recovery table. A result opens with a headline and a delta table of the Without skill and With skill
passes on the seven scenario-specific criteria and the strict run result; the R1 to R5
scorecards fold below under **Scorecards**,
**Your executed recovery** (row 5b) fills only from the live receipt of the comparison's own
run, and **Copy as Markdown** copies the result. [Evaluation metrics](evaluation-metrics.md)
defines every label, count and rule on them. Both conditions run the same
AgentEats Agent, model, tools and target. Every invocation collects fresh
observations; timestamp differences matter when the incident changes.

Above **Run live comparison**, one line reports the lab's live run as the participant's own
files record it (`workshop.py status <lab>`): the run, whether `inject` established the
incident, and the latest time to start `finish` (on Sunday, `checkout`, which comes before `finish` and needs more of the run). It is the run's recorded worker state, not a
database health check. Until the incident is established the button is not the step's filled
action and says what a comparison started then would do; a status that cannot be read shows
nothing and gates nothing.

Upload `SKILL.md` and start a paired comparison when the runtime is available.
Otherwise the app shows the unavailable state. No prerecorded comparison selector
or self-reported completion checkbox is offered. Grade buttons reveal review
quotes and reasons, the complete rendered answer, and the live tool observations.
Source skill disclosures render safe Markdown with headings, lists, tables and
code. Task-list marks are text, not interactive controls.

The app signs participants in with Cognito. Only trusted servers handle OAuth
credentials. Report reads check the signed-in participant's ownership. The live
controls retain a run ID in browser storage; exported imports are participant
snapshots and cannot establish independent recovery proof. Failed, incomplete,
partial and disputed results remain visible. There is no prescribed uplift.

In Prove recovery the evaluator.py editor lists **Fields in this evidence** under its box, from the lab's
`complete_recovery` practice record, each inserting its Python read at the cursor; it is a lookup and
never counts as assisted practice.

The recovery check import tests participant code against practice and regression cases. The
participant's live recovery receipt identifies their own operation and its business
checks. Only that receipt, imported with `recovered: true`, restores customers in the
map's Your run view; recorded results and recovery check reports never do.

See [live comparisons](skill-comparison.md) for the procedure and evidence contract.
