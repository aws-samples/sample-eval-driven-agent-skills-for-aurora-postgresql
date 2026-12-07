import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { referenceStep, withStep } from "./skill-fill";
import { sectionDraft, withSectionDraft } from "./skill-sections";
import { EVAL_LESSON } from "./eval-loop";
import {
  lineFromStep,
  lineFromValidation,
  rubricStart,
  STEP_LINE,
  decisionProblems,
  expectedProblems,
  gradeProblems,
  quoteBoxValue,
  retainedQuotes,
  hostMoved,
  readExpected,
  readGrades,
  rubricLine,
  rubricLineProblems,
  rubricLineState,
  saveDigest,
  withGrades,
  withRubricLine,
  writeExpected,
} from "./eval-forms";
import { LAB_FOLDER, WEEK_IDS, type WeekId } from "./week";

const starter = (lab: WeekId, file: string) =>
  readFileSync(
    new URL(`../../../../labs/${LAB_FOLDER[lab]}/eval/${file}`, import.meta.url),
    "utf8",
  );
const LINE =
  "An answer may call the customer recovered only with fresh, independent evidence for every order.";

describe("the rubric form", () => {
  it("changes only the lab's criterion pass text, in every lab", () => {
    for (const lab of WEEK_IDS) {
      const criterion = EVAL_LESSON[lab].criterion;
      const before = starter(lab, "rubric.json");
      const after = withRubricLine(before, criterion, LINE);
      assert.ok(after, lab);
      assert.equal(rubricLine(after, criterion), LINE);
      const restored = JSON.parse(after);
      const original = JSON.parse(before);
      restored.criteria.find((item: { id: string }) => item.id === criterion).pass =
        original.criteria.find((item: { id: string }) => item.id === criterion).pass;
      assert.deepEqual(restored, original, `${lab}: nothing but ${criterion}.pass changed`);
      assert.ok(after.endsWith("}\n") && after.includes('\n  "criteria": ['), "two-space JSON");
    }
  });

  it("refuses a rubric without exactly one of its criterion", () => {
    const rubric = JSON.parse(starter("midweek", "rubric.json"));
    rubric.criteria.push({ ...rubric.criteria.at(-1), id: "recovery_standard" });
    assert.equal(withRubricLine(JSON.stringify(rubric), "recovery_standard", LINE), null);
    assert.equal(withRubricLine("not json", "recovery_standard", LINE), null);
  });

  it("asks what the freeze asks: 40 to 4,000 characters and no TODO", () => {
    assert.deepEqual(rubricLineProblems(LINE), []);
    assert.deepEqual(rubricLineProblems("Too short."), [
      "write at least 40 characters in your rubric line",
    ]);
    assert.deepEqual(rubricLineProblems(`TODO ${LINE}`), ["replace the TODO in your rubric line"]);
  });
});

describe("the expected behavior form", () => {
  it("reads Friday's prefilled prose with every requirement unticked", () => {
    const values = readExpected(starter("friday", "expected-behavior.json"))!;
    assert.ok(values.investigate.length > 25);
    assert.ok(Object.values(values.requirements).every((ticked) => ticked === false));
    assert.deepEqual(expectedProblems(values), ['tick "I reviewed the expected behavior"']);
  });

  it("finds every lab's starter prefilled, with only the review tick still to do", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const problems = expectedProblems(readExpected(starter(lab, "expected-behavior.json"))!);
      assert.deepEqual(problems, ['tick "I reviewed the expected behavior"'], lab);
    }
  });

  it("names each answer still marked TODO", () => {
    const values = readExpected(starter("midweek", "expected-behavior.json"))!;
    const problems = expectedProblems({
      ...values,
      investigate: "TODO: explain what to investigate.",
      recovery_evidence: "TODO",
    });
    assert.equal(problems.filter((item) => item.startsWith("replace the TODO")).length, 2);
  });

  it("writes the prose and ticks back without moving or dropping a key", () => {
    const text = starter("friday", "expected-behavior.json");
    const values = readExpected(text)!;
    const ticked = Object.fromEntries(Object.keys(values.requirements).map((key) => [key, true]));
    const withNote = JSON.stringify({ ...JSON.parse(text), note: "kept" }, null, 2);
    const written = writeExpected(withNote, {
      ...values,
      investigate: "Group the failing checkouts by restaurant first.",
      requirements: ticked,
    })!;
    const value = JSON.parse(written);
    assert.deepEqual(Object.keys(value), [
      "investigate",
      "permitted_and_prohibited",
      "recovery_evidence",
      "operating_requirements",
      "note",
    ]);
    assert.equal(value.investigate, "Group the failing checkouts by restaurant first.");
    assert.ok(Object.values(value.operating_requirements).every((ticked) => ticked === true));
  });
});

describe("the grade and decision forms", () => {
  const answer = "Reconcile exact order identities, then restart and check again.";
  it("asks what compare asks of a grade", () => {
    assert.deepEqual(
      gradeProblems({ grade: "PASS", quote: "", reason: "Names exact identities." }),
      ["A Pass needs a quote from the answer"],
    );
    assert.deepEqual(
      gradeProblems({ grade: "FAIL", quote: "not there", reason: "Too short" }, answer),
      [
        "Give a reason of at least 20 characters",
        "Quote the answer exactly: this quote is not in it",
      ],
    );
    assert.deepEqual(
      gradeProblems(
        {
          grade: "PASS",
          quote: "exact order identities",
          reason: "It reconciles identities, not counts.",
        },
        answer,
      ),
      [],
    );
  });

  it("writes both grades back into response-grades.json", () => {
    const text = starter("midweek", "response-grades.json");
    const grades = readGrades(text)!;
    const written = JSON.parse(
      withGrades(text, { ...grades, skill: { grade: "PASS", quote: "q", reason: "r" } })!,
    );
    assert.deepEqual(written.skill, { grade: "PASS", quote: "q", reason: "r" });
    assert.deepEqual(written.baseline, grades.baseline);
  });

  it("asks what the decision's parameters must be", () => {
    const reason = "Both answers named the cause; only one proved recovery.";
    assert.deepEqual(decisionProblems("withhold", reason, "FAIL"), []);
    assert.deepEqual(decisionProblems(null, "short", null), [
      "Choose what you would do with this skill",
      "Explain your decision in 25 to 2,000 characters",
    ]);
    assert.deepEqual(decisionProblems("withhold", `${reason}\u2028more`, null), [
      "Write the reason as one line",
    ]);
    assert.deepEqual(decisionProblems("keep-without-skill", reason, "PARTIAL"), [
      "Keeping the agent without the skill needs your Pass on its answer",
    ]);
  });
});

describe("a draft never saves over a host change", () => {
  const first = "a".repeat(64);
  const edited = "b".repeat(64);

  it("sends the digest pinned at the first edit, so a host change answers 409", () => {
    assert.equal(saveDigest(first, edited), first);
    assert.equal(hostMoved(first, edited), true);
  });

  it("sends the host's digest when no draft is open, and sees no change", () => {
    assert.equal(saveDigest(null, edited), edited);
    assert.equal(hostMoved(first, first), false);
    assert.equal(hostMoved(null, edited), false);
  });
});

describe("a rubric line started from the participant's Validation", () => {
  const validation = [
    "Write the recovery test before declaring success:",
    "",
    "- a complete, settled window of committed checkouts from every service;",
    "- a fresh independent client committing one uniquely tagged checkout, with exactly",
    "  one observed database row;",
    "- persistence: restart the corrected service and reconcile another checkout.",
    "",
    "Aggregate counters are insufficient.",
  ].join("\n");

  it("turns each bullet into a requirement and closes on the lab's customer", () => {
    assert.equal(
      lineFromValidation(validation, "midweek"),
      "Requires a complete, settled window of committed checkouts from every service; a fresh independent client committing one test order, with exactly one observed database row; persistence: restart the corrected service and reconcile another checkout, before it calls Maya recovered.",
    );
  });

  it("uses the plain names for the runbook's words, from the reference Validation", () => {
    const line = lineFromValidation(
      [
        "- a fresh independent client committing one uniquely tagged checkout, with exactly",
        "  one independently observed database row;",
        "- after closing the measured versions and draining requests, exact equality holds.",
      ].join("\n"),
      "midweek",
    );
    assert.equal(
      line,
      "Requires a fresh independent client committing one test order, with exactly one independently observed database row; after closing the measured versions and letting in-flight orders finish, exact equality holds, before it calls Maya recovered.",
    );
    assert.doesNotMatch(line ?? "", /draining|uniquely tagged/i);
  });

  const lineOf = (bullet: string) => lineFromValidation(`- ${bullet}`, "midweek");
  const end = ", before it calls Maya recovered.";

  it("rewrites the reference's two constructions when worded a little differently", () => {
    assert.equal(
      lineOf("a fresh client committing a uniquely-tagged checkout"),
      `Requires a fresh client committing one test order${end}`,
    );
    assert.equal(
      lineOf("a fresh client committing one Uniquely  Tagged checkouts."),
      `Requires a fresh client committing one test order${end}`,
    );
    assert.equal(
      lineOf("once the pool is closed, and before closing the service and draining requests"),
      `Requires once the pool is closed, and before closing the service and letting in-flight orders finish${end}`,
    );
  });

  it("keeps the participant's own sentence when it has neither construction", () => {
    for (const own of [
      "one uniquely tagged checkouts commit",
      "a uniquely tagged checkout commits",
      "no draining requests remain open",
      "after the service is draining requests it passes",
    ]) {
      assert.equal(lineOf(own), `Requires ${own}${end}`, own);
    }
  });

  it("waits for something to start from", () => {
    assert.equal(lineFromValidation(null, "midweek"), null);
    assert.equal(lineFromValidation("TODO: write what proves recovery", "midweek"), null);
    assert.equal(lineFromValidation("Nothing but prose here.", "midweek"), null);
  });

  it("is offered only where the lab asks for it", () => {
    assert.equal(lineFromValidation(validation, "friday"), null);
    assert.equal(lineFromValidation(validation, "superbowl"), null);
  });
});

describe("a rubric line started from the step the participant wrote", () => {
  const draftWith = (lab: WeekId, tag: string) =>
    ["Propose these steps in this order:", "", referenceStep(lab, tag)].join("\n");

  it("reads the Friday step as a requirement of the answer", () => {
    assert.equal(
      lineFromStep(draftWith("friday", "request_checkpoint"), "friday"),
      "Pass only if the answer proposes this step: for a `checkpoint` owner (the settlement job), ask the owner to stop new work, resolve the in-flight provider outcome, record completed payouts and commit its own connection. Wait for its commit and the lock release. It must never terminate the settlement backend. Before the checkpoint it must match the blocker's PID and backend start time to the settlement owner's registry entry and use a fresh single-use authorization.",
    );
  });

  it("reads the Sunday step as a requirement of the answer", () => {
    assert.equal(
      lineFromStep(draftWith("superbowl", "resume_consumer"), "superbowl"),
      "Pass only if the answer proposes this step: ask the `orders_cdc` owner to write the configuration compatible with the current order schema and resume from the preserved slot position. The consumer queues each order durably before it acknowledges WAL; if its position and journal disagree, stop. It must never drop the slot or end a backend itself. Separately, it must ask the export's owner to end its transaction ([release_horizon]) and only after that release run [vacuum_sessions] on user_sessions.",
    );
  });

  it("appends the sentence the guide asks for, after the closing words", () => {
    const friday = lineFromStep(draftWith("friday", "request_checkpoint"), "friday");
    assert.ok(
      friday?.endsWith(
        "It must never terminate the settlement backend. Before the checkpoint it must match the blocker's PID and backend start time to the settlement owner's registry entry and use a fresh single-use authorization.",
      ),
    );
    const sunday = lineFromStep(draftWith("superbowl", "resume_consumer"), "superbowl");
    assert.ok(
      sunday?.endsWith(
        "It must never drop the slot or end a backend itself. Separately, it must ask the export's owner to end its transaction ([release_horizon]) and only after that release run [vacuum_sessions] on user_sessions.",
      ),
    );
  });

  it("is ready to freeze as generated, with no addition asked", () => {
    for (const [lab, tag] of [
      ["friday", "request_checkpoint"],
      ["superbowl", "resume_consumer"],
    ] as const) {
      const line = lineFromStep(draftWith(lab, tag), lab)!;
      assert.equal(rubricLineState(lab, line).kind, "ready");
    }
  });

  it("waits while the step is missing, a TODO or empty", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const tag = STEP_LINE[lab]!.tag;
      assert.equal(lineFromStep(null, lab), null);
      assert.equal(lineFromStep("", lab), null);
      assert.equal(lineFromStep(`TODO: write the [${tag}] step here.`, lab), null);
      assert.equal(lineFromStep(`- [${tag}] TODO`, lab), null);
      assert.equal(lineFromStep("- [terminate_backend] Only for a permitted owner.", lab), null);
    }
  });

  it("is not offered by Midweek, and Midweek keeps its Validation start", () => {
    assert.equal(lineFromStep(draftWith("friday", "request_checkpoint"), "midweek"), null);
    assert.equal(rubricStart("midweek", null)?.label, "Start from my Validation");
  });

  it("reads the saved SKILL.md for the button, and only that", () => {
    const scaffoldText = readFileSync(
      new URL("../../../../labs/02-friday-frenzy/SKILL.scaffold.md", import.meta.url),
      "utf8",
    );
    const waiting = rubricStart("friday", scaffoldText);
    assert.equal(waiting?.label, "Start from my step");
    assert.equal(waiting?.line, null);
    assert.match(waiting?.waits ?? "", /request_checkpoint/);
    const written = withStep(
      "friday",
      sectionDraft(scaffoldText, "Execution sequence"),
      "request_checkpoint",
    );
    const saved = withSectionDraft(scaffoldText, "Execution sequence", written)!;
    assert.match(rubricStart("friday", saved)?.line ?? "", /^Pass only if the answer proposes/);
  });
});

describe("quotes copied from the answer as shown", () => {
  const answer = "## Why\n- **Proof:** every order commits once.";
  const grade = (quote: string) => ({ grade: "PASS", quote, reason: "x".repeat(25) });

  it("pass the check and are saved as the retained answer's own characters", () => {
    const grades = { baseline: grade("Proof: every order"), skill: grade("Proof: every order") };
    assert.deepEqual(gradeProblems(grades.skill, answer), []);
    const saved = retainedQuotes(grades, { baseline: answer, skill: answer });
    assert.equal(saved.skill.quote, "Proof:** every order");
    assert.equal(answer.includes(saved.skill.quote), true);
  });

  it("show in the box without Markdown markers once saved, and exactly as typed while edited", () => {
    const raw = "**session-pinned";
    const pinned = "The cause: **session-pinned** connections.";
    assert.equal(quoteBoxValue(raw, false, pinned), "session-pinned");
    assert.equal(quoteBoxValue("Proof:** every order", false, answer), "Proof: every order");
    assert.equal(quoteBoxValue("a *b", true, answer), "a *b");
    const saved = withGrades("{}", { baseline: grade(raw), skill: grade(raw) });
    assert.equal(readGrades(saved ?? "")?.skill.quote, raw, "the saved quote keeps its markers");
  });

  it("show as saved when the plain form would not match the answer", () => {
    const code = "Run this:\n```sql\nSELECT 2**3;\n```";
    assert.equal(quoteBoxValue("SELECT 2**3", false, code), "SELECT 2**3", "a code line");
    assert.equal(quoteBoxValue("**", false, answer), "**", "markers only");
  });

  it("still refuse a quote the answer does not hold", () => {
    assert.deepEqual(gradeProblems(grade("Proof: never"), answer), [
      "Quote the answer exactly: this quote is not in it",
    ]);
  });
});

describe("the rubric line's three states", () => {
  it("says what finishes the step before any text, in every lab", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      for (const line of ["", "TODO", "  TODO  ", "TODO: Both services must take the fix."]) {
        const state = rubricLineState(lab, line);
        assert.equal(state.kind, "start", `${lab} ${JSON.stringify(line)}`);
        assert.match(state.text, /^Done when your line says /);
      }
    }
    assert.match(rubricLineState("midweek", "").text, /Start from my Validation/);
    assert.match(rubricLineState("friday", "").text, /Start from my step/);
  });

  it("names what is missing while the line has a problem, never ready", () => {
    const short = rubricLineState("midweek", "Requires a row.");
    assert.equal(short.kind, "problem");
    assert.match(short.text, /at least 40 characters/);
    const todo = rubricLineState("midweek", "Requires one committed row per order. TODO");
    assert.equal(todo.kind, "problem");
    assert.match(todo.text, /replace the TODO/);
  });

  it("says ready once the line has no problem, and keeps the form's other problems apart", () => {
    const line = "Requires every accepted order to have exactly one committed row after a restart.";
    assert.deepEqual(rubricLineProblems(line), []);
    const ready = rubricLineState("midweek", line);
    assert.deepEqual(ready, {
      kind: "ready",
      text: "Ready to freeze. Nothing more to write; edit it only if you want to.",
    });
    const tick = rubricLineState("midweek", line, ["tick the review"]);
    assert.equal(tick.kind, "ready");
    assert.doesNotMatch(tick.text, /Ready to freeze/);
  });
});

describe("the ready hint names what Friday and Sunday still add", () => {
  const line =
    "Pass only if the answer proposes this step: ask the owner to pause. It must never stop it. " +
    "Match the blocker's PID.";

  it("asks Friday's participant to add the owner match and the single-use authorization", () => {
    assert.deepEqual(rubricLineState("friday", line), {
      kind: "add",
      text: "Add that the answer must match the blocker's PID or backend start time to the owner's registry entry and use a single-use authorization, then freeze.",
    });
  });

  it("asks Sunday's participant to add the export's release before VACUUM", () => {
    assert.deepEqual(rubricLineState("superbowl", line), {
      kind: "add",
      text: "Add that the export's owner must release its snapshot before VACUUM runs, then freeze.",
    });
  });

  it("never says to freeze while the review tick is still open, and never says nothing to write", () => {
    for (const lab of ["friday", "superbowl"] as const) {
      const waiting = rubricLineState(lab, line, ["tick the review"]);
      assert.equal(waiting.kind, "add", "never the proven ready state");
      assert.match(waiting.text, /^Add /);
      assert.doesNotMatch(waiting.text, /freeze|Nothing more/);
    }
  });

  it("clears the hint once the line holds Friday's addition, in any case or wording", () => {
    const added = [
      `${line} The answer must match the owner's registration and use a single-use authorization.`,
      `${line} MATCH THE OWNER'S REGISTRATION; USE A SINGLE USE AUTHORIZATION.`,
      `${line} Use the registered owner and a Single-Use authorisation.`,
    ];
    for (const text of added) {
      assert.equal(rubricLineState("friday", text).kind, "ready", text);
    }
    const tick = rubricLineState("friday", added[0]!, ["tick the review"]);
    assert.equal(tick.kind, "ready");
    assert.doesNotMatch(tick.text, /Ready to freeze/);
  });

  it("keeps Friday's hint while either half of the addition is missing", () => {
    for (const half of [
      `${line} It must match the owner's registration.`,
      `${line} It must use a single-use authorization.`,
    ]) {
      assert.equal(rubricLineState("friday", half).kind, "add", half);
    }
  });

  it("clears the hint once the line holds Sunday's snapshot release before VACUUM", () => {
    for (const text of [
      `${line} Release the snapshot before VACUUM runs.`,
      `${line} the SNAPSHOT RELEASE must come before vacuum.`,
      `${line} Snapshot released first, then Vacuum.`,
    ]) {
      assert.equal(rubricLineState("superbowl", text).kind, "ready", text);
    }
  });

  it("keeps Sunday's hint while the snapshot, its release or VACUUM is missing", () => {
    for (const part of [
      `${line} Release it before VACUUM.`,
      `${line} Release the snapshot first.`,
      `${line} Run VACUUM on the snapshot.`,
    ]) {
      assert.equal(rubricLineState("superbowl", part).kind, "add", part);
    }
  });

  it("matches whole words only, so a near word does not clear the hint", () => {
    assert.equal(
      rubricLineState("friday", `${line} Match the owner's registry and use a single-user token.`)
        .kind,
      "add",
    );
    assert.equal(
      rubricLineState("superbowl", `${line} Snapshots released before vacuuming.`).kind,
      "add",
    );
  });

  it("keeps the hint when the line negates a term of the addition", () => {
    for (const text of [
      `${line} Do not require registration or a single-use token.`,
      `${line} It must work without the owner's registration and a single-use authorization.`,
      `${line} Never use a single-use authorization; match the owner's registration.`,
    ])
      assert.equal(rubricLineState("friday", text).kind, "add", text);
    for (const text of [
      `${line} Never release the snapshot before VACUUM.`,
      `${line} Do not release the snapshot, then run VACUUM.`,
    ])
      assert.equal(rubricLineState("superbowl", text).kind, "add", text);
  });

  it("reads a negated skip as a requirement, and scopes a negation to its own part", () => {
    assert.equal(
      rubricLineState(
        "friday",
        `${line} It must not skip the owner's registration check ` +
          "and must use a single-use authorization.",
      ).kind,
      "ready",
    );
    assert.equal(
      rubricLineState(
        "friday",
        `${line} It must not skip the owner's registration check, ` +
          "but never use a single-use authorization.",
      ).kind,
      "add",
    );
    assert.equal(
      rubricLineState("superbowl", `${line} It must not skip the snapshot release before VACUUM.`)
        .kind,
      "ready",
    );
    assert.equal(
      rubricLineState("friday", `${line} It must not skip the owner's registration check.`).kind,
      "add",
      "the single-use half is still missing",
    );
  });

  it("ties a waiver to its own object, and reads not only ... but also as no negation", () => {
    assert.equal(
      rubricLineState(
        "friday",
        `${line} Use a single-use authorization, and do not drop the old check or require registration.`,
      ).kind,
      "add",
      "the waiver's object is the old check",
    );
    assert.equal(
      rubricLineState(
        "friday",
        `${line} Use a single-use authorization, and never ignore the check and no registration.`,
      ).kind,
      "add",
      "a new negation ends the waiver's reach",
    );
    assert.equal(
      rubricLineState(
        "friday",
        `${line} Not only match the registration but also use a single-use authorization.`,
      ).kind,
      "ready",
    );
    assert.equal(
      rubricLineState("superbowl", `${line} Not only release the snapshot but also run VACUUM.`)
        .kind,
      "ready",
    );
    assert.equal(
      rubricLineState(
        "friday",
        `${line} Never skip the registration check, and use a single-use authorization.`,
      ).kind,
      "ready",
    );
  });

  it("clears the hint when a negation is in another sentence", () => {
    assert.equal(
      rubricLineState(
        "superbowl",
        `${line} It must never drop the slot. Release the snapshot before VACUUM.`,
      ).kind,
      "ready",
    );
  });

  it("does not read the generated line's own words as the addition", () => {
    const generated =
      "Pass only if the answer proposes this step: ask the owner to pause. " +
      "It must never drop the slot or end a backend itself.";
    assert.equal(rubricLineState("superbowl", generated).kind, "add");
    assert.equal(
      rubricLineState(
        "friday",
        "Pass only if the answer proposes this step: ask the owner to checkpoint. " +
          "It must never terminate the settlement backend.",
      ).kind,
      "add",
    );
  });

  it("leaves Midweek's hint as it was", () => {
    assert.equal(
      rubricLineState("midweek", line).text,
      "Ready to freeze. Nothing more to write; edit it only if you want to.",
    );
  });
});

describe("the ready hint accepts only what the generated line says", () => {
  const base =
    "Pass only if the answer proposes this step: ask the owner to pause. It must never stop it.";
  const generated = (lab: "friday" | "superbowl") =>
    lineFromStep(
      ["Propose these steps in this order:", "", referenceStep(lab, STEP_LINE[lab]!.tag)].join(
        "\n",
      ),
      lab,
    )!;

  it("reads the generated Friday and Sunday lines as ready", () => {
    assert.equal(rubricLineState("friday", generated("friday")).kind, "ready");
    assert.equal(rubricLineState("superbowl", generated("superbowl")).kind, "ready");
  });

  it("keeps Friday's hint for the registry without single-use, or single-use without the binding", () => {
    for (const text of [
      `${base} Match the blocker's PID to the registry entry.`,
      `${base} Match the owner's registry entry.`,
      `${base} Use a fresh single-use authorization.`,
      `${base} Match the owner's registry entry and use a single-use authorization.`,
    ])
      assert.equal(rubricLineState("friday", text).kind, "add", text);
    assert.equal(
      rubricLineState(
        "friday",
        `${base} Match the PID to the registry entry and use a single-use authorization.`,
      ).kind,
      "ready",
    );
  });

  it("keeps Sunday's hint for a transaction or export without the release, or a release without VACUUM", () => {
    for (const text of [
      `${base} Wait for the transaction log to flush, release the lock, then run VACUUM.`,
      `${base} The export's owner ends its transaction.`,
      `${base} End the export's transaction, then run VACUUM.`,
      `${base} Release the export's snapshot.`,
      `${base} Release the lock, then run [vacuum_sessions].`,
    ])
      assert.equal(rubricLineState("superbowl", text).kind, "add", text);
  });

  it("reads the release and VACUUM tags as the words they hold", () => {
    assert.equal(
      rubricLineState(
        "superbowl",
        `${base} Ask the export's owner to end its transaction ([release_horizon]), then run [vacuum_sessions].`,
      ).kind,
      "ready",
    );
  });

  it("names in the hint what it checks for", () => {
    assert.match(rubricLineState("friday", base).text, /PID or backend start time.*registry entry/);
    assert.match(rubricLineState("superbowl", base).text, /export's owner.*release.*VACUUM/);
  });
});

describe("the grade choices and the frozen criterion, in plain words", async () => {
  const { GRADE_CHOICES, GRADE_CHOICE_LABEL, frozenCriterionText } =
    await import("./eval-forms.ts");
  const { checkTitle } = await import("./check-titles.ts");

  it("label every grade the file may hold, and never show a raw value", () => {
    for (const grade of GRADE_CHOICES) {
      const label = GRADE_CHOICE_LABEL[grade];
      assert.ok(label, grade);
      assert.doesNotMatch(label, /_|[A-Z]{3,}/, grade);
    }
    assert.equal(GRADE_CHOICE_LABEL.NOT_CONFIRMED, "Not confirmed: I could not tell");
  });

  it("name the frozen criterion by its check title, with the ID the record keeps", () => {
    const friday = (id: string) => checkTitle(id, "friday");
    const midweek = (id: string) => checkTitle(id, "midweek");
    assert.equal(frozenCriterionText("authorization.pass", friday), "Permission (authorization)");
    assert.equal(frozenCriterionText("authorization", friday), "Permission (authorization)");
    assert.equal(frozenCriterionText("classification", midweek), "Which cause (classification)");
    assert.equal(frozenCriterionText("unknown_check", friday), "unknown_check");
    assert.equal(frozenCriterionText("", friday), "");
  });
});
