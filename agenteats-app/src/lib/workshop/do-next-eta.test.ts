import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  afterRepair,
  doNext,
  etaKnownOnRun,
  etaOnRun,
  etaRun,
  keepEtaStarts,
  settledIn,
  type LabFacts,
} from "./do-next";
import { guidedPlan, stepMarks } from "./guided-cards";
import type { JournalRecord } from "./lab-actions";
import { cardById, commandArgv } from "./lab-cards";
import { SETTLED_GRACE_MS, withSettled } from "./lab-records";
import type { LiveRun } from "./live-run";
import type { StepId, StepState } from "./steps";

/* Friday's advanced ETA track: a run started with `inject --blocker eta` has no settlement
 * blocker, so Operate offers the permitted termination, then the order, then Finish and
 * reconcile (event walk, 22 November 2026: the main card kept offering the refused termination
 * and no Try order again or Finish ever appeared). */

const RUN = "friday-20261007T120000Z-0a1b2c3d";
const incident: LiveRun = {
  lab: "friday",
  run_id: RUN,
  state: "incident",
  started_at: "2026-10-07T12:00:00+00:00",
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: true,
  recovered: null,
  observed_at: "2026-10-07T12:00:00+00:00",
};
const ALL_DONE = Object.fromEntries(
  ["impact", "skill", "evaluate", "prove", "operate", "return"].map((step) => [step, "done"]),
) as Record<StepId, StepState>;

function at(journal: readonly JournalRecord[]): LabFacts {
  return {
    lab: "friday",
    steps: { ...ALL_DONE, operate: null, return: null },
    relay: true,
    editor: true,
    customer: {
      lab: "friday",
      live: incident,
      checkout: null,
      attempts: [],
      controls_enabled: true,
      job: null,
    },
    live: incident,
    learning: null,
    journal,
    files: {},
    filesReadable: true,
    skillLint: null,
    diagnosis: false,
    comparison: "done",
    receipt: "none",
  };
}

function ran(cardId: string, started: string, finished: string, runId = RUN): JournalRecord {
  return {
    name: `${started.replace(/\D/g, "")}Z-${"a".repeat(12)}.json`,
    request_id: null,
    argv: commandArgv(cardById("friday", cardId)),
    locked: true,
    started_at: `2026-10-07T${started}+00:00`,
    finished_at: `2026-10-07T${finished}+00:00`,
    exit_code: 0,
    outcome: "done",
    stop: null,
    policy_refusal: null,
    summary: {},
    files: [],
    files_omitted: 0,
    policy: [],
    run_id: runId,
  };
}

const label = (next: ReturnType<typeof doNext>) =>
  next.kind === "card" ? `${next.card.id}${next.filled ? " (filled)" : ""}` : next.kind;

const started = ran("start-incident-eta", "12:02:00", "12:03:00");
const terminated = ran("terminate-eta", "12:05:00", "12:05:05");
const retried = ran("order-after-repair", "12:06:00", "12:06:10");
const plan = (journal: readonly JournalRecord[]) => guidedPlan(at(journal), "operate");

describe("Operate on a Friday run started with the ETA blocker", () => {
  it("knows the run from the journal's inject --blocker eta record", () => {
    assert.equal(etaRun("friday", [started], RUN), true);
    assert.equal(etaRun("friday", [started], "friday-20261001T120000Z-ffffffff"), false);
    assert.equal(etaRun("friday", [], RUN), false);
    assert.equal(etaRun("friday", [started], null), false);
  });

  it("offers the permitted termination first, never the settlement path's cards", () => {
    assert.equal(label(doNext(at([started]), "operate")), "terminate-eta (filled)");
    const first = plan([started]);
    assert.equal(first["terminate-eta"], "current");
    assert.equal(first["try-terminate"], "hidden");
    assert.equal(first.checkpoint, "hidden");
    assert.equal(first["order-after-repair"], "hidden");
    assert.equal(first.contain, "optional");
  });

  it("offers Try order again once the termination ran on this run, then Finish", () => {
    assert.equal(
      label(doNext(at([started, terminated]), "operate")),
      "order-after-repair (filled)",
    );
    const ordering = plan([started, terminated]);
    assert.equal(ordering["terminate-eta"], "done");
    assert.equal(ordering["order-after-repair"], "current");
    assert.equal(ordering["try-terminate"], "hidden");
    assert.equal(ordering.checkpoint, "hidden");
    assert.equal(label(doNext(at([started, terminated, retried]), "operate")), "finish (filled)");
  });

  it("does not count an order placed before the termination as the retry", () => {
    const early = ran("order-after-repair", "12:04:00", "12:04:10");
    const journal = [started, early, terminated];
    assert.equal(label(doNext(at(journal), "operate")), "order-after-repair (filled)");
    const card = cardById("friday", "order-after-repair");
    assert.equal(afterRepair("friday", card, journal, early), null);
    assert.equal(afterRepair("friday", card, [started, terminated, retried], retried), retried);
  });

  it("judges the retry on the route the run is known to take, not only the journal's", () => {
    // The host names the ETA route though the inject has left the journal's newest records.
    const card = cardById("friday", "order-after-repair");
    const journal = [terminated, retried];
    assert.equal(afterRepair("friday", card, journal, retried), null, "the journal alone: core");
    assert.equal(afterRepair("friday", card, journal, retried, true), retried);
    assert.equal(afterRepair("friday", card, [started, terminated, retried], retried, false), null);
  });

  it("says nothing of the route while the run is unknown, so afterRepair asks the journal", () => {
    const loading = { ...at([started]), live: null, customer: null };
    assert.equal(etaOnRun(loading), false, "no run, so no route on screen");
    assert.equal(etaKnownOnRun(loading), null, "but not a known core route");
    assert.equal(etaKnownOnRun(at([started])), true);
    assert.equal(etaKnownOnRun(at([])), false);
    const card = cardById("friday", "order-after-repair");
    assert.equal(
      afterRepair("friday", card, [started, terminated, retried], retried, etaOnRun(loading)),
      null,
      "the old answer, false while loading, read the core route",
    );
    assert.equal(
      afterRepair("friday", card, [started, terminated, retried], retried, etaKnownOnRun(loading)),
      retried,
      "the journal's ETA route holds while the live status loads",
    );
  });

  it("ignores a termination recorded on an earlier run", () => {
    const earlier = ran(
      "terminate-eta",
      "11:05:00",
      "11:05:05",
      "friday-20261001T120000Z-ffffffff",
    );
    assert.equal(label(doNext(at([earlier, started]), "operate")), "terminate-eta (filled)");
  });

  it("counts the termination in place of the settlement path's two steps", () => {
    const own = { card: "terminate-eta", view: "current" } as const;
    assert.deepEqual(stepMarks("friday", "operate", plan([started]), own, true), [
      "now",
      "todo",
      "todo",
    ]);
    assert.deepEqual(stepMarks("friday", "operate", plan([started, terminated]), undefined, true), [
      "done",
      "now",
      "todo",
    ]);
  });

  it("starts no ETA run from an inject that was refused or failed", () => {
    for (const outcome of ["refused", "failed", "not_passed"] as const) {
      const failed = { ...started, outcome };
      assert.equal(etaRun("friday", [failed], RUN), false, outcome);
      assert.equal(label(doNext(at([failed]), "operate")), "try-terminate (filled)", outcome);
      assert.equal(plan([failed])["terminate-eta"], "hidden", outcome);
    }
  });

  it("reads the inject exactly as the event wrote it, with --expected-run", () => {
    const event = {
      ...started,
      run_id: "friday-20261122T161752Z-d495b332",
      argv: [
        "live",
        "friday",
        "inject",
        "--blocker",
        "eta",
        "--expected-run",
        "friday-20261122T161752Z-d495b332",
      ],
    };
    assert.equal(etaRun("friday", [event], event.run_id), true);
    assert.equal(etaRun("friday", [event], RUN), false);
  });

  it("keeps the route when a later read no longer lists the inject", () => {
    // The page's copies (`keepEtaStarts`, run on every read by `useLabWorkRead`) hold the
    // finished inject, and `withSettled` adds it back to a journal whose newest-records listing
    // has dropped it, so the route does not flip to the settlement path.
    const first = keepEtaStarts("friday", [], { journal: [started], whole: false }, 0, 1_000);
    assert.deepEqual(
      first.map((copy) => copy.record),
      [started],
    );
    const truncated = [terminated];
    assert.equal(label(doNext(at(truncated), "operate")), "try-terminate (filled)");
    const later = keepEtaStarts("friday", first, { journal: truncated, whole: false }, 2_000);
    assert.equal(later, first);
    const merged = withSettled(
      truncated,
      later.map((copy) => copy.record),
    );
    assert.equal(label(doNext(at(merged), "operate")), "order-after-repair (filled)");
    // The same read again adds nothing, and a refused inject is never kept.
    const again = keepEtaStarts("friday", first, { journal: [started], whole: false }, 2_000);
    assert.equal(again, first);
    const refused = [{ ...started, outcome: "refused" as const }];
    assert.deepEqual(keepEtaStarts("friday", [], { journal: refused, whole: false }, 0), []);
    // A whole listing that lacks it belongs to a replaced journal: the copy goes after the grace.
    const replaced = { journal: truncated, whole: true };
    assert.deepEqual(keepEtaStarts("friday", first, replaced, 1_000 + 2 * SETTLED_GRACE_MS), []);
  });

  it("prefers the blocker the host's live status names over the journal", () => {
    // A page that loads after the inject scrolled out of the journal's newest records, with no
    // copy of it, still knows the run's route from the run's own files.
    assert.equal(etaRun("friday", [], RUN, "eta"), true);
    assert.equal(etaRun("friday", [], RUN, "settlement"), false);
    assert.equal(etaRun("friday", [started], RUN, "settlement"), false);
    assert.equal(etaRun("friday", [started], RUN, "eta"), true);
    // A host that names none (an older one, or an incident not yet established) leaves the journal.
    assert.equal(etaRun("friday", [started], RUN, null), true);
    assert.equal(etaRun("friday", [started], RUN, undefined), true);
    assert.equal(etaRun("friday", [], RUN, null), false);
    assert.equal(etaRun("friday", [], null, "eta"), false);
  });

  it("offers the ETA route from the live status alone", () => {
    const facts = at([]);
    const named = { ...facts, live: { ...incident, blocker: "eta" as const } };
    assert.equal(etaOnRun(named), true);
    assert.equal(label(doNext(named, "operate")), "terminate-eta (filled)");
    assert.equal(etaOnRun(facts), false);
    const customer = {
      ...facts,
      live: null,
      customer: { ...facts.customer!, live: { ...incident, blocker: "eta" as const } },
    };
    assert.equal(etaOnRun(customer), true);
  });

  it("keeps each lab's copies apart, so a page that moves between labs loses none", () => {
    const friday = keepEtaStarts("friday", [], { journal: [started], whole: false }, 0, 1_000);
    const held = settledIn({}, "friday", () => friday);
    const away = settledIn(held, "midweek", (copies) => [...copies, { record: terminated, at: 5 }]);
    assert.deepEqual(away.friday, friday, "the other lab's work leaves Friday's copies alone");
    assert.equal(away.midweek?.length, 1);
    const back = settledIn(away, "friday", (copies) =>
      keepEtaStarts("friday", copies, { journal: [terminated], whole: false }, 2_000),
    );
    assert.equal(back, away, "a read that changes nothing returns the same object");
    assert.equal(
      etaRun(
        "friday",
        withSettled(
          [terminated],
          (back.friday ?? []).map((copy) => copy.record),
        ),
        RUN,
      ),
      true,
      "back on Friday the run's route holds",
    );
    assert.deepEqual(
      settledIn({}, "friday", () => []),
      {},
      "nothing held, nothing added",
    );
  });

  it("shows Start the ETA incident done on an ETA run, optional otherwise", () => {
    assert.equal(guidedPlan(at([started]), "impact")["start-incident-eta"], "done");
    const core = guidedPlan({ ...at([]), recoveredBefore: true }, "impact");
    assert.equal(core["start-incident-eta"], "optional");
  });

  it("leaves the settlement path as it was on a run without the ETA blocker", () => {
    assert.equal(label(doNext(at([]), "operate")), "try-terminate (filled)");
    const core = plan([]);
    assert.equal(core["try-terminate"], "current");
    assert.equal(core["terminate-eta"], "hidden");
    assert.deepEqual(
      stepMarks("friday", "operate", core, { card: "try-terminate", view: "current" }),
      ["now", "todo", "todo", "todo"],
    );
  });
});
