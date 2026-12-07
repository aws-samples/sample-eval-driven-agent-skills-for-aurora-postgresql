import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  DIAGNOSIS_STEM,
  GUESS_OPTIONS,
  diagnosisKey,
  diagnosisReady,
  blurIsUsers,
  canSaveGuess,
  forgetGuessAfterStartOver,
  guessClue,
  guessCommitted,
  guessCommittedKey,
  startOverSeenKey,
} from "./diagnosis";
import type { JournalRecord } from "./lab-actions";
import type { LiveRunView } from "./live-run";
import { WEEK, WEEK_IDS } from "./week";

describe("the one-sentence diagnosis", () => {
  it("opens each lab's sentence with what that lab's customer sees", () => {
    assert.equal(DIAGNOSIS_STEM.midweek, "I think checkout fails because");
    assert.equal(DIAGNOSIS_STEM.friday, "I think checkout fails because");
    assert.equal(DIAGNOSIS_STEM.superbowl, "I think the kitchen gets no ticket because");
  });

  it("counts a sentence of three words or more as written", () => {
    assert.equal(diagnosisReady("pinned sessions starve"), true);
    assert.equal(diagnosisReady("  the Proxy budget is exhausted by the menu app service  "), true);
    for (const short of ["", "   ", "Proxy", "Proxy pinning"])
      assert.equal(diagnosisReady(short), false, JSON.stringify(short));
  });
});

const viewWith = (start: unknown): LiveRunView => ({
  state: "ok",
  status: {
    lab: "friday",
    run_id: null,
    state: "incident",
    started_at: null,
    expires_at: null,
    deadline_verb: "finish",
    deadline_at: null,
    incident_established: true,
    recovered: null,
    observed_at: "2026-10-13T10:00:00+00:00",
    start,
  } as never,
});

describe("the guess before the comparison", () => {
  it("offers three options per lab, the real mechanism never first and nothing duplicated", () => {
    for (const lab of WEEK_IDS) {
      const options = GUESS_OPTIONS[lab];
      assert.equal(new Set(options).size, 3, lab);
      assert.ok(
        options.every((option) => diagnosisReady(option)),
        lab,
      );
      assert.ok(
        options.every((option) => !/[.!?]$/.test(option)),
        `${lab}: fills a sentence`,
      );
    }
    assert.match(GUESS_OPTIONS.midweek[1], /RDS Proxy/);
    assert.match(GUESS_OPTIONS.friday[1], /row/);
    assert.match(GUESS_OPTIONS.superbowl[1], /schema version/);
  });

  it("falls back to the scenario card's symptom when the run observed nothing", () => {
    for (const lab of WEEK_IDS) {
      const clue = guessClue(lab, { state: "reading" });
      assert.ok(clue.includes(WEEK[WEEK_IDS.indexOf(lab)].scenario_card.symptom), lab);
    }
    assert.equal(
      guessClue("friday", { state: "unavailable" }).includes("Your run observed"),
      false,
    );
  });

  it("builds the clue from the conditions the run recorded as met, with its own numbers", () => {
    const clue = guessClue(
      "friday",
      viewWith({
        outcome: "established",
        observed_at: "2026-10-13T10:00:00+00:00",
        stages: [
          {
            id: "symptoms",
            started_at: "2026-10-13T09:58:00+00:00",
            finished_at: "2026-10-13T10:00:00+00:00",
            limit_seconds: null,
            observed: {},
            conditions: [
              { id: "failures", met: true, observed: { failed: 4, checkouts: 5 } },
              { id: "control", met: true, observed: { committed: 5, checkouts: 5 } },
              { id: "duration", met: false, observed: { seconds: 12 } },
            ],
          },
        ],
      }),
    );
    assert.match(clue, /^Your run observed: Red Hook Wings checkouts fail\. 4 of 5 failed\./);
    assert.match(clue, /Canal Dumpling keeps committing\. 5 of 5 committed\./);
    assert.doesNotMatch(clue, /12/);
  });

  it("reads a bare duration as the label's measurement, not a fragment", () => {
    const clue = guessClue(
      "midweek",
      viewWith({
        outcome: "established",
        observed_at: "2026-10-13T10:00:00+00:00",
        stages: [
          {
            id: "symptoms",
            started_at: "2026-10-13T09:58:00+00:00",
            finished_at: "2026-10-13T10:00:00+00:00",
            limit_seconds: null,
            observed: {},
            conditions: [{ id: "duration", met: true, observed: { seconds: 96 } }],
          },
        ],
      }),
    );
    assert.equal(
      clue,
      "Your run observed: The application release runs for a minute (observed 96 s).",
    );
  });
});

describe("the clue's place", () => {
  const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
  it("is folded behind Show a clue, in every lab, until it is pressed", () => {
    const controls = read("../../components/ops/live-comparison-controls.tsx");
    assert.doesNotMatch(controls, /guessClue\(/, "the card never writes the clue out itself");
    assert.match(controls, /<GuessClue lab=\{scenario\} live=\{live\} \/>/);
    const clue = read("../../components/ops/guess-clue.tsx");
    assert.match(clue, /useState\(false\)/, "folded to begin with");
    assert.match(clue, /Show a clue/);
    assert.match(clue, /aria-expanded=\{shown\}/, "the button reports whether the clue is open");
    assert.match(clue, /aria-controls=\{clueId\}/, "and names the clue it controls");
    assert.match(clue, /setShown\(!shown\)/, "pressing it again hides the clue");
    assert.ok(
      clue.indexOf("Show a clue") < clue.indexOf("guessClue(lab, live)"),
      "the button comes first, and only pressing it reaches the clue",
    );
  });
  it("is the same sentence once shown, from the run's own record", () => {
    for (const lab of WEEK_IDS)
      assert.match(guessClue(lab, { state: "reading" }), /^The customer's report: /);
  });
});

describe("a guess after a Start over typed in the terminal", () => {
  const record = (name: string, argv: string[], outcome = "done") =>
    ({ name, argv, outcome }) as unknown as JournalRecord;
  const startOver = (name: string) => record(name, ["start-over", "friday"]);
  const store = (initial: Record<string, string> = {}) => {
    const data = new Map(Object.entries(initial));
    return Object.assign(data, {
      getItem: (key: string) => data.get(key) ?? null,
      setItem: (key: string, value: string) => void data.set(key, value),
      removeItem: (key: string) => void data.delete(key),
    });
  };
  const GUESS = { [diagnosisKey("friday")]: "a payout holds the row" };

  it("is forgotten when the journal gains a Start over this browser had not read", () => {
    const kept = store({ ...GUESS, [startOverSeenKey("friday")]: "" });
    assert.equal(forgetGuessAfterStartOver("friday", [startOver("a.json")], kept), true);
    assert.equal(kept.getItem(diagnosisKey("friday")), null);
    assert.equal(kept.getItem(startOverSeenKey("friday")), "a.json");
  });

  it("is forgotten again for a second Start over, whose journal replaced the first", () => {
    const kept = store({ ...GUESS, [startOverSeenKey("friday")]: "a.json" });
    assert.equal(forgetGuessAfterStartOver("friday", [startOver("b.json")], kept), true);
    assert.equal(kept.getItem(diagnosisKey("friday")), null);
  });

  it("forgets the committed guess too, so the quotes close again for the fresh files", () => {
    const kept = store({
      ...GUESS,
      [guessCommittedKey("friday")]: "checkouts queue behind a payout",
      [startOverSeenKey("friday")]: "",
    });
    assert.equal(forgetGuessAfterStartOver("friday", [startOver("a.json")], kept), true);
    assert.equal(kept.getItem(guessCommittedKey("friday")), null);
  });

  it("stays when the Start over was already read, or none is listed, or the first read finds one", () => {
    const read = store({ ...GUESS, [startOverSeenKey("friday")]: "a.json" });
    assert.equal(forgetGuessAfterStartOver("friday", [startOver("a.json")], read), false);
    assert.equal(forgetGuessAfterStartOver("friday", [], read), false, "an empty read");
    const other = [record("c.json", ["live", "friday", "stop"])];
    assert.equal(forgetGuessAfterStartOver("friday", other, read), false, "another command");
    const failed = [record("d.json", ["start-over", "friday"], "stopped")];
    assert.equal(forgetGuessAfterStartOver("friday", failed, read), false, "a refused one");
    const first = store({ ...GUESS });
    assert.equal(forgetGuessAfterStartOver("friday", [startOver("a.json")], first), false);
    assert.equal(first.getItem(diagnosisKey("friday")), GUESS[diagnosisKey("friday")]);
    assert.equal(first.getItem(startOverSeenKey("friday")), "a.json");
  });
});

describe("a committed guess", () => {
  it("is a finished sentence of three words or more, never a half-typed one", () => {
    assert.equal(guessCommitted(null), false);
    assert.equal(guessCommitted(""), false);
    assert.equal(guessCommitted("the pools"), false);
    assert.equal(guessCommitted("the pools are too small"), true);
    for (const lab of WEEK_IDS)
      for (const option of GUESS_OPTIONS[lab]) assert.equal(guessCommitted(option), true, option);
  });

  it("is kept per lab in this browser", () => {
    assert.notEqual(guessCommittedKey("midweek"), guessCommittedKey("friday"));
    assert.notEqual(guessCommittedKey("friday"), diagnosisKey("friday"));
  });
});

describe("a blur is the participant's only while the box is genuinely visible", () => {
  const visible = { connected: true, inClosedDetails: false, boxes: 1, visible: true };

  it("counts a blur of a box on screen, with or without checkVisibility", () => {
    assert.equal(blurIsUsers(visible), true);
    assert.equal(blurIsUsers({ ...visible, visible: null }), true);
  });

  it("does not count the blur a fold causes: a box inside a closed details keeps its layout box", () => {
    // Chromium keeps one layout box for content in a closed details, so counting boxes alone says
    // "on screen"; the closed details and checkVisibility say otherwise.
    const folded = { connected: true, inClosedDetails: true, boxes: 1, visible: false };
    assert.equal(blurIsUsers(folded), false);
    assert.equal(blurIsUsers({ ...folded, visible: null }), false, "no checkVisibility");
    assert.equal(blurIsUsers({ ...visible, visible: false }), false, "checkVisibility alone");
    assert.equal(blurIsUsers({ ...visible, inClosedDetails: true }), false, "the details alone");
  });

  it("does not count a box that is out of the page or has no box", () => {
    assert.equal(blurIsUsers({ ...visible, connected: false }), false);
    assert.equal(blurIsUsers({ ...visible, boxes: 0 }), false);
  });
});

describe("when Save my guess is offered", () => {
  it("is enabled for a sentence of three words that is not saved yet", () => {
    assert.equal(canSaveGuess("the pools are too small", false), true);
  });

  it("is not offered for a short sentence, or once the guess is saved", () => {
    assert.equal(canSaveGuess("the pools", false), false);
    assert.equal(canSaveGuess("", false), false);
    assert.equal(canSaveGuess("the pools are too small", true), false);
  });
});
