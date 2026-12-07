import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  RUNBOOK_TAGS,
  bearingLeaks,
  choiceLeaks,
  choicesOf,
  contentWords,
  leaks,
  mentions,
  repairLeaks,
  stem,
  wrongFixLeaks,
} from "./answer-leaks.ts";
import { whatChanged } from "./lab-changes.ts";
import { LEARNING_CHECKS } from "./learning-checks.ts";
import { SKILL_FILL } from "./skill-fill.ts";
import { LAB_FOLDER, WEEK_IDS, type WeekId } from "./week.ts";

/** Lines that give an answer away and must be caught: the first version of the cards, the lines a
 * reviewer rejected, the possessive case that once slipped through, and two-word paraphrases. */
const MUST_CATCH: readonly (readonly [WeekId, string, string])[] = [
  ["superbowl", "card v1", "First, resume the consumer from its preserved slot."],
  ["superbowl", "card v1", "Then the export ends its transaction before VACUUM."],
  [
    "friday",
    "card v1",
    "New today: the blocker is protected work. Permission comes before interruption.",
  ],
  ["friday", "card v1", "New today: the proof must show the merchant was paid exactly once."],
  [
    "friday",
    "possessive",
    "Omar's checkout at one restaurant times out while another restaurant works",
  ],
  ["friday", "possessive", "Checkout at one restaurant times out while another restaurant works"],
  ["friday", "possessive", "One restaurant's checkout times out while another still works"],
  ["superbowl", "paraphrase", "Alex paid, but the kitchen never got the order"],
  [
    "friday",
    "rejected symptom",
    "Today one restaurant's checkout times out while another still works.",
  ],
  [
    "superbowl",
    "rejected symptom",
    "Paid orders stop reaching the kitchen, and a cleanup task falls behind.",
  ],
  ["friday", "two words", "Checkout waits behind a lock"],
  ["superbowl", "two words", "Each order gets one ticket"],
  [
    "superbowl",
    "paraphrase",
    "Orders get paid and confirmed, but the kitchen never gets the order",
  ],
  ["friday", "paraphrase", "Checkout waits and then times out while the database is idle"],
  ["superbowl", "paraphrase", "Restart it from the preserved slot position"],
  ["superbowl", "guess", "The consumer that forwards orders stopped on a new schema version"],
  ["friday", "guess", "A payout transaction holds the row and checkouts queue"],
  ["friday", "repair", "Ask the owner of the job first"],
  ["friday", "repair", "Never kill the job"],
];

/** Plain lines that must pass. */
const MUST_PASS: readonly (readonly [WeekId, string])[] = [
  ["friday", "Same six tasks as Wednesday."],
  ["friday", "Read your skill again when you start."],
  ["superbowl", "Your skill is what the agent reads."],
  ["friday", "Alex will report one of them."],
  ["superbowl", "Fixing one does not fix the other."],
];

const runbookTags = (lab: WeekId) => {
  const text = readFileSync(
    new URL(`../../../../labs/${LAB_FOLDER[lab]}/runbook.md`, import.meta.url),
    "utf8",
  );
  return [...new Set([...text.matchAll(/`?\[([a-z]+_[a-z_]+)\]`?/g)].map((match) => match[1]))];
};

describe("the leak detector's words", () => {
  it("gives every inflection one stem", () => {
    const same = [
      ["resume", "resumes", "resumed", "resuming"],
      ["drop", "drops", "dropped", "dropping"],
      ["release", "releases", "released", "releasing"],
      ["time", "times", "timed"],
      ["queue", "queues", "queued"],
      ["commit", "commits", "committed", "committing"],
      ["wait", "waits", "waited", "waiting"],
      ["get", "gets", "got"],
      ["retry", "retries", "retried", "retrying"],
      ["query", "queries", "queried"],
      ["hold", "holds", "held", "holding"],
      ["pay", "paid"],
    ];
    for (const group of same)
      assert.equal(new Set(group.map(stem)).size, 1, `${group.join(", ")}: ${group.map(stem)}`);
  });

  it("leaves no empty word behind a possessive or an apostrophe", () => {
    assert.ok(!contentWords("Omar's checkout, Alex’s order, don't").has(""));
    assert.deepEqual(
      [...contentWords("Omar's checkout")].sort(),
      [...contentWords("Omar checkout")].sort(),
    );
  });

  it("matches repair words as word starts, so skill is not kill", () => {
    assert.deepEqual(repairLeaks("friday", "your skill"), []);
    assert.deepEqual(repairLeaks("friday", "Read your skill, then act"), []);
    assert.ok(repairLeaks("friday", "kill the job").length > 0);
    assert.ok(repairLeaks("friday", "Killing it is not allowed").length > 0);
  });
});

describe("a word the labs' reasons use, in any inflection", () => {
  it("matches a term by word start or by stem, never by a letter inside a word", () => {
    assert.ok(mentions("A failed job is retried", "retry"));
    assert.ok(mentions("It retries each chunk", "retry"));
    assert.ok(mentions("The job was rolled back", "roll back"));
    assert.ok(mentions("They are rolling back the work", "rolled back"));
    assert.ok(!mentions("your skill", "kill"));
    assert.ok(!mentions("a rolled steel bar", "roll back"));
    assert.ok(!mentions("restart_lsn is the oldest WAL", "restart"));
    assert.ok(mentions("set lock_timeout to 2s", "lock_timeout"));
  });

  it("catches the bearing words in their past and plural forms", () => {
    assert.ok(bearingLeaks("friday", "A failed job is retried").length > 0);
    assert.ok(bearingLeaks("friday", "Its supervisor retries the chunk").length > 0);
    assert.ok(bearingLeaks("friday", "The lock is released when the job commits").length > 0);
    assert.ok(
      bearingLeaks("superbowl", "The old rows are kept until the snapshot ends").length > 0,
    );
    assert.deepEqual(bearingLeaks("friday", "In pg_stat_activity, the state is shown"), []);
  });

  it("catches the wrong repairs of every lab in the forms the options use", () => {
    const wrong: readonly (readonly [WeekId, string])[] = [
      ["midweek", "Grow the pool until checkouts fit"],
      ["midweek", "Restart the database"],
      ["midweek", "Make the connection pools bigger"],
      ["friday", "The work was rolled back"],
      ["friday", "Rolling back frees the lock"],
      ["friday", "End its session now"],
      ["superbowl", "Run VACUUM harder on the table"],
      ["superbowl", "The kitchen service crashed and needs a restart"],
    ];
    for (const [lab, line] of wrong) assert.ok(wrongFixLeaks(lab, line).length > 0, line);
  });
});

describe("every repair tag of every lab", () => {
  for (const lab of WEEK_IDS)
    it(`${lab}: the list holds exactly the runbook's tags`, () => {
      assert.deepEqual([...RUNBOOK_TAGS[lab]].sort(), runbookTags(lab).sort());
    });

  it("is caught in tag form and as words", () => {
    for (const lab of WEEK_IDS)
      for (const tag of RUNBOOK_TAGS[lab]) {
        const words = tag.split("_").join(" ");
        for (const form of [`[${tag}]`, tag, words, words.toUpperCase(), tag.replace(/_/g, "-")])
          assert.ok(choiceLeaks(lab, `Today: ${form}.`).length > 0, `${lab}: ${form}`);
      }
  });
});

/** Wrong picks that are not repairs (who acts, what is confirmed, what is observed), so no word
 * of a fact could make them sound right. Every other wrong pick must be caught as a wrong fix. */
const NOT_REPAIRS = new Set([
  "the pinned-sessions graph drops",
  "one service restarts",
  "recycle anyway",
  "the first service confirms",
  "nothing; right away",
  "save the configuration",
  "a permitted owner, the ETA recompute",
  "an owner you cannot identify",
  "the agent",
  "the kitchen owner",
  "resume anyway",
]);

describe("the corpus", () => {
  it("reads a non-empty list of choices for every lab, with a named choice from each", () => {
    for (const lab of WEEK_IDS) assert.ok(choicesOf(lab).length >= 9, lab);
    assert.ok(
      choicesOf("midweek").includes(
        "Remove the session-level SET from both services, then recycle connections",
      ),
    );
    assert.ok(
      choicesOf("midweek").includes(
        "the release added a setting that ties up RDS Proxy connections",
      ),
    );
    assert.ok(
      choicesOf("friday").includes("Ask the payout job's owner to checkpoint and commit its work"),
    );
    assert.ok(
      choicesOf("superbowl").includes("Repair the consumer and resume from the preserved slot"),
    );
  });

  it("catches every wrong repair option of every lab as a wrong fix", () => {
    for (const lab of WEEK_IDS) {
      const wrong = [
        ...LEARNING_CHECKS[lab]
          .filter((check) => check.kind === "choose")
          .flatMap((check) => check.options.filter((_, at) => at !== check.correct)),
        ...SKILL_FILL[lab].steps.flatMap((step) =>
          step.blanks.flatMap((blank) => blank.options.slice(1).map(([text]) => ({ text }))),
        ),
      ].map((option) => option.text);
      assert.ok(wrong.length >= 4, lab);
      for (const text of wrong)
        if (!NOT_REPAIRS.has(text))
          assert.ok(wrongFixLeaks(lab, text).length > 0, `${lab}: ${text}`);
    }
  });

  it("reads every choice of the lab, Evaluate's guesses included", () => {
    assert.ok(choicesOf("superbowl").includes("from the preserved slot position"));
    assert.ok(choicesOf("friday").includes("Aurora has run out of connections"));
    for (const lab of WEEK_IDS)
      for (const choice of choicesOf(lab))
        if (contentWords(choice).size >= 2) assert.ok(leaks(lab, choice).length > 0, choice);
  });

  for (const [lab, kind, line] of MUST_CATCH)
    it(`catches (${kind}) ${lab}: ${line}`, () => {
      assert.ok(leaks(lab, line).length > 0, line);
    });

  for (const [lab, line] of MUST_PASS)
    it(`passes ${lab}: ${line}`, () => {
      assert.deepEqual(leaks(lab, line), [], line);
    });
});

describe("the What changed cards give nothing away", () => {
  for (const lab of ["friday", "superbowl"] as const)
    it(`${lab}: no line hints at a symptom, a repair, its order or a proof`, () => {
      const lines = whatChanged(lab)!.lines;
      assert.ok(lines.length >= 2);
      for (const line of lines) assert.deepEqual(leaks(lab, line), [], `${lab}: ${line}`);
    });
});
