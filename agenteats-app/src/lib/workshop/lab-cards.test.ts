import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import {
  currentArgv,
  cardForAction,
  codeSpans,
  commandArgv,
  EDIT_FILE,
  findCard,
  labCards,
  parseCards,
  shown,
  stepOf,
  taskCards,
  UNLOCKS,
  unlockedFrom,
  waiting,
} from "./lab-cards";
import { STEP_IDS } from "./steps";
import { WEEK_IDS, cliLab } from "./week";

const SRC = fileURLToPath(new URL("../../", import.meta.url));
const MIDWEEK = fileURLToPath(
  new URL("../../../../labs/01-midweek-munch/actions.json", import.meta.url),
);
/** The exercises each lab locks, and the card that must hold the locked content (phase 3). */
const GUARDS = [
  ["freeze", "after_freeze"],
  ["check-grader", "after_first_calibration"],
  ["fix-grader", "after_grader_passes"],
] as const;

/** Every file the app builds from: src/ (tests left out), the server routes and the build
 * configuration at the app's root. */
const APP = fileURLToPath(new URL("../../../", import.meta.url));
const BUILT = /\.(?:tsx?|jsx?|mjs|cjs|json|css)$/;
const CONFIGS = [/^vite\.config\./, /^app\.config\./, /^nitro\.config\./];

function walk(folder: string): string[] {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name);
    if (statSync(path).isDirectory()) return walk(path);
    return BUILT.test(name) && !/\.test\.[a-z]+$/.test(name) ? [path] : [];
  });
}

function built(): string[] {
  const configs = readdirSync(APP).filter((name) => CONFIGS.some((rule) => rule.test(name)));
  const pwa = join(APP, "scripts", "pwa-plugin.mjs");
  return [
    ...walk(SRC),
    ...(existsSync(join(APP, "server")) ? walk(join(APP, "server")) : []),
    ...configs.map((name) => join(APP, name)),
    pwa,
  ];
}

/** A string, template, glob or URL that reaches a lab's solution folder: `labs/<name>/reference`,
 * `labs/*` or `labs/**` followed by `reference`, or a glob over every lab. */
const REACHES_REFERENCE = /labs\/(?:[^/\s"'`]*\/)*reference\b|labs\/\*\*/;

/** The one place the app already bundles a solution file: the reference `SKILL.md` that the
 * Skill tile folds away until the participant has made their own assessment (week-support.tsx).
 * Only these literals are exempt, so a glob for `grader.py` in the same file still fails. */
const EXEMPT: Record<string, readonly string[]> = {
  "src/components/ops/week-support.tsx": [
    "../../../../labs/*/reference/SKILL.md",
    "/labs\\/([^/]+)\\/reference\\/SKILL\\.md$/",
  ],
};

function reachesReference(text: string, file = ""): boolean {
  for (const literal of EXEMPT[file] ?? []) text = text.replaceAll(literal, "");
  return REACHES_REFERENCE.test(text);
}

describe("the cards", () => {
  it("reads every lab's cards: 28 for Midweek, 32 for Friday and 31 for Sunday", () => {
    assert.deepEqual(
      WEEK_IDS.map((lab) => labCards(lab).length),
      [28, 32, 31],
    );
  });

  it("puts every card in one of the six tasks, never going back a task", () => {
    for (const lab of WEEK_IDS) {
      const steps = labCards(lab).map((card) => STEP_IDS.indexOf(stepOf(card)));
      assert.ok(
        steps.every((step, index) => step >= 0 && (index === 0 || step >= steps[index - 1])),
        lab,
      );
      assert.deepEqual([...new Set(steps)], [0, 1, 2, 3, 4, 5], `${lab}: every task has cards`);
    }
  });

  it("keeps the advanced track out of a task's core cards", () => {
    assert.deepEqual(
      taskCards("friday", "operate", "advanced").map((card) => card.id),
      ["contain", "terminate-eta"],
    );
    assert.ok(taskCards("friday", "operate").every((card) => card.track === "core"));
  });

  it("refuses a file that names another lab, or a key or unlock the schema does not know", () => {
    const raw = JSON.parse(readFileSync(MIDWEEK, "utf8"));
    assert.equal(parseCards("midweek", raw).length, 28);
    assert.throws(() => parseCards("friday", raw), /name midweek/);
    const extra = structuredClone(raw);
    extra.cards[0].colour = "orange";
    assert.throws(() => parseCards("midweek", extra));
    const unknown = structuredClone(raw);
    unknown.cards[0].facts[0].unlock = "later";
    assert.throws(() => parseCards("midweek", unknown));
  });

  it("cites a solution or full rubric only behind an unlock, and repeats no card id", () => {
    const raw = JSON.parse(readFileSync(MIDWEEK, "utf8"));
    const answer = { path: "labs/01-midweek-munch/reference/grader.py" };
    const rubric = { path: "workshop/skill-study/midweek-pinning-rubric.json" };
    for (const source of [answer, rubric]) {
      const card = structuredClone(raw);
      card.cards[0].sources.push(source);
      assert.throws(() => parseCards("midweek", card), /unlock/, "a card-level source");
      const open = structuredClone(raw);
      open.cards[0].deeper[0].sources.push(source);
      delete open.cards[0].deeper[0].unlock;
      assert.throws(() => parseCards("midweek", open), /unlock/, "an unlocked paragraph");
      const locked = structuredClone(raw);
      locked.cards[0].deeper[0].sources.push(source);
      locked.cards[0].deeper[0].unlock = "after_grader_passes";
      locked.cards[0].deeper.push({ text: "Open.", sources: locked.cards[0].sources });
      assert.equal(parseCards("midweek", locked).length, 28, "behind an unlock");
    }
    const twice = structuredClone(raw);
    twice.cards[1].id = twice.cards[0].id;
    assert.throws(() => parseCards("midweek", twice), /twice/);
  });

  it("names each relay action's words as its journal record's argv begins", () => {
    assert.deepEqual(commandArgv(findCard("midweek", "fix-services")!), [
      "live",
      "midweek",
      "configure",
      "--services",
      "both",
    ]);
    assert.deepEqual(commandArgv(findCard("friday", "decide")!), ["loop", "friday", "decide"]);
    assert.deepEqual(commandArgv(findCard("midweek", "write-skill")!), []);
  });

  it("finds the card each relay action belongs to, in its own lab only", () => {
    assert.equal(cardForAction("friday", "live-terminate-settlement")?.id, "try-terminate");
    assert.equal(cardForAction("midweek", "live-terminate-settlement"), undefined);
  });

  it("names the file of every edit card", () => {
    for (const lab of WEEK_IDS)
      for (const card of labCards(lab).filter((item) => item.kind === "edit"))
        assert.ok(EDIT_FILE[card.id], `${lab} ${card.id}`);
  });

  it("splits a card's text into prose and code spans", () => {
    assert.deepEqual(codeSpans("Run `lint` now, then `check`."), [
      { text: "Run ", code: false },
      { text: "lint", code: true },
      { text: " now, then ", code: false },
      { text: "check", code: true },
      { text: ".", code: false },
    ]);
  });
});

describe("no early answers", () => {
  it("shows a locked fact or paragraph only once its own condition holds", () => {
    for (const lab of WEEK_IDS)
      for (const card of labCards(lab)) {
        const items = [...card.facts, ...card.deeper];
        const locked = items.filter((item) => item.unlock);
        assert.equal(shown(items, new Set()).length, items.length - locked.length, card.id);
        for (const unlock of UNLOCKS) {
          const opened = shown(items, new Set([unlock]));
          for (const item of locked) assert.equal(opened.includes(item), item.unlock === unlock);
        }
        assert.deepEqual(
          waiting(items, new Set()).sort(),
          [...new Set(locked.map((item) => item.unlock!))].sort(),
        );
      }
  });

  it("opens each condition from the participant's own records alone", () => {
    const none = { frozen: false, checked: false, graderPassed: false };
    assert.deepEqual([...unlockedFrom(none)], []);
    assert.deepEqual([...unlockedFrom({ ...none, frozen: true })], ["after_freeze"]);
    assert.deepEqual([...unlockedFrom({ ...none, checked: true })], ["after_first_calibration"]);
    assert.deepEqual([...unlockedFrom({ ...none, graderPassed: true })], ["after_grader_passes"]);
  });

  it("keeps the rubric line, the grader's lesson and its solution locked in every lab", () => {
    for (const lab of WEEK_IDS)
      for (const [id, unlock] of GUARDS) {
        const card = findCard(lab, id)!;
        assert.ok(
          [...card.facts, ...card.deeper].some((item) => item.unlock === unlock),
          `${lab} ${id}`,
        );
      }
  });

  it("names a lab's solution folder in no file the app builds from", () => {
    const found = built()
      .filter((file) => reachesReference(readFileSync(file, "utf8"), relative(APP, file)))
      .map((file) => relative(APP, file));
    assert.deepEqual(found, []);
    assert.ok(built().length > 100, "the scan reads the app's sources");
  });

  it("loads the reference answer lazily, only after the participant chooses to show it", () => {
    const source = readFileSync(join(APP, "src/components/ops/week-support.tsx"), "utf8");
    const glob = /import\.meta\.glob<string>\(\s*"[^"]*\/reference\/SKILL\.md",\s*\{[^}]*\}/.exec(
      source,
    );
    assert.ok(glob, "the reference glob is present");
    assert.match(
      glob[0],
      /query: "\?url&no-inline"/,
      "only asset URLs can enter the initial bundle",
    );
    assert.match(source, /async function reveal\(\)[^}]+await fetch\(url\)/);
    assert.match(source, /onClick=\{\(\) => void reveal\(\)\}/);
  });

  it("sees an import, a glob and a URL that reach a solution folder", () => {
    for (const line of [
      'import g from "../../../labs/02-friday-frenzy/reference/grader.py?raw";',
      'const all = import.meta.glob("../../../labs/*/reference/*");',
      'new URL("../../../labs/02-friday-frenzy/reference/grader.py", import.meta.url)',
      "const path = `../labs/${lab}/reference/grader.py`;",
      'import.meta.glob("../../../labs/**/*.py")',
    ])
      assert.ok(reachesReference(line), line);
    for (const line of [
      'import cards from "../../../labs/01-midweek-munch/actions.json";',
      "labs/<NN>/actions.json",
    ])
      assert.equal(reachesReference(line), false, line);
  });
});

describe("a record written under the earlier names", () => {
  it("is read in today's words", () => {
    assert.deepEqual(currentArgv(["loop", "friday", "calibrate"]), [
      "loop",
      "friday",
      "check-grader",
    ]);
    assert.deepEqual(currentArgv(["loop", "friday", "baseline"]), ["loop", "friday", "answers"]);
    assert.deepEqual(currentArgv(["loop", "friday", "compare"]), ["loop", "friday", "grade"]);
    assert.deepEqual(currentArgv(["loop", "friday", "held-out"]), ["loop", "friday", "reserved"]);
    assert.deepEqual(currentArgv(["loop", "midweek", "baseline", "--arm", "skill"]), [
      "loop",
      "midweek",
      "answers",
      "--run",
      "with",
    ]);
    assert.deepEqual(currentArgv(["loop", "midweek", "answers", "--arm=baseline"]), [
      "loop",
      "midweek",
      "answers",
      "--run=without",
    ]);
    assert.deepEqual(currentArgv(["loop", "midweek", "decide", "--choice=retain-baseline"]), [
      "loop",
      "midweek",
      "decide",
      "--choice=keep-without-skill",
    ]);
    assert.deepEqual(currentArgv(["live", "superbowl", "start"]), ["live", "sunday", "start"]);
  });

  it("leaves a record written under today's words as it is", () => {
    for (const argv of [
      ["loop", "sunday", "check-grader"],
      ["loop", "friday", "answers", "--run", "with"],
      ["live", "midweek", "start"],
      ["check", "sunday"],
    ])
      assert.deepEqual(currentArgv(argv), argv);
  });

  it("finds each card by a record of either wording", () => {
    for (const lab of WEEK_IDS) {
      const grade = cardForAction(lab, "loop-compare");
      assert.ok(grade);
      assert.deepEqual(commandArgv(grade), ["loop", cliLab(lab), "grade"]);
      assert.deepEqual(currentArgv(["loop", lab, "compare"]), commandArgv(grade));
    }
  });
  it("tells a finished run and a live incident apart on the advanced start cards", () => {
    for (const [lab, id] of [
      ["friday", "start-incident-eta"],
      ["superbowl", "start-incident-kitchen"],
    ] as const) {
      const card = findCard(lab, id);
      assert.ok(card, `${lab} ${id}`);
      const text = card.steps.join(" ");
      assert.match(text, /finished run, select \{Start traffic\}/, `${lab}: a finished run`);
      assert.match(
        text,
        /already has an incident, select \{Reset the run\}/,
        `${lab}: an incident`,
      );
      assert.doesNotMatch(text, /Use a new run: \{Reset/, `${lab}: one route for both states`);
    }
  });
});
