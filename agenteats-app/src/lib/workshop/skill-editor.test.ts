import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  editorState,
  insertedDraft,
  parseDraft,
  restoreRule,
  runBlockedBySave,
  reconcileDisk,
  shortSha,
  uploadedText,
  uploadProblem,
} from "./skill-editor.ts";

const none = {
  dirty: false,
  saving: false,
  waiting: false,
  conflict: false,
  justSaved: false,
  missing: false,
};

describe("the editor's state", () => {
  it("names each state the prototype shows, with the strongest first", () => {
    assert.equal(editorState(none), "matches");
    assert.equal(editorState({ ...none, justSaved: true }), "saved");
    assert.equal(editorState({ ...none, dirty: true }), "unsaved");
    assert.equal(editorState({ ...none, dirty: true, conflict: true }), "changed");
    assert.equal(editorState({ ...none, dirty: true, saving: true, conflict: true }), "saving");
    assert.equal(editorState({ ...none, dirty: true, waiting: true, saving: true }), "waiting");
  });

  it("never calls a file saved or matching once the lab folder no longer holds it", () => {
    assert.equal(editorState({ ...none, missing: true }), "missing");
    assert.equal(editorState({ ...none, missing: true, justSaved: true }), "missing");
    assert.equal(editorState({ ...none, missing: true, dirty: true }), "missing");
    assert.equal(editorState({ ...none, missing: true, dirty: true, conflict: true }), "missing");
  });

  it("lets a save in progress outrank a missing file", () => {
    assert.equal(editorState({ ...none, missing: true, saving: true }), "saving");
    assert.equal(editorState({ ...none, missing: true, waiting: true, saving: true }), "waiting");
  });

  it("does not call a clean draft changed even when the file moved", () => {
    assert.equal(editorState({ ...none, conflict: true }), "matches");
  });
});

describe("a re-read of the file", () => {
  it("takes Code Editor's version only when nothing here is unsaved", () => {
    assert.equal(reconcileDisk({ base: "a", disk: "a", dirty: true }), "same");
    assert.equal(reconcileDisk({ base: "a", disk: "b", dirty: false }), "adopt");
    assert.equal(reconcileDisk({ base: "a", disk: "b", dirty: true }), "conflict");
  });

  it("accepts a deliberate revert, keeping any unsaved draft as a conflict", () => {
    assert.equal(reconcileDisk({ base: "new", disk: "old", dirty: false }), "adopt");
    assert.equal(reconcileDisk({ base: "new", disk: "old", dirty: true }), "conflict");
  });
});

describe("small helpers", () => {
  it("shows six characters of the digest", () => {
    assert.equal(shortSha("7c41e2" + "0".repeat(58)), "7c41e2");
  });

  it("trims the blank lines around an inserted section body, keeping its own indentation", () => {
    assert.equal(insertedDraft("\n\n- [a_b] one\n  two\n\n"), "- [a_b] one\n  two");
    assert.equal(insertedDraft("  - kept"), "  - kept");
    assert.equal(insertedDraft(""), "");
  });
});

describe("a draft kept across a reload", () => {
  const sha = "a".repeat(64);
  const heads = ["Execution sequence", "Validation"];
  const kept = { sha256: sha, drafts: { Validation: "- mine" } };

  it("reads only a well formed record of the sections it knows", () => {
    assert.deepEqual(
      parseDraft(JSON.stringify({ ...kept, drafts: { ...kept.drafts, Other: "x" } }), heads),
      kept,
    );
    for (const raw of [
      null,
      "",
      "{",
      "[]",
      JSON.stringify({ sha256: "x", drafts: {} }),
      JSON.stringify({ sha256: sha, drafts: { Other: "x" } }),
      JSON.stringify({ sha256: sha, drafts: { Validation: 3 } }),
    ])
      assert.equal(parseDraft(raw, heads), null);
  });

  it("restores it when the file is the one it was written against", () => {
    assert.equal(restoreRule(kept, { sha256: sha, drafts: { Validation: "TODO" } }), "restore");
  });

  it("makes it a choice when the file moved on, and drops it when it equals the file", () => {
    assert.equal(
      restoreRule(kept, { sha256: "b".repeat(64), drafts: { Validation: "TODO" } }),
      "moved",
    );
    assert.equal(
      restoreRule(kept, { sha256: "b".repeat(64), drafts: { Validation: "- mine" } }),
      "none",
    );
    assert.equal(restoreRule(null, { sha256: sha, drafts: {} }), "none");
  });
});

describe("Run live comparison after the draft's save", () => {
  it("starts only when the save landed, and points a moved file to the panel", () => {
    assert.equal(runBlockedBySave("saved"), null);
    assert.match(runBlockedBySave("changed")!, /Keep mine or Take Code Editor's/);
    assert.match(runBlockedBySave("failed")!, /nothing was compared/);
  });
});

describe("an uploaded SKILL.md", () => {
  const SECTIONS = ["Execution sequence", "Validation"];
  const FILE =
    "---\nname: x\n---\n\n## Execution sequence\n\n- [a] Do it.\n\n## Validation\n\nProof.\n";

  it("is stored as Code Editor would save it: no byte-order mark, Unix line ends", () => {
    assert.equal(uploadedText(`\uFEFF${FILE.replaceAll("\n", "\r\n")}`), FILE);
  });
  it("is accepted with every section heading of the lab", () => {
    assert.equal(uploadProblem(FILE, SECTIONS, 32_000), null);
  });
  it("is refused when it is another file, empty, too long or not UTF-8", () => {
    assert.match(
      uploadProblem("# Runbook\n\n## Supported actions\n", SECTIONS, 32_000) ?? "",
      /no "## Execution sequence" heading, so it is not this lab's SKILL\.md/,
    );
    assert.equal(uploadProblem(" \n", SECTIONS, 32_000), "That file is empty.");
    assert.match(uploadProblem(FILE, SECTIONS, 20) ?? "", /at most 20\.$/);
    assert.match(uploadProblem(`${FILE}\uFFFD`, SECTIONS, 32_000) ?? "", /not UTF-8 text/);
  });
  it("counts UTF-8 bytes as the authored-file save does", () => {
    const pizza = `${FILE}${"\u{1F355}".repeat(10)}`;
    assert.match(uploadProblem(pizza, SECTIONS, [...pizza].length) ?? "", /UTF-8 bytes/);
    assert.equal(uploadProblem(pizza, SECTIONS, new TextEncoder().encode(pizza).length), null);
  });
});
