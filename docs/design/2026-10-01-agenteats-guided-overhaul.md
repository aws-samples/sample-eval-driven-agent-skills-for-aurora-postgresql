# AgentEats guided app overhaul

Approved direction, 1 October 2026: keep the full storefront and use the guided
lab's top progression, customer portraits and NYC map with the existing Apple-style
system typography. Food selection is optional: each lab offers a prepared order.

## Participant path

Customer impact -> Write skill -> Evaluate -> Prove recovery -> Operate -> Return
to customer. All six task panels retain their mounted state so comparisons can
continue while the participant writes a gate. Step completion still comes from
the existing evidence rules, not navigation or a new UI state machine.

- The desktop map remains visible through the working tasks. On smaller screens
  it folds during those tasks, and the participant can always show or hide it.
- The lab's lead customer and real order controls live in Customer impact, keeping
  the map's original full height. Selecting a map persona changes the authored story.
- Each editor task has one set of instructions, the exact file path and commands,
  the existing workspace loader, and an import fallback. Hints are optional.
- The finish view puts agent comparison, recovery-gate checks and live recovery
  beside their distinct questions and statuses. None substitutes for another.
- The full storefront, menu, cart, offers and tracker remain available.

## Prepared orders

| Lab | Lead | Catalog item | Catalog kitchen |
|---|---|---|---|
| Midweek Munch | Maya R | Pork steamer | Canal Dumpling |
| Friday Frenzy | Omar F | Classic wings | Red Hook Wings |
| Super Bowl Sunday | Alex K | Burrata tomato pizza | Greenpoint Slice |

Preparing an order fills a real catalog-backed cart; it never submits checkout.
A different existing bag requires a Keep bag / Replace bag choice. An identical
prepared bag preserves any unresolved checkout request identity. Existing
backend-confirmed orders remain available. Per-tab lab context supports returning
to the right exercise, but is never recovery evidence.

## Evidence boundary

Storefront checkout uses its existing commerce path and scheduled tracker. It is
a customer orientation and healthy reference, separate from the live incident
lanes. The map is an authored scenario. The Friday lane's `restaurant-42` and the
Sunday lane's `restaurant-williamsburg` are not catalog kitchen mappings.

Participants run the supported controls in Code Editor. A real comparison must
match the current incident run; gate regression must match the current evaluator;
live recovery must be established by an independently checked receipt confirmed
as the current run's. Missing, failed, stale and unconfirmed evidence stays visible.

## Real induction and customer attempts

Customer impact now runs **Start traffic → Place order → Start incident → Try
order again** through the existing `workshop.py live` CLI. Buttons expose their
terminal commands; Engineering view names the actual lane and CLI source files.
Storefront bags move under an optional **Explore the storefront separately** fold.
The main path no longer asks participants to review an ambiguous prepared order.

The backend's closed customer endpoint accepts only start, inject and checkout,
requires the same verified Cognito isolated-host boundary as workspace loaders,
and preserves every CLI host/account/resource/lifetime check. Durable UUID
records prevent replay after HTTP loss or restart; an expected-run guard executes
inside the existing CLI lock. A process-wide app command lease serializes the
three labs. The backend suppresses command output and projects only sanitized,
run-bound probe observations. Incomplete commands retain an unknown/refused result.

Customer results distinguish an ERROR with zero committed rows from Sunday's
COMMITTED row with zero kitchen tickets. Before/after induction labels are saved
with new probes; older probes keep an unknown phase. No customer result marks full
recovery. Evaluate inspects the same active run rather than asking for a restart.
The 45-minute lifetime now begins earlier in the visible journey, so the revised
sequence still needs a timed participant rehearsal.

Local implementation checks and preview captures are retained in
`.local/test-captures/2026-10-01-customer-induction/`. They prove contracts and UI
states only. This change has not yet executed the app buttons against live Aurora
or reached CloudFront; the hosted acceptance check remains separate.

The takeaway is one reusable practice: turn a runbook into a tested agent skill
and a recovery check that rejects incomplete repairs, then prove the customer
outcome with independent evidence.

## Validation boundary

Type, lint, 470 app/workshop tests, 52 platform tests and the production build
passed. A source review found two issues, both corrected: navigation for an
identical generic checkout retry, and an acceptance-test assertion that treated
an unconfirmed imported receipt as current recovery. The local guide command
rehearsal passed for all three labs. These checks cover source behavior.
At that initial review, browser access was denied by the desktop integration despite
the shown site permission. Source checks did not establish rendered desktop/mobile quality,
browser acceptance, hosted deployment, or a timed human rehearsal. Workshop Studio
source bundle, asset sync and publication remain separate release steps.

## Map and perspective refinement, 1 October 2026

Use the Incident Lab hub as the workshop entry, then visit the storefront for the
customer reference. `/` remains the storefront. The lab frame expands to 1600 px
with 32 px desktop gutters and a 48% map column. The prepared order moves into the
Customer impact task, so it no longer reduces the map's height. That task offers
Customer view and Engineering view within the same pane. The engineering explanation
reads the mechanism, diagnostic clues, required observations and independent recovery
proof from `experiments/scenarios/scenarios.json`. The subsequent induction change
adds real controls in Customer impact; the authored explanation does not claim live monitoring.

An Incident Lab button sits beside the storefront's return instruction and the cart
and tracking headings, including empty and unavailable states. Cart prefers its
prepared bag's context. Tracking uses its matching order's context, without adopting
a different bag's lab. Both can fall back to the last lab visited, then the hub.

The final source passed typecheck, lint, 120 app tests, 350 workshop tests, 52 platform
tests and the node-server build. A local Chrome review checked all three scenarios at
1280 x 720 and 390 x 844, plus the Friday view at 768 x 1024. It verified no horizontal
overflow, a laptop page that fits without outer scrolling, one visible perspective,
keyboard radio switching, the induction link, a prepared bag's return after visiting
another lab, and a return button with the workshop strip hidden. At the browser's
1728 x 1028 desktop size the ready map measured 737 x 655 px. Captures and the detailed
observations are in `.local/test-captures/2026-10-01-map-perspectives/`.

This review covers the changed layout and navigation. The local backend was unavailable;
no live incident, comparison or recovery was executed, and CloudFront was not redeployed.

## Full-stack delivery

The customer-induction extension passed typecheck, lint, 120 app tests, 354 workshop
tests, 52 platform tests, the node-server build, whole-tree mypy and the relevant
backend/CLI tests. The privacy, provenance and generated-metrics checks passed too.
Chrome review confirmed all three scenarios at 1728 x 1028 and 390 x 844, with
no horizontal overflow, controls at least 44 px high, working perspective switches
and no fabricated live results in the unsigned preview. The ready desktop map
measured 737 x 731 px. Captures and measurements are retained in
`.local/test-captures/2026-10-01-customer-induction/`.

These checks do not establish acceptance of the new buttons against hosted Aurora.
No hosted live incident, comparison or recovery was executed for this extension.

The storefront follow-up keeps **Explore the storefront separately** and its
explanation visible. The prepared meal starts folded under **Place Maya's order**
(Omar's or Alex's in the other labs). **Review prepared order** still opens the bag;
checkout remains the participant's separate action. **Get help with this lab** names
its topics and preserves the lab in the troubleshooting link.

Typecheck, lint, the existing app and workshop unit tests and the node-server build
passed for this follow-up. Chrome review checked all three disclosures at 1280 x 720
and 390 x 844, their closed initial state, 44 px minimum controls and no horizontal
overflow. Maya's meal reached the bag with its separate **Place order** button; the
help link opened Midweek guidance and returned to Customer impact. Existing browser
acceptance helpers now open the disclosure before checking the meal; that full suite
was not rerun locally. Captures and measurements are in
`.local/test-captures/2026-10-01-storefront-order-help/`. No checkout or live operation
was submitted by this review.

The inline correction puts a named order disclosure inside the live flow's second
action for all three labs: **Start → Place the healthy order → Induce → Try a new
order**. Each disclosure shows the meal illustration, actual database route and
expected outcomes before and after induction. The primary checkout button remains
visible, and recorded participant results appear beside actions two and four.
The optional storefront meal remains a separate disclosure.

Typecheck, lint, 120 app tests, 354 workshop tests and 52 platform tests passed.
Chrome review checked all three inline disclosures at 1280 x 720 and 390 x 844,
including their closed initial state, placement beside the real checkout action,
44 px minimum controls and no horizontal overflow. Opening the disclosure preserves
the map's dimensions. Captures and measurements are in the same evidence folder,
under `*-inline-*.png` and `inline-checks.json`. No checkout or live operation was
submitted. Existing command and layout acceptance checks were updated to follow
the new flow after the first source CI run exposed their stale expectations.

The enlarged-text browser check also found a real desktop overflow: the map wrapper's
22 rem minimum exceeded its available column height at a 24 px root font. The desktop
wrapper now allows the map to shrink to that column; the mobile minimum stays in place.

The induction extension adds a closed backend customer endpoint; it uses the existing
deployment settings and assets.
The existing CloudFormation path remains authoritative: package the clean source,
update the source/archive/infrastructure pins together, then deploy the parent and
nested templates. The backend and AgentCore Runtime must share the source revision;
a frontend-only copy does not establish a current-source deployment. Preserve
participant defaults of one comparison pair and two judge calls. CloudFormation
schema and policy gates and 230 Studio tests (including 130 subtests) passed before
packaging; the new package and actual bootstrap need their own verification.

The prepared development target is `dat432-m-rehearsal` in `us-east-1`. Its retained
September 28 change set is stale and must not be executed for this release. Workshop
Studio publication remains separate from this development-account deployment.
