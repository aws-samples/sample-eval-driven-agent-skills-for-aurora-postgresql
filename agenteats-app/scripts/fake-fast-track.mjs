// The local fake host's fast-track job: the same steps in the same order (`labs/fast-track.json`,
// the list the real host's `backend/workshop_backend/fast_track.py` reads), run on the fake host's
// own timer. It never waits for a page: close the page and the job carries on, which is what
// `test:e2e:fasttrack` checks. Commands go through the fake action route (`act`), so the posted
// actions, request IDs and journal records are the ones a page-driven run left before.
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";

const DOCUMENT = JSON.parse(
  readFileSync(new URL("../../labs/fast-track.json", import.meta.url), "utf8"),
);
/** The real host's waits (`fast_track_plan.py`): they keep today's values. */
export const RESEND_MS = 4_000;
export const RETRY_PAUSE_MS = 4_000;
export const BLOCK_GRACE_MS = 45_000;
const RETRY_MAX = 2;
const TICK_MS = 100;
const LANES = ["live", "files", "agent"];
const RUN_STEPS = ["start-traffic", "place-order", "start-incident"];
const NEEDS_FRESH_RUN = ["start-traffic", "start-incident"];

/** The lab's fast-track job, or null for a lab with none. `host` is the fake lab host's state;
 * `use` holds what the job needs of it: `act`, `advance`, `run`, `at`, `files`, `agentJob`,
 * `startAgent`, `comparison`, `kitchen`, `refusals`. */
export function fastTrackHost(lab, host, use) {
  const entry = DOCUMENT.labs[lab];
  if (!entry) return null;
  const messages = DOCUMENT.messages;
  const steps = entry.steps.map((step) => ({
    ...step,
    text: step.text.replaceAll("{lead}", entry.lead),
    label: step.label.replaceAll("{lead}", entry.lead),
  }));
  const named = (id) => steps.find((step) => step.id === id);
  let job = null;
  let timer = null;

  const now = () => Date.now();
  const runId = () => (host.live === "none" ? null : use.run());
  const save = (fields) => Object.assign(job, fields);

  function view() {
    if (!job) return null;
    const problem = job.problem;
    const statusOf = (step) => {
      if (job.done.has(step.id)) return "done";
      if (problem?.step === step.id) return problem.kind === "failed" ? "failed" : "blocked";
      if (job.status !== "running") return "waiting";
      if (job.work[step.lane]?.step.id === step.id) return "running";
      const first = steps.find((item) => item.lane === step.lane && !job.done.has(item.id));
      const open = step.phase === "setup" || job.phase === "finish";
      return first === step && open && step.after.every((id) => job.done.has(id))
        ? "ready"
        : "waiting";
    };
    const jobs = {};
    for (const [key, request] of Object.entries(job.requests)) {
      if ((steps.some((step) => step.id === key) || key === "reset") && host.jobs.has(request))
        jobs[key] = host.jobs.get(request);
    }
    return {
      id: job.id,
      lab,
      status: job.status,
      phase: job.phase,
      run: job.run,
      started_at: job.started_at,
      finished_at: job.finished_at,
      owns: job.owns,
      before: [...job.before],
      agent: job.agent,
      problem: job.problem,
      note: job.retry?.line ?? job.note,
      steps: steps.map((step) => ({
        id: step.id,
        status: statusOf(step),
        reason: problem?.step === step.id ? problem.reason : null,
      })),
      jobs,
    };
  }

  function stopTimer() {
    clearInterval(timer);
    timer = null;
  }

  function startTimer() {
    if (!timer) {
      timer = setInterval(tick, TICK_MS);
      timer.unref?.();
    }
  }

  function done(step) {
    job.done.add(step.id);
    job.note = null;
    if (job.retry?.step === step.id) job.retry = null;
    job.work[step.lane] = null;
    if (step.lane === "live" && ["started", "incident"].includes(host.live)) job.run = use.run();
    if (steps.every((item) => item.phase !== "setup" || job.done.has(item.id)))
      job.phase = "finish";
    if (steps.every((item) => job.done.has(item.id))) {
      save({ status: "complete", finished_at: use.at() });
      stopTimer();
    }
  }

  function fail(step, reason, kind = "failed") {
    if (kind === "changed" || kind === "unread") step = null;
    save({
      status: "stopped",
      finished_at: use.at(),
      problem: { step: step?.id ?? null, kind, reason },
      note: null,
      retry: null,
      work: {},
    });
    stopTimer();
  }

  /** Sends the action once, keeping the request ID; a refusal is forgotten and sent again after
   * the resend wait, and one that is not a busy host and outlasts the grace stops the job. */
  function submit(work, key, action) {
    const request = (job.requests[key] ??= randomUUID());
    const bound = action.startsWith("live-");
    const [sent, status] = use.act({
      request_id: request,
      action,
      expected_run_id: bound ? runId() : null,
      params: {},
    });
    if (status === 200) {
      job.note = null;
      work.refusedSince = null;
      return "sent";
    }
    delete job.requests[key];
    job.note = sent.error;
    work.refusedSince ??= now();
    if (!/^Another command for this lab is running/.test(sent.error))
      if (now() - work.refusedSince >= BLOCK_GRACE_MS) {
        fail(work.step, sent.error, "blocked");
        return "stopped";
      }
    work.until = now() + RESEND_MS;
    return "wait";
  }

  function outcome(step, record) {
    if (record.status === "running") return "running";
    if (step.id === "try-terminate") {
      const head = /^(Refused by [^:]+: [A-Z_]+): /.exec(use.refusals[step.action] ?? "")?.[1];
      const refusal = record.result?.policy_refusal;
      const refused =
        record.result?.run_id === use.run() && head && refusal && refusal.startsWith(`${head}: `);
      return refused ? "ok" : "failed";
    }
    if (step.id === "order-after-repair" && record.status === "completed" && use.kitchen)
      if (record.checkout?.kitchen_tickets !== 1) return "failed";
    return record.status === "completed" && record.result?.outcome === "done" ? "ok" : "failed";
  }

  function failure(step, record) {
    if (step.id === "order-after-repair" && record.status === "completed" && use.kitchen)
      return record.checkout?.kitchen_tickets === 0 ? messages.no_ticket : messages.not_one_ticket;
    const said = record.reason ?? record.result?.stop ?? record.result?.policy_refusal;
    if (step.id === "try-terminate" && record.result && record.result.run_id !== use.run())
      return messages.earlier_run_denial;
    return (
      said ??
      messages.failed[step.id] ??
      `${step.text.split(":")[0].replace(/\.$/, "")} did not finish as it should.`
    );
  }

  function retryDecision(step, record, reason) {
    if (job.phase !== "setup" || step.phase !== "setup" || !step.action) return { again: false };
    const said = `${reason ?? ""} ${record.reason ?? ""} ${record.result?.stop ?? ""}`;
    if (record.result?.policy_refusal || /Refused by policy/i.test(said)) return { again: false };
    if (host.live === "expired" || /worker lifetime|\bexpired\b/i.test(said))
      return { again: false };
    if ((job.retries[step.id] ?? 0) >= RETRY_MAX) return { again: false };
    const reset = NEEDS_FRESH_RUN.includes(step.id) && ["started", "incident"].includes(host.live);
    if (reset && !job.owns) return { again: false };
    return { again: true, reset };
  }

  function retryLine(step, reason, attempt, reset) {
    const said = (reason ?? "it did not finish as it should").trim().replace(/[.\s]+$/, "");
    const next = reset ? "Stopping this run and starting a new one" : "Trying again";
    const name = step.text.split(/[:,.]/)[0];
    return `${name} failed: ${said}. ${next} (attempt ${attempt} of ${RETRY_MAX + 1}).`;
  }

  function graderPassed() {
    const check = host.records?.calibrate;
    return Boolean(check?.passed && check?.labels_complete);
  }

  function settled(work, key) {
    const record = host.jobs.get(job.requests[key]);
    return record && record.status !== "running" ? record : null;
  }

  function commandStage(work) {
    const { step } = work;
    if (work.stage === "pause") {
      if (now() >= work.until) work.stage = work.next;
      return;
    }
    if (now() < (work.until ?? 0)) return;
    if (work.stage === "send") {
      if (submit(work, step.id, step.action) === "sent") work.stage = "wait";
      return;
    }
    const record = settled(work, step.id);
    if (!record) return;
    const result = outcome(step, record);
    if (result === "ok") {
      if (step.id === "start-incident") {
        work.stage = "order-send";
        return;
      }
      done(step);
      return;
    }
    const reason = failure(step, record);
    const decision = retryDecision(step, record, reason);
    if (!decision.again) {
      fail(step, reason);
      return;
    }
    job.retries[step.id] = (job.retries[step.id] ?? 0) + 1;
    job.retry = {
      step: step.id,
      line: retryLine(step, reason, job.retries[step.id] + 1, decision.reset),
    };
    delete job.requests[step.id];
    Object.assign(work, {
      stage: "pause",
      until: now() + RETRY_PAUSE_MS,
      next: decision.reset ? "reset-send" : "send",
    });
  }

  function resetStage(work) {
    if (now() < (work.until ?? 0)) return;
    if (work.stage === "reset-send") {
      if (submit(work, "reset", "live-stop") === "sent") work.stage = "reset-wait";
      return;
    }
    const record = settled(work, "reset");
    if (!record) return;
    if (record.status !== "completed" || record.result?.outcome !== "done") {
      fail(null, messages.reset_failed);
      return;
    }
    delete job.requests.reset;
    for (const id of RUN_STEPS) {
      delete job.requests[id];
      delete job.retries[id];
      job.done.delete(id);
    }
    delete job.requests["incident-order"];
    Object.assign(job, { run: null, phase: "setup" });
    job.work.live = null;
  }

  function orderStage(work) {
    const { step } = work;
    if (now() < (work.until ?? 0)) return;
    if (work.stage === "order-send") {
      if (submit(work, "incident-order", "live-checkout") === "sent") work.stage = "order-wait";
      return;
    }
    const record = settled(work, "incident-order");
    if (!record) return;
    if (record.status === "completed" && host.live === "incident") {
      done(step);
      return;
    }
    work.orders = (work.orders ?? 0) + 1;
    if (work.orders > RETRY_MAX) {
      fail(step, messages.order_not_tried, "manual");
      return;
    }
    delete job.requests["incident-order"];
    Object.assign(work, { stage: "order-send", until: now() + RETRY_PAUSE_MS });
  }

  function agentStage(work) {
    const { step } = work;
    if (!job.agent) {
      if (!use.comparison) {
        fail(step, messages.agent_unreachable);
        return;
      }
      const request = (job.requests.agent ??= randomUUID());
      if (!use.startAgent(request)) {
        fail(step, messages.agent_unreachable);
        return;
      }
      job.agent = request;
      return;
    }
    if (use.agentJob(job.agent).status !== "RUNNING" && !host.holdFastTrackAtAgent) done(step);
  }

  function lane(name) {
    if (job.status !== "running") return;
    let work = job.work[name];
    if (!work) {
      const step = steps.find((item) => item.lane === name && !job.done.has(item.id));
      if (!step) return;
      if (step.phase !== "setup" && job.phase !== "finish") return;
      if (!step.after.every((id) => job.done.has(id))) return;
      if (step.id === "finish" && host.holdFastTrackBeforeFinish) return;
      if (step.id === "solution-grader" && graderPassed()) {
        job.work[name] = { step };
        done(step);
        return;
      }
      work = job.work[name] = {
        step,
        stage: job.resetFirst && name === "live" ? "reset-send" : "send",
      };
      job.resetFirst = false;
    }
    if (work.step.id === "agent") agentStage(work);
    else if (work.stage.startsWith("order")) orderStage(work);
    else if (work.stage.startsWith("reset")) resetStage(work);
    else commandStage(work);
  }

  function tick() {
    use.advance();
    if (!job || job.status !== "running") {
      stopTimer();
      return;
    }
    for (const name of LANES) lane(name);
  }

  return {
    get job() {
      return job;
    },
    view,
    /** Starts the lab's job, or returns the running one. `before` names the steps the page's
     * own records showed done. */
    start(before) {
      if (job?.status === "running") return view();
      const running = ["started", "incident"].includes(host.live);
      const known = new Set(steps.map((step) => step.id));
      const kept = (before ?? []).filter((id) => known.has(id));
      job = {
        id: randomUUID(),
        status: "running",
        phase: "setup",
        run: running ? use.run() : null,
        started_at: use.at(),
        finished_at: null,
        owns: !running,
        before: kept,
        done: new Set(kept),
        agent: null,
        requests: {},
        retries: {},
        problem: null,
        note: null,
        retry: null,
        work: {},
        resetFirst: false,
      };
      if (steps.every((step) => step.phase !== "setup" || job.done.has(step.id)))
        job.phase = "finish";
      startTimer();
      return view();
    },
    /** Ends the job: no step starts after this; a command already sent goes on. */
    stop() {
      if (job && ["running", "stopped"].includes(job.status)) {
        save({
          status: "ended",
          finished_at: use.at(),
          problem: null,
          note: null,
          retry: null,
          work: {},
        });
        stopTimer();
      }
      return view();
    },
    /** Runs the step the job stopped at once more, with its attempts again. */
    retry(stepId) {
      const stopped = job?.status === "stopped" ? job.problem : null;
      const step = named(stepId ?? stopped?.step);
      // Only a failed or blocked step can be run again; the others need a new fast track or
      // are the participant's to do by hand.
      if (!stopped?.step || !step || !["failed", "blocked"].includes(stopped.kind)) return null;
      if (stepId && stepId !== stopped.step) return null;
      job.retries[step.id] = 0;
      delete job.requests[step.id];
      const decision = retryDecision(step, { result: null }, "");
      job.resetFirst = Boolean(decision.again && decision.reset);
      save({ status: "running", problem: null, finished_at: null, note: null, retry: null });
      startTimer();
      return view();
    },
    /** A command the host accepted: a reset or a start over that is not the job's own ends it,
     * as the real host does, so no step runs through it. */
    observe(action, requestId) {
      if (!job || !["running", "stopped"].includes(job.status)) return;
      if (!["live-stop", "start-over"].includes(action) || requestId === job.requests.reset) return;
      save({
        status: "ended",
        finished_at: use.at(),
        problem: null,
        note: null,
        retry: null,
        work: {},
      });
      stopTimer();
    },
    /** Moves the job on now, as the timer does: for a test that wants no wait. */
    tick,
  };
}
