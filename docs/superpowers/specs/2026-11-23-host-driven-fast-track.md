# Host-driven fast track

Decided with the maintainer on 23 November 2026 for the golden event. It changes who runs fast
track (`2026-10-15-fast-track-design.md` says what it does, and that stays true): the host, not the
page. Built with local tests and the fake host; no event host has run it yet.

## Why

The page drove fast track: it read each step's result, then sent the next, on browser timers. A
browser slows or freezes a hidden tab's timers. On the 10 November 2026 event a fast track whose tab
was hidden from the press stayed on its third step for 17 minutes and carried on when the tab was
shown. The app and the guide told participants to keep the tab in front. The cause was that the page
ran the job.

## What moved where

| Before (page) | Now |
|---|---|
| `fastSteps`: the steps, lanes, dependencies, texts | `labs/fast-track.json`, read by the host's job, the page and the fake host. A test pins the page's list to it. |
| `use-fast-track-runner.ts`: starting each lane's next step, waits, retries, run reset, phase change, the agent's request and resends | `backend/workshop_backend/fast_track.py` (`FastTrackJobs`) |
| `stepStatus` and `jobOutcome` from page facts (`cardState`) | The host decides a step is done from its own command's record. The page still reads its own records once, at the press (`doneAtPress`, `beforeOf`), and tells the host the steps already done. |
| The session in `localStorage` (`agenteats-fast-track:<lab>`) | The job, kept in the request store (`my-work/.lab-actions/fast-track-<lab>.json`), without credentials |
| `failure`, `retryDecision`, the step lines | `fast_track_plan.py`; the lines that tests quote are in `labs/fast-track.json` (`messages`) |
| Customer impact's order after Start incident, placed by the page | Placed by the job. The page does not place it while a job runs (`FastTrack.hostRunning`). |

What stays in the page: the sheet (which steps will run), the card and title row (a view of the
job), the page's follow-up when a command settles (re-reading the journal, report, receipt and
skill), opening Return to customer once when a job finishes, and the Trace.

Nothing about grading, the comparison, the receipt's checks or the recovery check changes. The job
sends the same lab actions through `LabActions.submit`, so the durable request records in
`my-work/.lab-actions/`, the slots, the journal records, the solution files and their
`*.before-solution-<id>.*` copies and the receipts are the ones a page-driven run left.

## The job

One job per lab, run by `FastTrackJobs` in the backend process. Three lanes run side by side:

- `live`: Start traffic, Place order, Start incident (the inject, then the lead customer's order
  again), then the lab's repairs, the order after them and Finish and reconcile;
- `files`: the solution's skill step, Check my skill, then the solution grader, the solution
  recovery check, Check my recovery check and Submit;
- `agent`: the agent's one ungraded run.

A step starts when the step before it on its lane is done, the steps it names in `after` are done
and its phase is open. `setup` runs up to the agent's answer (any end of the run counts); the
`finish` phase then follows by itself. Finish waits for Submit.

States of a job (`status`): `running`, `stopped` (a step failed or cannot go on, or the host
restarted; the card says why and, for a failed or blocked step, offers Try that step again), `complete` (every step done: the
receipt is RECOVERED) and `ended` (the participant stopped it). A step is `done`, `running`, `ready`,
`waiting`, `failed` or `blocked`.

Rules kept from the page, with the same values (`fast_track_plan.py`):

- Each request ID is saved before it is sent, so a lost answer is asked again with the same ID and a
  command never runs twice. A refusal (a held slot, a changed run) is forgotten and sent again after
  4 s. A busy host is waited for as long as it takes; another refusal that lasts 45 s stops the job
  with what the host said.
- A failed setup step runs again by itself, 4 s later, at most twice. Never a policy refusal, a run
  whose lifetime ended or anything past setup. A failed Start traffic or Start incident leaves a
  started run the same command refuses, so a run the job started is stopped (Reset the run) and the
  run's steps begin again; a run the participant made is left alone.
- Try terminating counts only this run's expected policy denial. Sunday's order after the repairs
  counts only with exactly one kitchen ticket.
- The solution grader is not written over a grader whose Check my grader passed for the files saved
  now, and it stops with a line when `eval-loop.json` or `grader.py` cannot be read.
- The agent's run: sent with `SKILL.md` as saved, as the participant who pressed (so the run is
  listed as theirs), 15 s between sends and 8 sends in all.

A press names the steps already done (`before`). The job does not run them and the card calls them
"already done". Steps done by hand after the press are not noticed: a second command that meets a
held slot waits, and runs afterwards (a difference from the page, which re-read its cards).

A stopped job's `problem.kind` says what the card offers:

| Kind | Meaning | Card offers |
|---|---|---|
| `failed`, `blocked` | A step's command failed, or it cannot go on | Try that step again |
| `restart` | The host restarted | Fast track a new run |
| `changed` | The run changed under the job | Fast track a new run |
| `unread` | A step's record could not be read for 45 s; it was not sent again | Fast track a new run |
| `manual` | The incident's order never showed; Start incident cannot run again without resetting the participant's run | Nothing: select Try order again by hand, or stop |

A reset or start over accepted by the lab-action relay (the page, or another page) ends the job at
once. One made outside the relay, such as the terminal's `live <lab> stop`, is not seen by it: the
job meets it on its next command, as the `changed` stop above, not at the moment it is typed.
A page's Reset ends the job first and resets only when that worked.

Stop ends the job: no step starts after it. A command already sent and the agent's run go on, as
they did when the page stopped. A step that fails stops every lane (commands in flight finish); Try
that step again resumes them.

## Credentials

The agent's run needs the participant's Cognito credentials, which only a request through the app
relay carries. The press (the start route) is relayed with them, and the job keeps the access token,
the refresh token, the participant's identity and the comparison owner in this process only: never in
the job file, a response or a log. The access token is renewed just before the run is sent. A job
saved as `running` that this process does not drive (a restart) is read as `stopped` with a plain
reason, because the credentials are gone: the participant presses Fast track again and the steps
already done are not run again.

## API

Under `/agenteats/workspace/<lab>/fast-track`, Friday and Sunday only (`404` for Midweek), with the
workspace routes' guards (`require_api_key`, `verified_participant`):

| Call | Does |
|---|---|
| `GET` | `{"job": null}` or the job: `id`, `status`, `phase`, `run`, `started_at`, `finished_at`, `owns`, `before`, `agent` (the agent run's comparison ID, read through the existing comparison route), `problem` (`step`, `kind`, `reason`), `note` (the line while a failed step runs again), `steps` (each `status` and `reason`) and `jobs` (each step's command as the action route answers it, so the page's cards read what they read before) |
| `POST` `{"before": [step IDs]}` | Starts the job, or returns the one running (a second press is the same job). Relayed with the Cognito credentials. |
| `POST .../stop` | Ends the job. |
| `POST .../retry` `{"step"}` | Runs the stopped step again, with its three attempts. `409` when the job is not stopped at a step. |

`backend/tests/fast-track-view.json` is written by `test_fast_track.py`
(`DAT432_WRITE_FAST_TRACK_FIXTURE=1`) and parsed by the page's schema in `fast-track.test.ts`.

## The page

`useFastTrack` reads the job: once on arrival, every second while it runs and every 15 s otherwise,
and again when the page is shown after being hidden. A hidden page reads nothing. It sends only the
press, the stop and the retry. `sessionOf(job)` is the page's session while the job runs or is
stopped; the card, title row and sheet read the same names as before (`session`, `jobs`, `agent`,
`halted`, `startedHere`). The sheet and the card say the run goes on in the background
(`FAST_TRACK_BACKGROUND_NOTE`), and the old keep-the-tab-in-front line is gone.

A page that opens on a job that finished within the last 10 minutes, and has not shown it before,
opens Return to customer once. Opening Operate on a NOT PROVEN Finish still needs a Finish this page
watched stop (`startedHere`).

## Tests

- Backend (`test_fast_track.py`, `test_fast_track_routes.py`): step order and dependencies, steps
  done before the press, one job per lab, stop, restart to stopped, failure to stopped with its
  reason, retries and run reset, busy waits, the grace, the agent's resends, the grader guard,
  request IDs kept before sending, no credentials in the job file, the real action relay behind the
  adapter.
- App (`fast-track.test.ts`): the one step list, what the press tells the host, the job as the page
  reads it (against the host's fixture), the credits, the tracker and the sheet's text.
- Fake host (`fake-fast-track.mjs`, `fake-lab-relay.test.mjs`): the same list on its own timer.
- Browser (`test:e2e:fasttrack`, `hostRunsWithoutPage`): the page is hidden after the press and
  reads nothing while the host starts the agent's run; the page is closed and the host runs to the
  receipt; a page opened afterwards shows the finished job.
