# Participant UI contract

The shipped product is the storefront and the guided Incident Lab. Detailed
incident evidence rules live in [the Incident Lab contract](incident-lab.md);
commands and authored-work boundaries live in [the participant exercises](workshop-exercises.md).
Retained internal replay components are [maintainer tooling](storefront-mechanisms.md),
not another participant route.

## Storefront and the participant's order

Participants browse the menu, change bag quantities, place one real storefront
order during the Introduction, and read its Aurora-backed receipt and timeline.
There is no scenario selector, event selector, Reset or Replay control in checkout.
An opening order is a healthy reference; it never injects an incident.

Before checkout succeeds, show no invented order ID, estimate or order status.
The backend owns prices, promotions and participant isolation. A lost response does
not prove rollback: keep the bag and request ID, then retry that same request.
Changed inputs cannot reuse the previous checkout identity.

The timeline is persisted in `agenteats.storefront_order_status`: placed now,
confirmed after 45 seconds, preparing after 3 minutes, out for delivery after 9 minutes,
and delivered after 16 minutes. The tracker selects rows whose timestamps have
passed according to the database clock. These are scheduled workshop stages,
not observations of a real courier. Missing timeline rows show Placed.
The tracker reads the writer, never the seeded operational order's history or
browser-clock-derived stages. Reduced motion removes the moving-stage cue.

The participant's order remains independent of illustrative customer-map scenes,
recorded incident receipts, authored practice and model comparisons. Reset of a
bounded scenario must preserve it. Full operator cleanup is separately destructive.

## Guided Incident Lab

Incident Lab (`/lab`), Skills (`/lab/skills`) and Reference (`/lab/reference`) are
separate destinations. Old bookmarks resolve to the same current scenario set.
There is no participant choice of an older workshop track.

Each incident follows six tasks: Customer impact, Write skill, Evaluate, Prove
recovery, Operate and Return to customer. The lab's manifest and scaffold drive the
flow. Customer impact's four buttons execute the real lane's start, healthy checkout,
inject and customer retry; each exposes the same CLI command. Recorded current-run
observations remain separate from the authored map and from full recovery evidence.
See [live customer induction](live-customer-induction.md) for the closed API and its guards.
A progress bar names the six tasks, one open at a time with one filled action in view;
it marks a task done only from evidence the browser holds, never from what is on screen, and
claims no run state it does not hold. Customer selection survives navigation and reload. The map opens on Your run: a customer is Not checked until the current run observed them, healthy only
after a successful check in it, failed (in the scenario's wording, and only for the customers the
scenario says are affected) once the incident is verified and the participant's tagged checkout shows
the symptom, and recovered only beside the current run's own receipt with `recovered: true`. Before,
During and After are an illustrated story and say so. After restores customers only from an imported
live receipt with `recovered: true`, and names its run; where the loaders are offered, the receipt must be
of the run the page read as current, and one whose run it could not confirm leaves the
customers affected and says so. Without a receipt it says no recovery has been imported. Fictional map scenes remain labelled illustrative; a passing reference or
imported gate report cannot change them to recovered.

Recorded reference, Your comparison, Prove recovery's recovery check results, the participant's live
receipt and recorded recovery receipts retain separate provenance. Each comparison arm
links to its trace. Missing or unreadable evidence stays not run
or unavailable. A safe proposal is not an executed recovery. An unfinished Python
starter is not a failed agent baseline. A correct baseline and no improvement are
valid comparison outcomes.

Practice and regression reports are participant-supplied, unsigned records stored in this browser.
Validate scenario, complete case counts, artifact identities and both suites before showing
completion. Reject stale, malformed and cross-scenario imports. A live receipt
(`live-receipt-v1`) is parsed strictly, at most 64 KB, and refused when it carries a path,
account ID, ARN, host name, endpoint or credential. The importer also refuses a `recovered: true`
receipt that lacks its lab's outcome checks or `evaluator_matches_freeze`, and an authorization
whose tool and owner the lab's lane never records; `experiments/scenarios/tests/lane-receipts.json`
pins receipts the lanes actually write, and the importer's tests parse every one. The receipt panel
says what each recovery check row checked: **evaluator.py unchanged while it ran** is the
`participant_gate.unchanged` flag, and **evaluator.py is the one you froze and passed
regression with** is the
`evaluator_matches_freeze` check (Yes, No or Not in this receipt): the current freeze's hash and a
passing regression run under that freeze. Fragment return links contain
bounded practice data, never credentials, source code or an execution instruction. Keep failures,
partial results and disputes visible; do not average failed independent gates into PASS.

## Accessibility and recovery

All controls need accessible names, visible keyboard focus and predictable order.
Keyboard users must reach navigation, customer selection, comparison details,
imports and recovery actions. Dialogs label their purpose, retain visible focus,
close with Escape when safe, and restore focus to the initiating control.

Preserve complete content on participant laptops and narrow screens. Avoid clipped
labels, horizontal overflow and scroll traps. Loading, empty, unavailable, denied
and failed states need readable explanations and an actionable retry or recovery.
Customer stories remain usable without WebGL or the detailed map archive. Respect
reduced motion and provide readable presenter-scale text and contrast.

Cognito gates hosted participant access. The app's server relay holds the backend
key; client bundles never receive it. Code Editor access uses an authenticated
server redirect with private configuration, not a token embedded in JavaScript.
A local preview, browser import or stored receipt cannot establish fresh-event
bootstrap, hosted permissions or a human-led Workshop Studio rehearsal.
