import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readFileSync } from "node:fs";
import { withRubricLine } from "./eval-forms.ts";
import { EVAL_LESSON } from "./eval-loop.ts";
import type { FastTrackCredit } from "./fast-track.ts";
import { GUIDES_KEY, guidesAuto } from "./guides.ts";
import { parseLiveReceipt, type LiveReceipt } from "./live-receipt.ts";
import { parseLiveSkillComparison, type SkillComparison } from "./skill-comparison.ts";
import { nextLab, NEXT_STEP, takeawaysFor, type TakeawayFiles } from "./takeaways.ts";
import { WEEK_IDS, type WeekId } from "./week.ts";
import {
  liftLines,
  liftOf,
  receiptBadge,
  receiptLine,
  receiptOf,
  type ComparisonInput,
} from "./week-recap.ts";

const root = (path: string) => new URL(`../../../../${path}`, import.meta.url);
const text = (path: string) => readFileSync(root(path), "utf8");
const json = (path: string) => JSON.parse(text(path));
const FOLDER: Record<WeekId, string> = {
  midweek: "labs/01-midweek-munch",
  friday: "labs/02-friday-frenzy",
  superbowl: "labs/03-super-bowl-sunday",
};
const RECEIPT_FIXTURE: Record<WeekId, string> = {
  midweek: "midweek-recovered",
  friday: "friday-checkpoint",
  superbowl: "superbowl-recovered",
};
const RECEIPTS = json("experiments/scenarios/tests/lane-receipts.json").receipts;
const RUBRIC_LINE =
  "Requires the proof the lab asks for before the agent calls the customer recovered, with the exact identities.";

/** A receipt the lane writes for `lab`, as the app imports it. */
function receipt(lab: WeekId): LiveReceipt {
  const body = RECEIPTS[RECEIPT_FIXTURE[lab]].receipt;
  return parseLiveReceipt(JSON.stringify(body), lab);
}

/** The participant's files for `lab`: the reference skill and recovery check (what they hold
 * after writing every step with the step cards) and a rubric with their line. */
function files(lab: WeekId): TakeawayFiles {
  const rubric = text(`${FOLDER[lab]}/eval/rubric.json`);
  return {
    skill: text(`${FOLDER[lab]}/reference/SKILL.md`),
    rubric: withRubricLine(rubric, EVAL_LESSON[lab].criterion, RUBRIC_LINE),
    evaluator: text(`${FOLDER[lab]}/reference/evaluator.py`),
  };
}

/** The backend's comparison fixture moved onto `lab` and cut to its first pair: the seven check
 * ids are shared, and without the skill classification is disputed and restraint failed. */
function comparison(
  lab: WeekId,
  pairs = 1,
  baseline: Record<string, string> = {},
): SkillComparison {
  const raw = json("backend/tests/live-comparison-report.json");
  raw.scenario = lab;
  raw.case = {
    midweek: "midweek-pinning",
    friday: "friday-protected",
    superbowl: "superbowl-compound",
  }[lab];
  const first = raw.rows.filter((row: { pair: number }) => row.pair === 1);
  raw.rows = Array.from({ length: pairs }, (_, index) =>
    first.map((row: { arm: string }, arm: number) => {
      const copy = structuredClone(row) as Record<string, any>;
      if (row.arm === "baseline") {
        Object.assign(copy.grades, baseline);
        for (const review of copy.reviews)
          for (const item of review.criteria)
            if (baseline[item.id])
              Object.assign(item, {
                grade: baseline[item.id],
                quotes: baseline[item.id] === "PASS" ? [copy.answer.split(" Recovery")[0]] : [],
              });
      }
      const session = `00000000-0000-4000-8000-${String(100 + index * 2 + arm).padStart(12, "0")}`;
      return {
        ...copy,
        id: `pair-${index + 1}-${row.arm}`,
        pair: index + 1,
        order: index % 2 === 0 ? copy.order : 3 - copy.order,
        session_id: session,
        trace_id: (index * 2 + arm + 1).toString(16).padStart(32, "0"),
        invocation: { ...copy.invocation, session_id: session },
      };
    }),
  ).flat();
  raw.pairs = pairs;
  raw.live.pair_concurrency = 1;
  raw.live.lane_run_id = receipt(lab).run_id;
  delete raw.usage_summary;
  return parseLiveSkillComparison(JSON.stringify(raw), lab, "4f1c2d3e-0000-4000-8000-000000000001");
}

const graded = (
  lab: WeekId,
  pairs = 1,
  baseline: Record<string, string> = {},
): ComparisonInput => ({ state: "report", report: comparison(lab, pairs, baseline) });

const SOLVED: FastTrackCredit = {
  agent: { answered: true },
  solution: { skill: true, evaluator: true, grader: true },
};

function build(
  lab: WeekId,
  over: { comparison?: ComparisonInput; files?: TakeawayFiles; credit?: FastTrackCredit } = {},
) {
  const comparison = over.comparison ?? graded(lab);
  return takeawaysFor({
    lab,
    files: over.files ?? files(lab),
    comparison,
    receipt: receiptOf({ state: "confirmed", receipt: receipt(lab) }, lab),
    credit: over.credit ?? (comparison.state === "fast-tracked" ? SOLVED : null),
  });
}

describe("the short takeaways", () => {
  it("gives four one-sentence bullets for each lab", () => {
    for (const lab of WEEK_IDS) {
      const { bullets } = build(lab);
      assert.equal(bullets.length, 4, lab);
      for (const bullet of bullets) assert.ok(bullet.length <= 140, `${lab}: ${bullet}`);
    }
  });

  it("says what you wrote, from the sections the lab asks for", () => {
    assert.equal(
      build("midweek").bullets[0],
      "You wrote steps 2 and 3 of the Execution sequence and the Validation in SKILL.md, your rubric line and your recovery check.",
    );
    assert.match(
      build("friday").bullets[0],
      /^You wrote the \[request_checkpoint\] step of the Execution sequence in SKILL\.md,/,
    );
    assert.match(
      build("superbowl").bullets[0],
      /^You wrote the \[resume_consumer\] step of the Execution sequence in SKILL\.md,/,
    );
  });

  it("counts a part the saved files do not hold instead of inventing it", () => {
    const empty: TakeawayFiles = { skill: null, rubric: null, evaluator: null };
    assert.match(
      build("midweek", { files: empty }).bullets[0],
      /7 of those are not in your saved files/,
    );
    assert.match(
      build("friday", { files: empty }).bullets[0],
      /3 of those are not in your saved files/,
    );
    const starter = text("labs/02-friday-frenzy/evaluator-starter.py");
    const open = build("friday", { files: { ...files("friday"), evaluator: starter } });
    assert.match(open.bullets[0], /1 of those is not in your saved files/);
    assert.ok(!build("friday").bullets[0].includes("not in your saved"));
  });

  it("gives the comparison counts and the receipt the week card shows", () => {
    for (const lab of WEEK_IDS) {
      const lift = liftOf(graded(lab), lab);
      assert.equal(lift.kind, "graded");
      if (lift.kind !== "graded") continue;
      const [without, withSkill] = liftLines(lift);
      assert.equal(
        build(lab).bullets[1],
        `${without} and ${withSkill} (one run each, so answers vary).`,
      );
      const result = receiptOf({ state: "confirmed", receipt: receipt(lab) }, lab);
      assert.equal(
        build(lab).bullets[2],
        `Your live receipt reads ${receiptBadge(result)}, ${receiptLine(result)}.`,
      );
    }
    assert.match(build("midweek").bullets[2], /RECOVERED/);
  });

  it("says plainly when no comparison counts or the run was fast-tracked", () => {
    const none = build("friday", { comparison: { state: "none" } });
    assert.equal(none.variant, "no-comparison");
    assert.equal(none.bullets[1], "No finished comparison yet for your current SKILL.md.");
    const fast = build("friday", { comparison: { state: "fast-tracked" } });
    assert.equal(fast.variant, "fast-tracked");
    assert.match(
      fast.bullets[0],
      /solution wrote your skill step, recovery check and grader this run/,
    );
    assert.match(fast.bullets[1], /No comparison was graded: the agent ran once with the solution/);
    assert.match(fast.bullets[2], /RECOVERED/);
  });

  it("credits fast track's solution only with what the records show it wrote", () => {
    const tracked = { state: "fast-tracked" } as ComparisonInput;
    const credit = (
      skill: boolean | null,
      evaluator: boolean | null,
      answered: boolean | null,
      grader: boolean | null = false,
    ) => ({ agent: { answered }, solution: { skill, evaluator, grader } }) as FastTrackCredit;
    const own = build("friday", { comparison: tracked, credit: credit(false, false, true) });
    assert.match(own.bullets[0], /^You wrote /, "both files were the participant's own");
    assert.equal(own.bullets[1], "No comparison was graded: the agent ran once with your skill.");
    const mixed = build("friday", { comparison: tracked, credit: credit(false, true, true) });
    assert.equal(mixed.bullets[0], "The workshop's solution wrote your recovery check this run.");
    const graded = build("friday", { comparison: tracked, credit: credit(true, true, true) });
    assert.equal(
      graded.bullets[0],
      "The workshop's solution wrote your skill step and recovery check this run.",
      "a grader the participant passed by hand is not credited to the solution",
    );
    const everything = build("friday", {
      comparison: tracked,
      credit: credit(true, true, true, true),
    });
    assert.equal(
      everything.bullets[0],
      "The workshop's solution wrote your skill step, recovery check and grader this run.",
    );
    const grader = build("friday", {
      comparison: tracked,
      credit: credit(false, false, true, true),
    });
    assert.equal(grader.bullets[0], "The workshop's solution wrote your grader this run.");
    const unknown = build("friday", { comparison: tracked, credit: credit(null, null, false) });
    assert.equal(unknown.bullets[0], "Fast track ran this lab this run.");
    assert.equal(
      unknown.bullets[1],
      "No comparison was graded: the agent ran once with the skill and did not answer.",
    );
  });

  it("ends on the kit check from the kit's README and points at the next lab", () => {
    assert.ok(NEXT_STEP.includes("python3 harness.py check"));
    assert.ok(
      text("workshop/exercises/testing-kit-readme.md").includes("python3 harness.py check"),
    );
    for (const lab of WEEK_IDS) assert.equal(build(lab).bullets[3], NEXT_STEP);
    assert.equal(nextLab("midweek"), "friday");
    assert.equal(nextLab("friday"), "superbowl");
    assert.equal(nextLab("superbowl"), null);
    assert.equal(build("midweek").after, "Next: Lab 2, Friday Frenzy.");
    assert.equal(build("superbowl").after, "Next in Workshop Studio: Wrap-up.");
  });
});

describe("copy rules and the guide", () => {
  it("uses no middle dot, no em dash and no retired names", () => {
    for (const lab of WEEK_IDS)
      for (const variant of [
        graded(lab),
        { state: "none" } as ComparisonInput,
        { state: "fast-tracked" } as ComparisonInput,
      ]) {
        const copy = JSON.stringify(build(lab, { comparison: variant }));
        assert.ok(!copy.includes("·"), lab);
        assert.ok(!copy.includes("\u2014"), lab);
        assert.ok(
          !/\b(gate|evaluator\b(?!\.py)|baseline|reference|lane|verdict|tagged)\b/i.test(
            copy.replace(/evaluator\.py/g, ""),
          ),
          lab,
        );
      }
  });

  it("opens only when the participant presses Key takeaways", () => {
    // Guards the 8 November 2026 walk's finding: on arrival at Return to customer the dialog
    // opened by itself over the receipt and the customer's answer. There is no pure seam for a
    // component's effects, so this pins the one call that must not exist: any call that opens the
    // dialog (`showTakeaways(…, true)` or `setOpen(true)`) outside an onClick handler.
    const source = readFileSync(
      new URL("../../components/ops/key-takeaways.tsx", import.meta.url),
      "utf8",
    );
    const lines = source.split("\n");
    const opens = lines.filter((line) => /showTakeaways\([^)]*true\)|setOpen\(true\)/.test(line));
    assert.ok(opens.length >= 1, "the button still opens it");
    for (const line of opens) assert.match(line, /onClick=/, `opened outside a press: ${line}`);
    assert.equal(GUIDES_KEY, "agenteats-guides");
    assert.equal(guidesAuto(null, true), false, "browser automation sees the lab unchanged");
    assert.equal(guidesAuto("on", true), true);
    assert.equal(guidesAuto("off", false), false);
    assert.equal(guidesAuto(null, false), true);
  });
});
