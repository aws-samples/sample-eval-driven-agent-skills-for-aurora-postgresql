import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { runbookHeadings } from "./runbook-open.ts";
import { STEP_IDS } from "./steps";
import { STUCK } from "./stuck-lines";
import { WEEK_IDS, type WeekId } from "./week";

const ROOT = new URL("../../../../", import.meta.url);
const FOLDER: Record<WeekId, string> = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
};
const NAME: Record<WeekId, string> = { midweek: "Midweek", friday: "Friday", superbowl: "Sunday" };

function lineText(lab: WeekId, step: (typeof STEP_IDS)[number]): string {
  const line = STUCK[lab][step];
  return [
    line.question,
    line.answer,
    line.next,
    ...(line.commands ?? []).flatMap((item) => [item.command, item.note]),
  ].join(" ");
}

/** Words after which a name ends, and the verbs that open a sentence before one. */
const ENDS = new Set(
  "with and on in under is it of a to for then from before after says links names lists shows reads that which are as at by or when if once beside between".split(
    " ",
  ),
);
const OPENERS = new Set(
  "Answer Read Open Run Select Then Tell Call Say Compare Follow Keep Go Without For On In Fix".split(
    " ",
  ),
);

/** The two-word or longer names in a line that start with a capital: "Your recovery receipt",
 * "Try terminating the payout job". A sentence's opening verb is not part of one. */
function controlNames(text: string): string[] {
  const found: string[] = [];
  for (const fragment of text.split(/[.;:,](?:\s+|$)/)) {
    const words = fragment.split(" ").filter(Boolean);
    for (let at = 0; at < words.length; at += 1) {
      if (!/^[A-Z][a-z]/.test(words[at]) || (at === 0 && OPENERS.has(words[at]))) continue;
      const name = [words[at]];
      for (let next = at + 1; next < words.length; next += 1) {
        const word = words[next];
        // "and" joins two names when a capital follows it ("Fix both services and Recycle
        // connections") and is part of one when a lower-case word does ("Finish and reconcile").
        const after = words[next + 1] ?? "";
        const joins = word === "and" && /^[a-z]/.test(after) && !ENDS.has(after);
        if ((ENDS.has(word) && !joins) || (at === 0 && !/^[A-Z]/.test(word))) break;
        name.push(word);
      }
      if (name.length > 1) found.push(name.join(" "));
      at += name.length - 1;
    }
  }
  return found;
}

/** The text a participant can read on screen: the components, the workshop library's own
 * wording (this file's subject excepted) and every lab's cards. */
function screenText(): string {
  const dirs = ["agenteats-app/src/components/ops/", "agenteats-app/src/lib/workshop/"];
  const sources = dirs.flatMap((dir) =>
    readdirSync(new URL(dir, ROOT))
      .filter((file) => /\.tsx?$/.test(file) && !/\.test\.|^stuck-lines\./.test(file))
      .map((file) => readFileSync(new URL(`${dir}${file}`, ROOT), "utf8")),
  );
  const cards = WEEK_IDS.map((lab) =>
    readFileSync(new URL(`labs/${FOLDER[lab]}/actions.json`, ROOT), "utf8"),
  );
  return [...sources, ...cards].join("\n").replaceAll("&apos;", "'");
}

/** The names in `text` that nothing on screen draws. */
function undrawn(text: string): string[] {
  const corpus = screenText();
  return controlNames(text).filter((name) => !corpus.includes(name));
}

describe("STUCK", () => {
  it("gives every lab's every task one complete line", () => {
    for (const lab of WEEK_IDS)
      for (const step of STEP_IDS) {
        const line = STUCK[lab][step];
        assert.ok(line, `${lab} ${step}`);
        for (const field of ["question", "answer", "next", "source"] as const)
          assert.ok(line[field].trim(), `${lab} ${step} ${field}`);
        assert.match(line.question, /\?$/, `${lab} ${step} asks a question`);
      }
  });

  it("names, as its source, a heading in the lab's own runbook", () => {
    for (const lab of WEEK_IDS) {
      const headings = runbookHeadings(
        readFileSync(new URL(`labs/${FOLDER[lab]}/runbook.md`, ROOT), "utf8"),
      );
      for (const step of STEP_IDS) {
        const { source } = STUCK[lab][step];
        const prefix = `${NAME[lab]} runbook, `;
        assert.ok(source.startsWith(prefix), `${lab} ${step}: "${source}" names its runbook`);
        const heading = source.slice(prefix.length);
        assert.ok(headings.includes(heading), `${lab} ${step}: no heading "${heading}"`);
      }
    }
  });

  it("states no run lifetime and uses no middle dot, em dash or en dash", () => {
    for (const lab of WEEK_IDS)
      for (const step of STEP_IDS) {
        const text = lineText(lab, step);
        assert.doesNotMatch(text, /\b45\b|lifetime/i, `${lab} ${step}`);
        assert.doesNotMatch(text, /[\u00b7\u2013\u2014]/, `${lab} ${step}`);
      }
  });

  it("points Return to customer only at headings the screens draw", () => {
    const ops = new URL("agenteats-app/src/components/ops/", ROOT);
    const drawn = ["receipt-snapshot.tsx", "live-receipt-panel.tsx"]
      .map((file) => readFileSync(new URL(file, ops), "utf8"))
      .join("\n");
    for (const lab of WEEK_IDS) {
      const text = lineText(lab, "return");
      assert.doesNotMatch(text, /authorization history|in its checks/i, lab);
      for (const name of text.match(
        /Your (?:live )?recovery receipt|Receipt checks|Authorization decisions/g,
      ) ?? [])
        assert.ok(drawn.includes(name), `${lab}: no screen draws "${name}"`);
      assert.match(text, /Your recovery receipt/, lab);
    }
    assert.match(lineText("friday", "return"), /Authorization decisions/);
    assert.match(lineText("friday", "return"), /Try terminating the payout job/);
  });

  it("names only controls and headings that a component or a card draws", () => {
    const unknown: string[] = [];
    for (const lab of WEEK_IDS)
      for (const step of ["operate", "return"] as const)
        for (const name of undrawn(STUCK[lab][step].next)) unknown.push(`${lab} ${step}: ${name}`);
    assert.deepEqual(unknown, []);
  });

  it("checks names that contain and, such as Finish and reconcile", () => {
    assert.deepEqual(controlNames("Select Finish and reconcile, then Try order again."), [
      "Finish and reconcile",
      "Try order again",
    ]);
    assert.deepEqual(undrawn("Select Finish and reconcile."), []);
    assert.deepEqual(undrawn("Select Finish and reconsile."), ["Finish and reconsile"]);
    // A list of two names is still two names.
    assert.deepEqual(controlNames("Run Fix both services and Recycle connections."), [
      "Fix both services",
      "Recycle connections",
    ]);
  });

  it("finds a control name nothing draws", () => {
    assert.deepEqual(controlNames("Then compare Alex's Your run view with the story."), [
      "Alex's Your run view",
    ]);
  });

  it("tells Friday's Operate that an ETA run skips the settlement steps", () => {
    assert.match(lineText("friday", "operate"), /ETA run, skip both: select Terminate the ETA/);
  });

  it("keeps Midweek's lines under the task whose cards they describe", () => {
    assert.match(STUCK.midweek.evaluate.question, /comparison/i);
    assert.match(STUCK.midweek.return.answer, /RECOVERED/);
    for (const lab of WEEK_IDS)
      assert.doesNotMatch(lineText(lab, "skill"), /expected-behavior/i, lab);
  });
});
