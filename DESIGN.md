---
name: AgentEats
description: Apple-style system chrome for the storefront and Incident Lab, one orange action per view, and a strict state palette that never touches an action.
colors:
  canvas: "#ffffff"
  tile: "#f5f5f7"
  raised: "#ffffff"
  bar: "rgb(255 255 255 / 80%)"
  ink: "#1d1d1f"
  ink-2: "#424245"
  ink-3: "#6e6e73"
  line: "#e5e5ea"
  line-strong: "#d2d2d7"
  accent: "#cc4700"
  accent-strong: "#b83f00"
  accent-ink: "#b84600"
  on-accent: "#ffffff"
  focus: "#b84600"
  proven: "#1f7a34"
  proven-soft: "#e8f6eb"
  warn: "#8a6100"
  warn-soft: "#fdf6d8"
  fail: "#d70015"
  fail-soft: "#fdecec"
  on-fail: "#ffffff"
  inverse: "#000000"
  inverse-ink: "#f5f5f7"
  inverse-ink-2: "#a1a1a6"
  map-land: "#f2f2f7"
  map-park: "#d8ecd3"
  map-water: "#c6e2f7"
  map-road: "#d6d6dc"
  map-road-major: "#b8b8c0"
  map-label: "#6e6e73"
  map-halo: "#ffffff"
  map-heat: "#ff3b30"
typography:
  display:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Display\", \"Segoe UI Variable Display\", \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif"
    fontWeight: 600
    letterSpacing: "-0.015em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, \"SF Pro Text\", \"Segoe UI Variable Text\", \"Segoe UI\", Roboto, \"Helvetica Neue\", Arial, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "-0.01em"
  mono:
    fontFamily: "ui-monospace, \"SF Mono\", SFMono-Regular, Menlo, Consolas, \"Liberation Mono\", monospace"
rounded:
  xs: "6px"
  sm: "10px"
  md: "12px"
  card: "18px"
  lg: "22px"
  pill: "980px"
  xl: "28px"
spacing: {}
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.pill}"
    padding: "8px 16px"
  button-primary-hover:
    backgroundColor: "{colors.accent-strong}"
  button-secondary:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    padding: "8px 16px"
  step-marker-current:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.on-accent}"
    rounded: "{rounded.pill}"
  tile:
    backgroundColor: "{colors.tile}"
    rounded: "{rounded.xl}"
    padding: "16px"
---

# Design System: AgentEats

## Overview

**Creative North Star: "System Chrome on Live Evidence"**

AgentEats reads as a native Apple surface carrying operational data: system type in light and
dark, one orange fill for the single action a view offers, and a state vocabulary (green, yellow,
red, grey) that never migrates onto that action. The storefront ("Craving first") and the
Incident Lab share this one system; the lab additionally organizes its six-step recovery journey
and receipt states on top of it.

The build carries no shadows as its primary depth device: surfaces are flat tiles distinguished
by fill (`--color-tile` vs `--color-canvas`/`--color-raised`), not elevation. A small ambient
`--shadow-card` / `--shadow-lift` pair exists and is used sparingly (cards, persona callouts,
markers); it is not the system's structural language. `design-contract.test.ts` enforces the
palette and state rules mechanically against the shipped source, and its findings are recorded
verbatim below rather than resolved into new prose.

**Key Characteristics:**

- System font stacks only; no web fonts are loaded.
- Orange is the sole action colour (`#CC4700` in light, the brand's `#FF6200` in dark);
  green/yellow/red are the sole state colours, and the two vocabularies are held apart by a guard
  test.
- Six fixed type sizes, no exceptions except one storefront hero heading.
- Flat tiles and pill controls; radius, not shadow, is the primary shape language.
- One filled (`PRIMARY`) action per Incident Lab view.

## Colors

Colours are one set of CSS custom properties in `agenteats-app/src/styles.css`, redefined per
appearance under `:root[data-theme="dark"]`; `@custom-variant dark` binds Tailwind's `dark:` to
that attribute rather than only `prefers-color-scheme`.

### Primary (action)

- **Accent** (`#CC4700` light, `#FF6200` dark): the one filled-action colour in the product. The
  brand orange `#FF6200` itself stays in the favicon and the social image. Hover state
  is **Accent Strong** (`#B83F00` light, darker; `#FF7A2E` dark, lighter). **Accent Ink**
  (`#B84600` light / `#FF7A2E` dark) carries links and orange text outside a filled control.
  **On-Accent** is the label colour on a filled action: `#FFFFFF` in light (4.70:1, 5.60:1 on
  hover) and `#1D1D1F` in dark (5.61:1, 6.47:1 on hover), as the fail badge's label flips. The fill
  clears 3:1 against every surface it sits on (4.32:1 on the light tile, 4.64:1 on the dark
  raised surface). This is option E of the maintainer's choice of 9 October 2026, which replaced
  the white-on-`#FF6200` exception of 28 September (3.00:1).

### State (never an action)

- **Proven** (`#1F7A34` light / `#30D158` dark, soft fill `#E8F6EB` / `#0F2E18`): a pass, a
  repair that did what it says (its words say what is still unproven), a recovery, a verified
  or restored outcome. Only the receipt says RECOVERED.
- **Warn** (`#8A6100` light / `#F3C300` dark, soft fill `#FDF6D8` / `#2A2619`): partial, disputed,
  stale, unavailable, a fixture, or a receipt this page could not confirm as current. Yellow
  darkened toward black reads olive, so a warning message box (`TONE.warn.panel`) has its own
  fill and edge: the soft fill inside a 40% edge in light, and in dark the graphite tile
  `#1C1C1E` inside the hairline `#38383A`. Every warning box leads its first line with the
  amber `WarnMark` (`TriangleAlert`), and a warning pill carries a 14 px one, so in dark the
  mark and the words, not the fill, say it is a warning.
- **Fail** (`#D70015` light / `#FF6961` dark, soft fill `#FDECEC` / `#3A1210`; **On-Fail** white
  light / near-black dark): a failure, an unrecovered result, an error, a failed order. Red also
  marks failed orders and heat on the incident map.
- **Neutral** (ink-3 / ink-3 tone, tile wash): a status that claims nothing — not run, incomplete,
  in progress, unaffected.

### Neutral (surface and text)

- **Canvas** (`#FFFFFF` light / `#000000` dark), **Tile** (`#F5F5F7` / `#1C1C1E`), **Raised**
  (`#FFFFFF` / `#2C2C2E`), **Bar** (translucent canvas, for frosted headers).
- **Ink** (`#1D1D1F` / `#F5F5F7`), **Ink-2** (`#424245` / `#D2D2D7`), **Ink-3** (`#6E6E73` /
  `#A1A1A6`, measured 5.07:1 on canvas and 4.66:1 on tile in light).
- **Line** (`#E5E5EA` / `#38383A`) and **Line Strong** (`#D2D2D7` / `#48484A`) for dividers and
  outlined-control borders.
- **Inverse** (`#000000` / `#1C1C1E`) with **Inverse Ink** and **Inverse Ink 2**: one black
  section, as the product page uses to set a feature apart.

### Map

`lib/map/palette.ts` mirrors the same hex values literally per appearance (Land, Park, Water,
Road, Road Major, Label, Halo, Heat, Ink) because a MapLibre style is JSON handed to a
worker and cannot read a CSS custom property; `palette.test.ts` holds this mirror to `styles.css`
and fails on drift — the one place a raw hex is licensed outside the token blocks.

### Named Rules

**The One Fill Rule.** Orange is the only action colour and is drawn only as a filled pill
label (`bg-accent` requires `rounded-pill`, enforced by the guard test's "draws a filled action
as a pill"); `PRIMARY` is the one filled control an Incident Lab view may show
(`control-styles.ts`, and "fills an Incident Lab control only through the shared PRIMARY style").

**The Never-Cross Rule.** `design-contract.test.ts` fails the build if a state colour styles an
interactive element ("never styles an action with a state colour"), if an action colour styles
a known state word ("never styles a state label with the action colour"), or if a state colour
(`--color-proven|warn|fail|on-fail`) or the action colour (`--color-accent|on-accent`) appears
in a `styles.css` rule outside `status-tone.ts`'s classes, `@theme`, `:root[data-theme="dark"]`,
`::selection`, `input, textarea`, or the map marker rules (`.ae-persona*`, `.ae-marker*`). State
colour variables may be named only in `lib/status-tone.ts`; the retired palette's fifteen-odd
token names (`fresh`, `bloom`, `alert`, `void`, `paper`, `card`, `ticket`, `forest*`, etc.) are
enumerated in the test as permanently banned, in source and in `styles.css`.

**The Labelled Word Rule** (from `status-tone.ts`). Colour never carries a verdict alone; the
word travels with it, because orange and red sit close for red-green colour blindness — the
reason accent and fail are kept structurally apart rather than merely different hues.

## Typography

**Display Font:** the platform's own display stack — SF Pro Display / Segoe UI Variable Display,
falling through Segoe UI, Roboto, Helvetica Neue, Arial.
**Body Font:** the platform's own text stack — SF Pro Text / Segoe UI Variable Text, same
fallbacks.
**Mono:** `ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace`.

No web font is loaded anywhere in the build; `styles.css` declares only these system stacks and
`__root.tsx`'s `<body>` sets `font-sans` as the base. `h1`/`h2`/`h3` switch to `font-display` at
weight 600, letter-spacing `-0.015em`; body text sits at `-0.01em` tracking.

### Hierarchy

Exactly six sizes exist; `--text-*: initial` clears Tailwind's default scale, and a class outside
this set produces no CSS, checked by the guard test.

- **xs** (12px, line-height 1.4): captions, metadata, map labels.
- **sm** (14px, line-height 1.45): footnotes, buttons, labels, body copy in dense UI.
- **base** (16px, line-height 1.5): default body text.
- **xl** (20px, line-height 1.3): titles.
- **2xl** (28px, line-height 1.14): headlines.
- **4xl** (44px, line-height 1.08): display headings.
- **5xl / 6xl** (56px / 64px): reserved for exactly one element, the storefront hero `<h1>` in
  `routes/_shop/index.tsx`; the guard test fails if any other element wears them.

### Named Rules

**The Six-Size Rule.** Every stylesheet `font-size` and every SVG/basemap label size must resolve
to one of the six scale values (the hero pair excepted, and confined to its one heading); no
arbitrary size or Tailwind bracket size (`text-[...]`) is permitted anywhere in the source.

**The Measure Rule.** Prose stays between 45 and 70 characters a line: step paragraphs carry
`max-w-[65ch]`, fine print `max-w-[70ch]`. Headings balance (`text-wrap: balance` on `h1` to
`h4`), paragraphs wrap `pretty`, and every table and `<time>` uses tabular figures by default.

**The Stage Rule.** Stage mode, for a projected laptop, moves every body size one step up the
same scale (xs 14, sm 16, base 20, xl 28, 2xl 44) and leaves 4xl and the hero pair alone; it
also mixes `ink-2` and `ink-3` toward `ink` for fuller contrast and hides anything marked
`data-stage-hide` (footers, the map caption). `:root[data-stage]` in `styles.css` is the only
place it changes a size, and the guard test holds each value one step up. The toggle
(`StageToggle`, a 44px projector glyph beside the appearance switch from 768px) and Shift+S
outside a field turn it on; `agenteats-stage` in storage keeps it across reloads, and the head
script applies it before the first paint.

**The No-Shout Rule.** No `font-extrabold`, `font-black`, `uppercase`, or wide tracking
(`tracking-wide/-r/-est`) appears anywhere in the shipped source — the guard test enforces this
directly, which forecloses invented kickers, eyebrows or shouted labels as a reusable pattern.

## Layout

The lab's header is one row: the title at `xl` semibold with the promise at `sm` in `ink-2` and
the run clock beside it, and the controls (the run's state, Guide, Scenario card, Reset) at the
right. They wrap under the title when the row is too narrow. The display size stays for the hub.

The Do next bar sits in the task's pinned heading row from 1024 px; below that width it sits
under the heading and is not sticky.

The Incident Lab's step navigation is 2 columns on small screens, 3 from 640px, and 6 from
1024px (`week-workspace.tsx`), following the six fixed steps: Customer impact, Write skill,
Evaluate, Prove recovery, Operate, Return to customer. A step's closing row (`STEP_END`) sticks
to the bottom of the step column from `lg` with a fade to canvas, so the next action stays in
view without a fixed toolbar. The storefront container is unconstrained in this pass beyond the
shared type and colour tokens; no separate storefront container width token was found in the
sampled files this pass touched. The story strip sits at the top of Customer impact, inside the
task pane, so the map pane keeps its height.

## Elevation & Depth

The system is flat by default: panels are distinguished by fill and border, not shadow. Two
shadow tokens exist and are used narrowly, never as the default resting state of an ordinary
panel:

- **Card** (`0 1px 2px rgb(0 0 0 / 4%), 0 4px 14px rgb(0 0 0 / 4%)` light; `0 1px 2px rgb(0 0 0 /
  60%)` dark): the theme switch's selected segment and the map's own controls.
- **Lift** (`0 2px 6px rgb(0 0 0 / 6%), 0 12px 32px rgb(0 0 0 / 8%)` light; `0 2px 6px rgb(0 0 0 /
  50%), 0 12px 32px rgb(0 0 0 / 50%)` dark): what floats over the page, and nothing else: the
  header's dropdowns and search results, and the lab's scenario card popover.

### Named Rules

**The Flat Tile Rule.** An ordinary tile (`TILE` in `control-styles.ts`: `rounded-xl bg-tile p-4
sm:p-5`) carries no shadow; depth in the lab and storefront comes from fill contrast and radius,
not elevation.

## Shapes

Seven radius steps, all pill-leaning: `xs` 6px, `sm` 10px, `md` 12px, `card` 18px, `lg` 22px,
`xl` 28px, and `pill` 980px (a fully-rounded capsule for every button, chip, marker and the step
progress dots). No hard, unrounded corners appear on interactive controls; no drop-shadow "cutout"
or bracket ornament exists in the current build (the guard test's "old visual world" check
confirms none of a prior ticket/stamp/coupon vocabulary ships).

## Components

### Buttons (Incident Lab: `control-styles.ts`)

- **Shape:** pill (`rounded-pill`), min-height 44px (`min-h-11`), horizontal padding 16px,
  vertical padding 8px, semibold 14px label.
- **PRIMARY (filled action):** `bg-accent` fill, `text-on-accent` label (white in light,
  near-black in dark), hover `bg-accent-strong`. This is the one filled action a lab view shows:
  the Do next bar's button when it runs an action now, a task's Next once the stepper marks it
  done, the next lab once a lab is finished, or the hub's next lab. Every label passes WCAG AA in
  both appearances, and the browser suites' axe scans accept no contrast finding.
- **ACTION (secondary):** outlined pill, `border-line-strong`, `bg-raised`, `text-ink`, hover
  `bg-tile`.
- **LINK:** text-only, `text-accent-ink`, underline on hover.
- All three share `focus-visible:outline-2 outline-offset-4 outline-focus`. A disabled
  `ACTION` is `cursor-not-allowed` at 60% opacity; only a button marked `aria-busy` shows the
  wait cursor.
- **Disabled says why.** A control that cannot run now states its reason beside it, in `ink-3`
  at `xs`, linked by `aria-describedby` ("Start the workload first.", "This run cannot inject
  again: reset it first."). A reason two paragraphs away does not count.
- **Busy says what.** A running command's own button names the work in progress ("Starting…",
  "Placing order…", "Inducing…", "Resetting…") and carries `aria-busy`; a longer command adds
  its elapsed time and the lane's own limits beside it. Never a bare spinner.
- **Consequential actions confirm first.** Inducing an incident or resetting a run opens an
  inline panel in the warn tone (`TONE.warn.panel`): the question in semibold, then what it does
  to this run in plain words, then the confirm as an `ACTION` and Cancel as a `LINK`, so the two
  choices never look alike. No modal: the panel sits under the control it confirms.
- **One copy and download path.** Every copy and saved file goes through
  `lib/browser-files.ts` (`copyToClipboard`, `downloadText`, `downloadJson`), so each behaves and fails
  the same way.

### Segmented control / step markers

The lab stepper's step marker is a 22px pill: unopened steps show an outlined number, the open
step shows `STEP_CURRENT` (`bg-accent text-on-accent`), and a done step shows a check in ink
(`bg-ink text-canvas`). Only the two steps whose done state is a proof, Operate with the current
run's RECOVERED receipt and Return once the lab is finished, show a green (`TONE.proven.mark`)
check; their connectors and phone dots follow the same rule. **Lint passed** reads in ink too. The open step alone carries an orange ring (`ring-accent`); the
up-next step's ring is the neutral `ring-ink-3` (4.66:1 on the light tile, 6.61:1 on the dark
one), so no second orange marker competes. A done step names its result on a second line under its name, in `xs` `ink-2` on one line
(`step-results.ts`): the customer's failed state, Lint passed, the comparison's counts with and
without the skill, the incomplete fixes the recovery check rejected, the receipt's result with
its checks, and the lab complete. On a fast-tracked lab Write skill and Prove recovery read "From the solution"
when the saved file is fast track's copy of the workshop's solution (a file the participant
wrote, or edited since, keeps their own line), and Evaluate, whose one run of the agent is not
graded, reads "Agent ran once, not graded" in place of counts, or "Agent did not answer" when
that run ended without an answer. Only the receipt's **RECOVERED, n of n** takes a tone (proven).
A step that is not done, or whose record cannot be read or belongs to another run, shows no
line. Each line has a short form with the same numbers ("7 with, 2 without", "15 rejected",
"RECOVERED", "Complete"). The bar fits the lines to its width by measuring its own row
(`data-fit` on the bar, drawn by `styles.css`): the full lines when the six steps fit one row,
the short ones when they do not, the names alone when even those would run past it, so no
window, font, lab or Stage mode can push a step out of the bar. It measures again, from the full
lines, whenever a line, a step's state, the open step, the bar's width or Stage mode changes
(`fitStep`). In practice that is short lines
from 1024 px and full lines from 1280 px. The full result is the tooltip of the step's text and
in the link's accessible name at every width, and the phone layout names the open step's own result beside
"Step n of 6". Step headings carry no "Step n of 6" kicker: the
stepper's `aria-current` holds the place, and only the phone progress row says "Step n of 6".

### Tiles

`TILE` (`rounded-xl bg-tile p-4 sm:p-5`) is the default flat container. `IMPORT_TILE` uses an
18px radius for a step's input row.

### Action card (Incident Lab)

One card per button, form, Code Editor edit, wait or terminal command
(`labs/<NN>/actions.json`, `action-card.tsx`): a flat tile (`rounded-card bg-tile`), the title
at `base` semibold with where it is in `xs`, an always visible **Why:** sentence, the Do slot,
then **Behind the scenes** (the command in the terminal palette with Copy, labelled facts,
sources) and **Go deeper** (paragraphs, each with its sources), both native disclosures that
start folded. A card's button is outlined (`ACTION`); the view's one filled action is the Do
next bar's. The result line under the button is the card's `expected` line filled from the
command's own journal record, in `outcomeTone`'s colour with its word: green for a passing
check and for a repair that ran (a dry run read yellow as something wrong, beside the step's
green check), grey for a saved record, red for a failure or refusal. It fades in over 250 ms, at once under reduced motion. A finished card's folded row
keeps that result at its right edge, cut to its first sentence (`rowResult` in
`action-results.ts`), in `sm` `ink-2` on one line, truncated and never wrapping. It comes from the
card's own record, for a live command the current run's record only (`rowRunId`); a command that
did not pass, or a record that is missing, shows nothing. Finish and the Answer card show the
receipt instead, **RECOVERED, n of n checks** in the proven tone or **NOT PROVEN** in the fail
tone, the one place a row carries a tone. Locked content
(`unlock`) is left out until the participant's own records open it, with "More opens …" in its
place; when the records cannot be read, or the grader file cannot be compared, the place says
so instead of claiming a lock. A run button stays disabled while a lost answer waits for
**Retry same request**. Hard-to-undo actions confirm in the warn-tone panel
(`confirm-panel.tsx`).

Forms (expected behavior, rubric line, labels, grades, decision) keep the participant's text while
a save is refused, say why in the warn tone, and offer **Reload from host**.

### Stepper (signature component)

The lab's six-step progress bar is the one authored animated moment in the system, timed from
`styles.css`:

- **Check draw:** the done marker crossfades in over 300ms (`step-fill-in`,
  `var(--ease-out-soft)`), then its checkmark path draws via `stroke-dashoffset` over 450ms,
  starting 300ms in (`step-check-draw`).
- **Connector fill:** the line to the next step fills left-to-right (`scaleX(0)` to `scaleX(1)`)
  over 900ms, starting 500ms in, eased `cubic-bezier(0.22, 1, 0.36, 1)`. The fill, ink or green as its marker is, belongs
  to the step that is done and runs toward the next one; that step's own marker carries its
  state, so the fill claims nothing about it (plan decision 10, kept by the maintainer).
- **Up-next ring:** the newly-current step's ring fades and overshoots in (`scale(0.85)` →
  `scale(1.12)` at 45% → `scale(1)`) over 600ms, starting 1100ms in.
- Total sequence: about 1.7s, "slow and deliberate" by the source comment.
- A reference tile a link lands on gets a separate 1200ms focus-colour ring flash
  (`ref-highlight`).
- **Reduced motion:** every one of the above animations is disabled outright
  (`animation: none`) under `prefers-reduced-motion: reduce`; the end states (filled check,
  filled connector, visible ring) still render without animating to them.

### Filter field (Skills)

A pill text field beside the day chips (`h-11 rounded-pill bg-tile`, search glyph in `ink-3`,
a 44px clear button). Matches are outlined with a neutral `ring-1 ring-ink-3`, never a state or
action colour, and a polite status line counts them or says what to try.

### Find field (Reference)

The same pill as the Skills filter, with a focus ring on the pill itself (`focus-within`).
"/" outside a field focuses it. Each query keeps only the tiles that mention it; a polite
status line counts the matching entries or names three things to try. Reference also carries
Your files (paths with Copy), the inspection command and its SQL, what each lab evaluates, and
the Cedar policy as deployed, whose owner table a unit test holds to `executor_policies.py`.

### Sticky step footer

`STEP_END`: a step's own closing controls with Next at the end; from 1024px it sticks to the
bottom of the step column over a canvas fade (`bg-linear-to-t from-canvas from-70% to-transparent`)
rather than as a fixed global toolbar.

### Receipt / verdict states

Every verdict the app shows resolves through `status-tone.ts`'s fixed `LABEL_TONE` map, never a
component-local colour choice:

- **Proven (green):** `PASS`, `PASSED`, `RECOVERED`, `RECOVERY_VERIFIED`, `VERIFIED`,
  `LIVE_VERIFIED`, `RESTORED`, `ORDER_CONFIRMED`.
- **Warn (yellow):** `PARTIAL`, `DISPUTED`, `STALE`, `EARLIER_RUN`, `RUN_NOT_CONFIRMED`,
  `UNAVAILABLE`, `MISMATCH`, `TEST_FIXTURE`, `ARCHIVED`, and the literal live-panel state
  **"Run not confirmed"** shown when the page cannot confirm a receipt's run as current.
- **Fail (red):** `FAIL`, `FAILED`, `NOT_PROVEN`, `NOT_RECOVERED`, `ERROR`, `REFUSED`,
  `CHECKOUT_FAILED`. The "Recovery not proven" panel (`live-receipt-panel.tsx`) is a full
  `TONE.fail.wash` block naming every failed check and the one next action.
- **Neutral (grey):** `NOT_ASSESSED`, `NOT_RUN`, `INCOMPLETE`, `IN_PROGRESS`, `NO_GAIN`,
  `HEALTHY`.

A live lab run's health uses one vocabulary everywhere: **Healthy** (neutral: the workload runs
and nothing is induced; green is reserved for proof), **Degraded** (fail: the incident is
induced), and **Recovered** or **Not proven** once `finish` wrote the run's receipt. The
storefront's health band (`lab-health-band.tsx`, from `lib/workshop/lab-health.ts`) and the
induction panel say these words; the band names the customer and says the failing checkout is
the lab's own tagged path, never the storefront's.

A receipt's checks (**Receipt checks** on screen) are a numbered checklist under one rule: every
check must pass, so one FAIL makes the receipt NOT PROVEN and nothing is averaged. A failed row
carries `TONE.fail.wash`, and a receipt with any failure opens the list by itself. Rows enter
with a 40 ms stagger (`gate-row-in`, none under reduced motion).

Counts are drawn as bars on one scale against the rule their check applies (`count-bars.tsx`):
the receipt's customer outcomes, from each check's own `measures`, and Sunday's dead tuples under
How it breaks, from the counts its run recorded. Every row sits on one shared grid, so each
track is as wide as the others and the rule's dashed line falls at the same place on all of them.
The reference count (owed, accepted, pinned) is neutral or a warning. On the receipt the measured
count takes its check's result; under How it breaks a count above the rule is a warning and none
is green, which stays for the receipt.

Two results settle in once, the first time they are on screen after they land (`useFirstSight`,
remembered for the tab): a column of **What your skill changed**, row by row 40 ms apart
(`grade-in`, the receipt rows' `gate-row-in`), and a Start incident stage or condition turning
done, with How it breaks' 300 ms marker fade (`wf-mark`). The participant is usually in grader.py
or Write skill when they land, so they wait unseen (`sight-waiting`) until shown. Reduced motion
shows both at rest at once.

In a run's grade evidence, the tool calls are a numbered timeline (`data-tool-timeline`); a
call that did not succeed carries its status word in the fail tone at the step it happened.
Return's evidence trail opens with one line: what is still needed, in order, or, in the proven
tone, that all three results are in hand.

A customer on the incident map is green only if the participant's own receipt restored them,
grey if the incident never touched them, and red (failing) otherwise (`customerTone`).

### Customer message (arrival and minimized chat)

The simulated customer's message never floats over the page. On a task that shows the customer's
Now card it is a row on that card, under its text and set off by a hairline: an ink unread dot,
"<name> sent a message" in semibold, the opening in full, an outlined **Reply to <name>**
(`ACTION`) and a dismiss control. On any other task it is a pill on the lab's title row: the
customer's portrait with the ink dot and, where there is room, one line of words and a dismiss
control, 36 px drawn inside a 44 px press target, outlined and never filled or state-coloured in
the light appearance. In the dark appearance the arriving bar differs by place. The row is a charcoal surface
(`tile`, `#1C1C1E`, darker than the `raised` card it sits on) inside a 1 px `ink-3` edge (`#A1A1A6`,
5.3:1 on the card), its words `ink` and its note `ink-2`, so it is set apart by its edge rather than by a white block.
Its unread dot breathes: opacity 0.55 to 1 and size 0.82 to 1 over 2.8 s, eased and alternating,
with no shake, and it stands still under `prefers-reduced-motion`. The row keeps the ordinary focus
colour. **Reply** rests on `raised`, and on hover it lightens to `line` (`#38383A`, `ink` words 10:1)
with its edge a step lighter (`ink-3`), because `tile`, `ACTION`'s own hover fill, is the row's.
The pill on the title row is inverted, because an outlined pill is easy to miss on black: its
surface is `ink` and its words `canvas` (18:1). Neither is state-coloured, and neither moves
the layout.
It has a slot of its own between the promise and the controls, always laid out from 1024 px
(44 px at the least, as wide as the row has room for), so the promise stays in view and the
header's size and the controls' places are the same with and without a pill. A narrow slot
(under 5.25 rem) shows the portrait alone, with no dismiss control: pressing it opens the chat
and Esc on it dismisses the message. A minimized chat is the card's chip or that pill, reading **Talk to
<name>**. Only the open sheet floats.

### Check strip (What your skill changed)

Above the result table, once a comparison has ended, a strip shows every rubric check at once
(`check-strip.tsx`): one column button per check in the table's order, at least 44 px tall, with
the check's title in `xs` semibold, its grade without and with the skill as the table's own word
on that grade's soft fill, and the table's change word under it. A single comparison's flip to
Pass is an ink **Flipped** pill, a check that got worse an ink outline, any other change plain
`ink-2`: change counts passes and claims no state, so none is green or red. The pressed column is
the check whose quotes show (`quotedCheck`, `aria-pressed`, a 2 px ink ring on the raised
surface); a new comparison, whose runs those quotes were not of, leaves none pressed. Its
row is never narrower than 33 rem, the width at which the longest title and grade word still fit
their column (titles and grades are set tight), so the strip fits its panel from a 1280 px
window and, on a narrower panel, scrolls sideways inside its own box with no word cut. It adds
no sentence of its own.

### Two investigations on one clock

Evaluate's timeline (`investigation-view.tsx`) draws one row per area either run read and one for
writing the answer, two lines to a row. The run without the skill is `ink-3` and the run with it
`ink`: neither is a state colour, because neither run is right or wrong here. A dot is a call, a
numbered dot several too close to draw apart, and a dot outlined in the fail tone holds a call that
was refused or failed. The counts beside each row say the same in words. The replay moves one
hairline through the runs in 8 seconds, once by itself and then on request; under reduced motion it
rests on the last moment.

### Four signals on one clock

Live signals (`signal-tiles.tsx`) is a list of rows with a hairline between them, never cards: the
name in `sm` semibold over its `xs` sentence, the readings on a track all four share, and the number
at `2xl`, right-aligned. A reading is a flat step as wide as its minute, over a 10% fill, so one
reading alone is still a shape; a minute with none is blank, and one whose reading can still arrive
is striped in `line-strong`, as the key beside the title says. Counts that are not by the minute are
separate bars. The track covers the run, 5 to 15 minutes, with its first and last time under it.
Database readings are neutral; only failing checkouts take the fail tone. A dashed `ink-3` hairline
through every row that is by the minute, with a numbered ink disc above it, marks what the run
recorded. The minute chosen is a solid ink
hairline, with the readings after it at a quarter of their strength. The marks' line is always
there, so the first mark moves nothing. Replay takes 7 seconds and runs only when asked.

### Trace call rows

Evaluate's Trace lists each run's tool calls as one row each (`CallRow` in `trace-view.tsx`): a
raised row at least 48 px tall with the time into the run in mono `xs`, the tool's plain label at
`sm`, a short mono line that tells the call from its neighbours, and the word **Error** in the
fail tone when the call did not succeed. A row is a button (`aria-expanded`); selecting it opens
the call's card under it as its labelled region, and hovering rings it in `ink-3` (its fill stays,
because the pane behind it is the tile). While a run investigates, its newest call is listed first
and open by itself until the participant opens or closes a row of that run; a run that has ended
lists its calls in order, folded. The Trace states once that it only lists what each run did. A
call the other run never made is tagged **Not in the other run**, in an ink outline, never a state
colour: it describes the pair and credits nothing.

### Terminal panel (trace, run journal, grader playground)

Commands and their records read as a terminal: `TERMINAL.surface` (`bg-inverse
text-inverse-ink`) in both appearances, monospace `xs`, and five tokens, each with one
meaning: the prompt `$` in `term-prompt` (#30d158), a section heading in `term-section`
(#ff7a2e), a failure in `term-fail` (#ff6961), a file in `term-file` (#64a8ff) and a Policy
decision in `term-policy` (#f3c300). Each reads 6:1 or better on `#000000` and `#1c1c1e`. A
passing result is plain inverse ink: green proof stays on the cards. Only `status-tone.ts`
names the tokens, and `design-contract.test.ts` refuses them anywhere else. The run trace sits
at the foot of the task column with its links; the run journal opens over the page as a
`<dialog>`, filtered by a radio group (All, Commands, Files, Policy), and **Download journal**
saves `journal.json`. The grader playground marks each order ID as a chip: plain when it
matches, red with its word (missing, unexpected, duplicate) when it does not. A chosen
calibration label is ink on canvas in both choices.

### Map markers

A stalled order is a red-ringed pill with a pulsing red alert halo (disabled under reduced
motion, opacity fixed at 0.55 instead); a resolved/restored persona gets a green ring or green
outline; an unaffected persona gets a grey ring. Persona labels never overlap: after every move,
`placePersonaLabels` puts the selected customer, or else the scenario's lead, first, on its
less covered side and above the others, then each other customer on a free side toward the
map's centre, measured from the card itself. A label with no free side waits for its portrait
to be hovered or focused; the phase strip still names every customer. Heat and failed-order colour on the map is red,
consistent with the rest of the system (per decision 4 of the overhaul plan) rather than a
separate map-only failure colour.

## Do's and Don'ts

### Do:

- Do treat orange as the single action colour and draw it only as a filled pill with the
  `on-accent` label of its appearance (white in light, near-black in dark).
- Do route every verdict, status or check through `status-tone.ts`'s tone map rather than a
  component-local colour.
- Do keep every filled Incident Lab action to the shared `PRIMARY` style, one per view.
- Do keep every text colour at 4.5:1 or better against its own surface in both appearances
  (measured values are recorded beside close cases in `styles.css`'s comments).
- Do disable every named animation (step check, connector, up-next ring, marker pulse, hero
  shimmer) outright under `prefers-reduced-motion: reduce`, keeping only the end state.

### Don't:

- Don't use a state colour (proven/warn/fail) on an action, or the action colour on a labelled
  state word — both are mechanically enforced and both fail the build.
- Don't reintroduce the retired palette (`fresh`, `bloom`, `alert`, `void`, `paper`, `card`,
  `ticket`, `forest*`, `heat`(old), `water`(old), `borough`, `park`(old), `grid`, `rail`) as a
  token name or utility class anywhere in the source or `styles.css`.
- Don't load a web font, a display face, or add a font size outside the six-value scale (the
  storefront hero excepted, and confined to its single heading).
- Don't add a bold-shout weight (`font-extrabold`/`font-black`), `uppercase`, or wide letter
  tracking — the guard test forbids all of them, foreclosing eyebrow/kicker-style labels as a
  reusable device.
- Don't draw a hard-offset drop shadow or a ticket/coupon/stamp ornament; none of that vocabulary
  ships, and the guard test's "old visual world" check keeps it that way.
