import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  SKILL_FILL,
  cutSteps,
  exampleLine,
  exampleSegments,
  fillAt,
  filledLine,
  liveLines,
  lintDoneLine,
  proofsRight,
  referenceBody,
  referenceStep,
  sectionOpen,
  shownOrder,
  panelLabel,
  stepName,
  stepPosition,
  turnTitle,
  stepRight,
  writtenStep,
  PROOFS,
  doneState,
  editCardView,
  savedLine,
  droppedKeys,
  subjectOf,
  tryAgainFocus,
  saveNotice,
  unsavedKeys,
  type EditorStand,
  WRITTEN_CAPTION,
  withProofs,
  withStep,
  wrongProofs,
  writtenRange,
  writtenTags,
} from "./skill-fill.ts";
import { sectionDraft, withDrafts } from "./skill-sections.ts";
import { LAB_FOLDER, WEEK_IDS, type WeekId } from "./week.ts";

/** A section of the lab's starting file as the editor holds it: its draft. */
function scaffold(lab: WeekId, section: string): string {
  const file = new URL(`../../../../labs/${LAB_FOLDER[lab]}/SKILL.scaffold.md`, import.meta.url);
  return sectionDraft(readFileSync(file, "utf8"), section)!;
}

/** Adds the lab's steps one at a time, from its starting file, as Add this step does. */
function addAll(lab: WeekId, count = SKILL_FILL[lab].steps.length): string {
  let draft = scaffold(lab, SKILL_FILL[lab].section);
  for (const step of SKILL_FILL[lab].steps.slice(0, count)) draft = withStep(lab, draft, step.tag);
  return draft;
}

const trim = (text: string) => text.replace(/^(?:[ \t]*\n)+/, "").replace(/(?:\n[ \t]*)+$/, "");

describe("Write skill step by step", () => {
  it("writes, in each lab, steps the reference skill holds in the same order", () => {
    for (const lab of WEEK_IDS) {
      const fill = SKILL_FILL[lab];
      const tags = cutSteps(referenceBody(lab, fill.section)).steps.map((step) => step.tag);
      const own = fill.steps.map((step) => step.tag);
      assert.deepEqual(
        tags.filter((tag) => own.includes(tag)),
        own,
        `${lab}: the reference holds the steps in order`,
      );
      for (const tag of own) assert.match(referenceStep(lab, tag), new RegExp(`^- \\[${tag}\\]`));
    }
  });

  it("gives every blank one right choice, first, and a reason for each wrong one", () => {
    for (const lab of WEEK_IDS)
      for (const step of SKILL_FILL[lab].steps) {
        const numbers = step.text.filter((part) => typeof part === "number");
        assert.deepEqual(
          numbers,
          step.blanks.map((_, index) => index),
          `${lab} ${step.tag}`,
        );
        for (const blank of step.blanks) {
          assert.equal(blank.options[0][1], "", `${lab} ${step.tag}: the first choice is right`);
          for (const [text, why] of blank.options.slice(1))
            assert.ok(why.trim(), `${lab} ${step.tag}: "${text}" says why it is wrong`);
        }
      }
  });

  it("adds each lab's steps from its starting file and ends on the reference section", () => {
    for (const lab of WEEK_IDS) {
      const { section, steps } = SKILL_FILL[lab];
      assert.ok(sectionOpen(scaffold(lab, section)), `${lab}: the starting file has a TODO`);
      for (let count = 1; count < steps.length; count += 1) {
        const draft = addAll(lab, count);
        const tags = steps.slice(0, count).map((step) => step.tag);
        assert.deepEqual([...writtenTags(lab, draft)], tags);
        assert.ok(sectionOpen(draft), `${lab}: a step still to write keeps the TODO`);
      }
      assert.equal(addAll(lab), trim(referenceBody(lab, section)), `${lab}: the reference section`);
      assert.ok(!sectionOpen(addAll(lab)));
    }
  });

  it("keeps the participant's own lines when it adds a step", () => {
    const own = "- [collect_acknowledgements] Wait for both services to confirm.\nTODO";
    const next = withStep("midweek", own, "evict_pool");
    assert.ok(next.startsWith("- [collect_acknowledgements] Wait for both"), next);
    assert.deepEqual([...writtenTags("midweek", next)], ["collect_acknowledgements", "evict_pool"]);
    const noTodo = withStep("midweek", "- [evict_pool] Recycle last.", "collect_acknowledgements");
    assert.match(
      noTodo,
      /^- \[collect_acknowledgements\][\s\S]*\n- \[evict_pool\] Recycle last\.$/,
    );
  });

  it("puts Midweek's Validation in place of its TODO", () => {
    const reference = trim(referenceBody("midweek", "Validation"));
    assert.equal(withProofs("midweek", scaffold("midweek", "Validation")), reference);
    assert.equal(withProofs("midweek", "Mine.\nTODO"), `Mine.\n${reference}`);
  });

  it("says where the participant is: a step, the proofs, then done", () => {
    const drafts = (exec: string, valid: string) => ({
      "Execution sequence": exec,
      Validation: valid,
    });
    assert.deepEqual(fillAt("midweek", drafts("TODO", "TODO")), { kind: "step", index: 0 });
    assert.deepEqual(fillAt("midweek", drafts(scaffold("midweek", "Execution sequence"), "TODO")), {
      kind: "step",
      index: 0,
    });
    assert.deepEqual(fillAt("midweek", drafts(addAll("midweek", 1), "TODO")), {
      kind: "step",
      index: 1,
    });
    assert.deepEqual(fillAt("midweek", drafts(addAll("midweek"), "TODO")), { kind: "proofs" });
    assert.deepEqual(fillAt("midweek", drafts(addAll("midweek"), "Done.")), { kind: "done" });
    assert.deepEqual(fillAt("friday", { "Execution sequence": addAll("friday") }), {
      kind: "done",
    });
  });

  it("shows the live section: written lines, the step being written, then the rest", () => {
    const lines = liveLines(
      "midweek",
      "Execution sequence",
      scaffold("midweek", "Execution sequence"),
      { kind: "step", index: 0 },
      { collect_acknowledgements: [0] },
      [],
    );
    assert.ok(
      lines.some(
        (line) => line.kind === "text" && line.text.startsWith("- [persist_corrected_config]"),
      ),
      "the example step stands among the written lines",
    );
    assert.deepEqual(
      lines.slice(-2).map((line) => line.kind),
      ["current", "pending"],
    );
    const pending = lines.at(-1)!;
    assert.equal(
      pending.kind === "pending" && pending.text,
      "- [evict_pool] <recycle the connections>",
    );
    const current = lines.at(-2)!;
    assert.ok(current.kind === "current");
    const states = current.pieces.flatMap((piece) =>
      typeof piece === "string" ? [] : [piece.state],
    );
    assert.deepEqual(states, ["right", "open"]);
    const friday = liveLines(
      "friday",
      "Execution sequence",
      scaffold("friday", "Execution sequence"),
      { kind: "step", index: 0 },
      {},
      [],
    );
    assert.equal(friday.filter((line) => line.kind === "current").length, 1);
    assert.ok(
      friday.some((line) => line.kind === "text" && line.text.startsWith("- [terminate_backend]")),
    );
    const proofs = liveLines("midweek", "Validation", "TODO", { kind: "proofs" }, {}, [1, 0]);
    assert.deepEqual(
      proofs.map((line) => line.kind),
      ["text", "text"],
    );
  });

  it("reads which steps a draft already holds, by their tags at the start of a line", () => {
    const draft =
      "Intro\n\nTODO: write the [request_checkpoint] step here.\n- [terminate_backend] x";
    assert.deepEqual([...writtenTags("friday", draft)], [], "a TODO naming the tag is not a step");
    assert.deepEqual([...writtenTags("friday", addAll("friday"))], ["request_checkpoint"]);
  });

  it("builds the line from the picks and knows when it is right", () => {
    const step = SKILL_FILL.midweek.steps[0];
    assert.equal(
      filledLine(step, [0, undefined]),
      "Wait until both services report the new version, within the deadline. If one does not, ______.",
    );
    assert.equal(stepRight(step, [0, 1]), false);
    assert.equal(stepRight(step, [0, undefined]), false);
    assert.equal(stepRight(step, [0, 0]), true);
  });

  it("takes exactly the right proofs, all of them", () => {
    const proofs = SKILL_FILL.midweek.proofs!;
    assert.equal(proofsRight(proofs, new Set([0, 1, 2, 3])), true);
    assert.equal(proofsRight(proofs, new Set([0, 1, 2])), false);
    assert.equal(proofsRight(proofs, new Set([0, 1, 2, 4])), false);
    assert.equal(proofsRight(proofs, new Set([0, 1, 2, 3, 4])), false);
  });

  it("names the wrong proofs picked, each with the runbook's reason, and none can be added", () => {
    const proofs = SKILL_FILL.midweek.proofs!;
    assert.deepEqual(wrongProofs(proofs, [0, 5, 1, 4]), [5, 4]);
    assert.deepEqual(wrongProofs(proofs, [0, 1, 2, 3]), []);
    for (const index of wrongProofs(proofs, [4, 5, 6])) assert.ok(proofs.options[index][1]);
    assert.equal(proofsRight(proofs, new Set([0, 1, 2, 3, 5])), false);
  });

  it("shows each blank's choices in a fixed shuffle of all of them", () => {
    for (const count of [2, 3, 7]) {
      const order = shownOrder(count, 5);
      assert.deepEqual([...order].sort(), [...Array(count).keys()]);
    }
  });
});

describe("the worked example and the questions", () => {
  it("shows a step the lab's starting file already holds, written, never one to write", () => {
    for (const lab of WEEK_IDS) {
      const { section, example, steps } = SKILL_FILL[lab];
      const draft = scaffold(lab, section);
      assert.ok(writtenTags(lab, draft).size === 0, `${lab}: the participant's steps are open`);
      assert.ok(
        cutSteps(draft).steps.some((step) => step.tag === example.tag),
        `${lab}: the starting file holds [${example.tag}]`,
      );
      assert.ok(!steps.some((step) => step.tag === example.tag), `${lab}: not a step to write`);
      assert.equal(
        referenceStep(lab, example.tag),
        cutSteps(draft)
          .steps.find((step) => step.tag === example.tag)!
          .lines.join("\n"),
        `${lab}: the example is the reference's own step`,
      );
    }
  });

  it("marks parts found in the reference's words, in order, each with a short plain note", () => {
    for (const lab of WEEK_IDS) {
      const { example } = SKILL_FILL[lab];
      const line = exampleLine(lab);
      const segments = exampleSegments(lab);
      assert.equal(segments.map((segment) => segment.text).join(""), line, lab);
      assert.deepEqual(
        segments.flatMap((segment) => (segment.note === null ? [] : [segment.note])),
        example.marks.map((_, note) => note),
        `${lab}: every mark is found once, in order`,
      );
      assert.ok(example.marks.length >= 3, `${lab}: a note for each part`);
      for (const mark of example.marks) {
        assert.ok(mark.note.length <= 60, `${lab}: "${mark.phrase}" has a short note`);
        assert.doesNotMatch(mark.note, /[\u00b7\u2013\u2014]/, `${lab}: no dash or middle dot`);
      }
    }
  });

  it("numbers the steps the participant writes within the whole sequence", () => {
    assert.deepEqual(stepPosition("midweek", 0), { n: 2, total: 3 });
    assert.deepEqual(stepPosition("midweek", 1), { n: 3, total: 3 });
    assert.equal(writtenRange("midweek"), "2 and 3");
    assert.deepEqual(stepPosition("friday", 0), { n: 1, total: 4 });
    assert.deepEqual(stepPosition("superbowl", 0), { n: 1, total: 5 });
  });
});

describe("the proof picker", () => {
  it("states how many proofs to pick, and that is the number of right options", () => {
    for (const lab of WEEK_IDS) {
      const proofs = SKILL_FILL[lab].proofs;
      if (!proofs) continue;
      const right = proofs.options.filter(([, why]) => why === "").length;
      assert.equal(proofs.right, right, `${lab}: the stated count is the right options`);
      assert.deepEqual(
        proofs.options.slice(0, proofs.right).map(([, why]) => why),
        Array(proofs.right).fill(""),
        `${lab}: the right options come first`,
      );
    }
  });
});

describe("step names on both sides", () => {
  it("pairs the card's title and the panel's label for every step, from one source", () => {
    for (const lab of WEEK_IDS) {
      const { example, steps } = SKILL_FILL[lab];
      for (const tag of [example.tag, ...steps.map((step) => step.tag)]) {
        const name = stepName(lab, tag)!;
        assert.ok(name, `${lab} ${tag}`);
        assert.equal(panelLabel(lab, tag), `Step ${name.n}: ${name.plain}`);
      }
      for (const step of steps) {
        const name = stepName(lab, step.tag)!;
        const title = turnTitle(lab, step.tag);
        assert.ok(title.endsWith(`: ${name.plain}`), title);
        if (steps.length > 1) assert.ok(title.includes(`step ${name.n} of ${name.total}`), title);
        assert.equal(name.plain, step.plain);
      }
    }
  });
});

describe("the line Add this step writes", () => {
  it("is the line the card shows once every question is right, in every lab and step", () => {
    // 8 November 2026: Midweek's step saved words the participant had not seen. The card now
    // shows `referenceStep` before Add; this holds it to what `withStep` writes.
    for (const lab of WEEK_IDS)
      for (const step of SKILL_FILL[lab].steps) {
        const shown = referenceStep(lab, step.tag);
        assert.ok(shown.startsWith(`- [${step.tag}] `), `${lab} ${step.tag}: one tagged step`);
        const written = withStep(lab, "", step.tag);
        assert.ok(written.includes(shown), `${lab} ${step.tag}: Add writes the shown line`);
      }
  });
});

describe("the line now written in SKILL.md", () => {
  it("is the step's own text from the participant's draft, in every lab and step", () => {
    for (const lab of WEEK_IDS)
      for (const step of SKILL_FILL[lab].steps) {
        const draft = withStep(lab, "", step.tag);
        assert.equal(writtenStep(lab, draft, step.tag), referenceStep(lab, step.tag), lab);
      }
  });

  it("is the line as the draft holds it when the participant has changed the words", () => {
    const tag = SKILL_FILL.friday.steps[0].tag;
    const draft = withStep("friday", "", tag).replace(`- [${tag}] `, `- [${tag}] First, `);
    assert.match(writtenStep("friday", draft, tag) ?? "", new RegExp(`^- \\[${tag}\\] First, `));
  });

  it("is null for a step the draft does not hold", () => {
    const tag = SKILL_FILL.friday.steps[0].tag;
    assert.equal(writtenStep("friday", "TODO", tag), null);
    assert.equal(writtenStep("friday", null, tag), null);
  });

  it("is told apart by its caption", () => {
    assert.match(WRITTEN_CAPTION, /Now in your SKILL\.md/);
    assert.match(WRITTEN_CAPTION, /what the agent reads/);
  });
});

/** The saved file and the draft as the editor holds them, built from the lab's starting file:
 * `saved` and `draft` say which of the lab's steps (and `proofs`) each holds. */
function stand(
  lab: WeekId,
  parts: {
    saved?: readonly string[];
    draft?: readonly string[];
    phase?: EditorStand["phase"];
    conflict?: boolean;
  },
): EditorStand {
  const fill = SKILL_FILL[lab];
  const file = new URL(`../../../../labs/${LAB_FOLDER[lab]}/SKILL.scaffold.md`, import.meta.url);
  const base = readFileSync(file, "utf8");
  const sections = (keys: readonly string[]) => {
    let steps = scaffold(lab, fill.section);
    for (const key of keys) if (key !== PROOFS) steps = withStep(lab, steps, key);
    const out: Record<string, string> = { [fill.section]: steps };
    if (fill.proofs)
      out[fill.proofs.section] = keys.includes(PROOFS)
        ? withProofs(lab, scaffold(lab, fill.proofs.section))
        : scaffold(lab, fill.proofs.section);
    return out;
  };
  return {
    saved: withDrafts(base, sections(parts.saved ?? [])),
    drafts: sections(parts.draft ?? parts.saved ?? []),
    phase: parts.phase ?? "idle",
    conflict: parts.conflict ?? false,
  };
}

const everything = (lab: WeekId) => [
  ...SKILL_FILL[lab].steps.map((s) => s.tag),
  ...(SKILL_FILL[lab].proofs ? [PROOFS] : []),
];

describe("what the step card says, from the saved file", () => {
  const FRIDAY = everything("friday");
  const MIDWEEK = everything("midweek");

  it("is written once the saved file holds what was added, in every lab", () => {
    for (const lab of WEEK_IDS) {
      const all = everything(lab);
      assert.equal(doneState(lab, all, stand(lab, { saved: all })), "written", lab);
      assert.equal(doneState(lab, [], stand(lab, { saved: all })), "arrived", lab);
    }
  });

  it("says a failed Add is unsaved, for a step and for Midweek's proofs", () => {
    assert.equal(
      doneState("friday", FRIDAY, stand("friday", { saved: [], draft: FRIDAY })),
      "unsaved",
    );
    assert.equal(
      doneState(
        "midweek",
        [PROOFS],
        stand("midweek", { saved: MIDWEEK.slice(0, -1), draft: MIDWEEK }),
      ),
      "unsaved",
    );
  });

  it("says a retries-exhausted or failed save is unsaved, never written, and open", () => {
    const failed = stand("midweek", { saved: MIDWEEK.slice(0, -1), draft: MIDWEEK });
    const state = doneState("midweek", [PROOFS], failed);
    assert.equal(state, "unsaved");
    assert.equal(editCardView({ kind: "done" }, state), "current");
  });

  it("raises nothing for a step typed in the panel before any Add", () => {
    const typed = stand("friday", { saved: [], draft: FRIDAY });
    assert.equal(doneState("friday", [], typed), "draft");
    assert.equal(
      doneState("midweek", [], stand("midweek", { saved: [], draft: MIDWEEK })),
      "draft",
    );
    assert.equal(editCardView({ kind: "done" }, "draft"), "current");
  });

  it("folds when a panel save follows a failed Add", () => {
    const afterPanelSave = stand("friday", { saved: FRIDAY });
    assert.equal(doneState("friday", FRIDAY, afterPanelSave), "written");
    assert.equal(editCardView({ kind: "done" }, "written"), "done");
  });

  it("keeps the card open and says saving while a save runs or waits", () => {
    for (const phase of ["saving", "waiting"] as const) {
      const state = doneState(
        "friday",
        FRIDAY,
        stand("friday", { saved: [], draft: FRIDAY, phase }),
      );
      assert.equal(state, "saving");
      assert.equal(editCardView({ kind: "done" }, state), "current");
    }
  });

  it("does not call another save in flight a save of this card", () => {
    assert.equal(
      doneState("friday", [], stand("friday", { saved: FRIDAY, phase: "saving" })),
      "arrived",
    );
  });

  it("sends a conflict to the conflict choice, not to Try again", () => {
    const state = doneState(
      "friday",
      FRIDAY,
      stand("friday", { saved: [], draft: FRIDAY, conflict: true }),
    );
    assert.equal(state, "conflict");
    assert.equal(editCardView({ kind: "done" }, state), "current");
  });

  it("leaves the plan to decide while a step is still to write", () => {
    for (const state of ["arrived", "written", "saving", "unsaved", "conflict", "draft"] as const)
      assert.equal(editCardView({ kind: "step", index: 0 }, state), undefined);
  });

  it("folds only for arrived and written", () => {
    for (const state of ["saving", "unsaved", "conflict", "draft"] as const)
      assert.equal(editCardView({ kind: "done" }, state), "current");
  });
});

describe("what the alert names, and where focus goes", () => {
  it("names every section that is unsaved", () => {
    const lab = "midweek";
    const fill = SKILL_FILL[lab];
    const all = everything(lab);
    const unsaved = unsavedKeys(lab, all, stand(lab, { saved: [], draft: all }));
    assert.deepEqual(unsaved, all);
    assert.equal(
      subjectOf(lab, unsaved),
      `Your ${fill.section} and ${fill.proofs!.section} sections`,
    );
    assert.equal(subjectOf(lab, [PROOFS]), `Your ${fill.proofs!.section} section`);
    assert.equal(subjectOf("friday", ["request_checkpoint"]), "Your Execution sequence section");
    assert.equal(subjectOf("friday", []), "Your step");
  });

  it("names only what was added and is not saved", () => {
    const all = everything("midweek");
    const mixed = stand("midweek", { saved: all.slice(0, -1), draft: all });
    assert.deepEqual(unsavedKeys("midweek", [PROOFS], mixed), [PROOFS]);
    assert.deepEqual(unsavedKeys("midweek", [], mixed), []);
  });

  it("finds an added step that Take Code Editor's removed from the draft and the file", () => {
    const tag = SKILL_FILL.friday.steps[0].tag;
    const after = stand("friday", { saved: [], draft: [] });
    assert.deepEqual(droppedKeys("friday", [tag], after), [tag]);
    assert.deepEqual(
      droppedKeys("friday", [tag], stand("friday", { saved: [], draft: [tag] })),
      [],
    );
    assert.deepEqual(droppedKeys("friday", [tag], stand("friday", { saved: [tag] })), []);
    assert.deepEqual(droppedKeys("friday", [], after), []);
  });

  it("moves focus to the written line only when the retry saved", () => {
    const targets = { written: "written", retry: "retry", alert: "alert", heading: "heading" };
    const pick = (save: Parameters<typeof tryAgainFocus>[0], gone = false) =>
      tryAgainFocus(
        save,
        targets.written,
        gone ? null : targets.retry,
        targets.alert,
        targets.heading,
      );
    assert.equal(pick("saved"), "written");
    for (const save of ["failed", "changed", "waiting"] as const) {
      assert.equal(pick(save), "retry");
      assert.equal(pick(save, true), "alert");
    }
    assert.equal(tryAgainFocus("saved", null, "retry", "alert", "heading"), "heading");
    assert.equal(tryAgainFocus("failed", null, null, null, "heading"), null);
  });
});

describe("the notice under the step card", () => {
  it("is plain text for a conflict, so the banner beside Keep mine is the one alert", () => {
    const notice = saveNotice({ phase: "idle", conflict: true, error: null });
    assert.equal(notice?.role, null);
    assert.match(notice?.text ?? "", /Keep mine or Take Code Editor's/);
  });

  it("keeps an alert for an error and a status for a save that waits", () => {
    assert.equal(saveNotice({ phase: "idle", conflict: false, error: "No." })?.role, "alert");
    assert.equal(saveNotice({ phase: "waiting", conflict: false, error: null })?.role, "status");
    assert.equal(saveNotice({ phase: "idle", conflict: false, error: null }), null);
  });
});

describe("the line shown after Add is the saved text", () => {
  it("is the saved step, not the draft with later edits", () => {
    const lab = "friday";
    const tag = SKILL_FILL[lab].steps[0].tag;
    const saved = stand(lab, { saved: [tag] }).saved;
    const edited = withStep(lab, scaffold(lab, SKILL_FILL[lab].section), tag).replace(
      `- [${tag}] `,
      `- [${tag}] Edited after saving: `,
    );
    assert.ok(!savedLine(lab, saved, tag)?.includes("Edited after saving"));
    assert.ok(edited.includes("Edited after saving"));
    assert.equal(savedLine(lab, saved, tag), referenceStep(lab, tag));
  });

  it("is null until the saved file holds it", () => {
    const tag = SKILL_FILL.friday.steps[0].tag;
    assert.equal(savedLine("friday", stand("friday", { saved: [] }).saved, tag), null);
    assert.equal(savedLine("friday", null, tag), null);
  });

  it("is Midweek's saved proofs section for the proofs", () => {
    const saved = stand("midweek", { saved: everything("midweek") }).saved;
    assert.match(savedLine("midweek", saved, PROOFS) ?? "", /\S/);
    assert.equal(savedLine("midweek", stand("midweek", { saved: [] }).saved, PROOFS), null);
  });
});

describe("Check my skill's row", () => {
  it("says PASS lint. once the saved skill passes, pressed or not", () => {
    assert.equal(lintDoneLine(true), "PASS lint.");
  });

  it("says nothing of its own while the lint failed or is unknown", () => {
    assert.equal(lintDoneLine(false), undefined);
    assert.equal(lintDoneLine(null), undefined);
  });
});

describe("the bytes Add writes into SKILL.md", () => {
  /** The whole SKILL.md after every Add this step and Add to my skill, from the lab's starting
   * file. The hashes were taken on main before the display-only density change (25 November 2026), so a
   * change to what the participant sees can never move what the agent reads. */
  const WRITTEN_SHA256: Record<WeekId, string> = {
    midweek: "243dfbee62f4d605ecd983d7f537c287c182f38ccf372d46d9975ac76bf92ec3",
    friday: "1ba8113c2a016454c4f87c21aab46295d42fad4325c721e9ccaf899895bcb50b",
    superbowl: "53f7fa1610f013f757a0f51a64130f7cb3dfdb6a9b95acce68a0dca325c09aba",
  };

  function written(lab: WeekId): string {
    const fill = SKILL_FILL[lab];
    const file = new URL(`../../../../labs/${LAB_FOLDER[lab]}/SKILL.scaffold.md`, import.meta.url);
    const sections: Record<string, string> = { [fill.section]: addAll(lab) };
    if (fill.proofs)
      sections[fill.proofs.section] = withProofs(lab, scaffold(lab, fill.proofs.section));
    return withDrafts(readFileSync(file, "utf8"), sections);
  }

  it("are the same bytes in every lab", () => {
    for (const lab of WEEK_IDS)
      assert.equal(
        createHash("sha256").update(written(lab)).digest("hex"),
        WRITTEN_SHA256[lab],
        `${lab}: the written SKILL.md changed`,
      );
  });
});
