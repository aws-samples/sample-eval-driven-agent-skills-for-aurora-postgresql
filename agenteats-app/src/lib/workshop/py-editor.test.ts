import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  BLOCK_END,
  BLOCK_START,
  blockDraft,
  composeFile,
  contextLines,
  cursorPlace,
  draftProblem,
  editableText,
  indentEdit,
  insertedStatus,
  insertAtCursor,
  parsePyDraft,
  planInsertion,
  restoreDraft,
  serializePyDraft,
  splitBlock,
  tooLarge,
  unavailableMessage,
} from "./py-editor.ts";

const root = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, root), "utf8");
const STARTERS = [
  "labs/01-midweek-munch/evaluator-starter.py",
  "labs/02-friday-frenzy/evaluator-starter.py",
  "labs/03-super-bowl-sunday/evaluator-starter.py",
];
const REFERENCES = STARTERS.map((path) =>
  path.replace("evaluator-starter.py", "reference/evaluator.py"),
);

describe("the markers", () => {
  it("are the ones the CLI replaces and the host enforces", () => {
    const cli = read("scripts/workshop.py");
    assert.ok(cli.includes(`START, END = "${BLOCK_START}", "${BLOCK_END}"`));
    const host = read("backend/workshop_backend/workspace_files.py");
    assert.ok(host.includes(`BLOCK_START = "${BLOCK_START}"`));
    assert.ok(host.includes(`BLOCK_END = "${BLOCK_END}"`));
  });

  it("appear once each, in order, in every starter and solution", () => {
    for (const path of [...STARTERS, ...REFERENCES]) {
      const split = splitBlock(read(path));
      assert.ok(split, path);
      assert.ok(split.block.startsWith("\n") && split.block.endsWith("\n"), path);
    }
  });
});

describe("the evaluator block", () => {
  const text = read(STARTERS[1]);

  it("is what the editor shows, without the break after START and before END", () => {
    const draft = editableText("evaluator.py", text)!;
    assert.ok(draft.startsWith("        decision = evidence"));
    assert.ok(draft.endsWith('evidence["settlement"])["passed"]\n        )'));
  });

  it("puts every untouched file back byte for byte", () => {
    for (const path of [...STARTERS, ...REFERENCES]) {
      const file = read(path);
      assert.equal(composeFile("evaluator.py", file, editableText("evaluator.py", file)!), file);
    }
  });

  it("changes only the block when the draft changes", () => {
    const next = composeFile("evaluator.py", text, "        return True");
    const split = splitBlock(next)!;
    assert.equal(split.head, splitBlock(text)!.head);
    assert.equal(split.tail, splitBlock(text)!.tail);
    assert.equal(split.block, "\n        return True\n");
  });

  it("cannot be edited without exactly one pair of markers, in order", () => {
    for (const broken of [
      text.replace(BLOCK_END, ""),
      text.replace(BLOCK_START, ""),
      text + BLOCK_END,
      text.replace(BLOCK_START, BLOCK_START + "\n" + BLOCK_START),
      text.replace(BLOCK_START, "TMP").replace(BLOCK_END, BLOCK_START).replace("TMP", BLOCK_END),
    ])
      assert.equal(editableText("evaluator.py", broken), null);
    assert.equal(
      composeFile("evaluator.py", text.replace(BLOCK_END, ""), "x"),
      text.replace(BLOCK_END, ""),
    );
  });

  it("keeps a block without edge line breaks as it was", () => {
    const odd = `a\n${BLOCK_START}body${BLOCK_END}\nb\n`;
    assert.equal(blockDraft("body"), "body");
    assert.equal(composeFile("evaluator.py", odd, "body"), odd);
  });

  it("refuses a draft that types a marker", () => {
    assert.ok(draftProblem("evaluator.py", "x\n        # WORKSHOP END\ny"));
    assert.ok(draftProblem("evaluator.py", "# WORKSHOP START"));
    assert.equal(draftProblem("evaluator.py", "return False"), null);
    assert.equal(draftProblem("grader.py", "# WORKSHOP START"), null);
  });
});

describe("grader.py", () => {
  it("is edited as a whole", () => {
    assert.equal(editableText("grader.py", "a\nb\n"), "a\nb\n");
    assert.equal(composeFile("grader.py", "old", "new"), "new");
  });
});

describe("the kept draft", () => {
  const sha = "a".repeat(64);
  it("round trips and refuses a malformed record", () => {
    assert.deepEqual(parsePyDraft(serializePyDraft({ sha256: sha, draft: "x" })), {
      sha256: sha,
      draft: "x",
    });
    for (const bad of [null, "", "{", "[]", '{"sha256":"x","draft":"y"}', `{"sha256":"${sha}"}`])
      assert.equal(parsePyDraft(bad), null);
  });

  it("is restored only while the file is the version it was written against", () => {
    const record = { sha256: sha, draft: "mine" };
    assert.equal(restoreDraft(null, { sha256: sha, text: "x" }), "none");
    assert.equal(restoreDraft(record, { sha256: sha, text: "mine" }), "none");
    assert.equal(restoreDraft(record, { sha256: sha, text: "theirs" }), "restore");
    assert.equal(restoreDraft(record, { sha256: "b".repeat(64), text: "theirs" }), "moved");
  });
});

describe("the size", () => {
  it("counts bytes as the host does", () => {
    assert.equal(tooLarge("x".repeat(32_000)), false);
    assert.equal(tooLarge("x".repeat(32_001)), true);
    assert.equal(tooLarge("λ".repeat(16_001)), true);
  });
});

describe("Tab in the editor", () => {
  it("inserts one indent at a caret", () => {
    assert.deepEqual(indentEdit({ text: "ab", start: 1, end: 1 }, false), {
      text: "a    b",
      start: 5,
      end: 5,
    });
  });

  it("indents every line a selection touches and keeps the selection over the same text", () => {
    const result = indentEdit({ text: "x\ny\nz", start: 0, end: 3 }, false);
    assert.equal(result.text, "    x\n    y\nz");
    assert.equal(result.text.slice(result.start, result.end), "x\n    y");
  });

  it("does not indent the line after a selection that ends at a line break", () => {
    assert.equal(indentEdit({ text: "x\ny\n", start: 0, end: 2 }, false).text, "    x\ny\n");
  });

  it("removes up to one indent from each line, never into the text", () => {
    const result = indentEdit({ text: "      a\n  b\nc", start: 0, end: 11 }, true);
    assert.equal(result.text, "  a\nb\nc");
    assert.deepEqual(indentEdit({ text: "ab", start: 1, end: 1 }, true).text, "ab");
  });
});

describe("a missing file", () => {
  it("offers Create my files and says what a deleted file loses", () => {
    for (const file of ["evaluator.py", "grader.py"] as const)
      assert.equal(
        unavailableMessage(file, "friday", "missing"),
        `Your ${file} is missing. Select Create my files to put back its starting code; your other files are kept, and your edits to it are gone either way.`,
      );
    assert.equal(
      unavailableMessage("worksheet.md", "friday", "missing"),
      "Your worksheet.md is missing. Select Create my files to put back its starting notes; your other files are kept, and your edits to it are gone either way.",
    );
  });
});

describe("the lines above the block", () => {
  it("are the def and try that explain the block's indent, in every starter", () => {
    for (const path of [...STARTERS, ...REFERENCES]) {
      assert.deepEqual(contextLines("evaluator.py", read(path)), [
        "def recovered(evidence: dict) -> bool:",
        "    try:",
      ]);
    }
  });

  it("skip docstrings, comments and blank lines", () => {
    const text = `def f():\n    """Why:"""\n    # note:\n\n    try:\n${BLOCK_START}\n        x\n${BLOCK_END}\n`;
    assert.deepEqual(contextLines("evaluator.py", text), ["def f():", "    try:"]);
  });

  it("never show a line inside an unclosed multi-line docstring", () => {
    const text = `def f():\n    """Notes:\n    if edited:\n    Notes:\n    try:\n${BLOCK_START}\n        x\n${BLOCK_END}\n`;
    assert.deepEqual(contextLines("evaluator.py", text), ["def f():"]);
    const closed = `def f():\n    """\n    Notes:\n    if edited:\n    """\n    try:\n${BLOCK_START}\n        x\n${BLOCK_END}\n`;
    assert.deepEqual(contextLines("evaluator.py", closed), ["def f():", "    try:"]);
  });

  it("keep a scope header that has a trailing comment", () => {
    const text = `def f():\n    try:  # guard\n${BLOCK_START}\n        x\n${BLOCK_END}\n`;
    assert.deepEqual(contextLines("evaluator.py", text), ["def f():", "    try:  # guard"]);
  });

  it("show the first line of a def that spans several lines", () => {
    const text = `def f(\n    evidence: dict,\n    extra: str = "a:",\n) -> bool:\n    try:\n${BLOCK_START}\n        x\n${BLOCK_END}\n`;
    assert.deepEqual(contextLines("evaluator.py", text), ["def f(", "    try:"]);
  });

  it("read a file with CRLF line ends", () => {
    const text = read(STARTERS[0]).replace(/\n/g, "\r\n");
    assert.deepEqual(contextLines("evaluator.py", text), [
      "def recovered(evidence: dict) -> bool:",
      "    try:",
    ]);
  });

  it("skip a helper function added above the def", () => {
    const text = `def helper(x):\n    if x:\n        return 1\n    return 0\n\n\ndef recovered(e):\n    try:\n${BLOCK_START}\n        x\n${BLOCK_END}\n`;
    assert.deepEqual(contextLines("evaluator.py", text), ["def recovered(e):", "    try:"]);
  });

  it("are empty for grader.py and for an evaluator.py the editor cannot split", () => {
    const text = read(STARTERS[0]);
    assert.deepEqual(contextLines("grader.py", text), []);
    assert.deepEqual(contextLines("evaluator.py", text.replace(BLOCK_START, "")), []);
  });
});

describe("putting a field's Python at the cursor", () => {
  const field = 'evidence["decision"]["owner"]';
  const code = "    decision = evidence\n    ok = ()\n";

  it("inserts at the caret and leaves every other character, indentation included, as it was", () => {
    const at = code.indexOf("()") + 1;
    const next = insertAtCursor({ text: code, start: at, end: at }, field);
    assert.equal(next.text, `    decision = evidence\n    ok = (${field})\n`);
    assert.equal(next.start, at + field.length);
    assert.equal(next.end, next.start);
    assert.equal(next.text.replace(field, ""), code);
  });

  it("replaces a selection, whichever way it was dragged", () => {
    assert.equal(insertAtCursor({ text: "a XX b", start: 2, end: 4 }, "Y").text, "a Y b");
    assert.deepEqual(insertAtCursor({ text: "a XX b", start: 4, end: 2 }, "Y"), {
      text: "a Y b",
      start: 3,
      end: 3,
    });
  });

  it("works in an empty box and at both ends", () => {
    assert.equal(insertAtCursor({ text: "", start: 0, end: 0 }, field).text, field);
    assert.equal(insertAtCursor({ text: "x", start: 0, end: 0 }, "y").text, "yx");
    assert.equal(insertAtCursor({ text: "x", start: 1, end: 1 }, "y").text, "xy");
  });
});

describe("where an insertion went", () => {
  it("counts the line and column from 1, as an editor shows them", () => {
    assert.deepEqual(cursorPlace("abc\n  def", 0), { line: 1, column: 1 });
    assert.deepEqual(cursorPlace("abc\n  def", 3), { line: 1, column: 4 });
    assert.deepEqual(cursorPlace("abc\n  def", 4), { line: 2, column: 1 });
    assert.deepEqual(cursorPlace("abc\n  def", 9), { line: 2, column: 6 });
  });

  it("stays inside the text for an offset past either end", () => {
    assert.deepEqual(cursorPlace("ab", 99), { line: 1, column: 3 });
    assert.deepEqual(cursorPlace("ab", -4), { line: 1, column: 1 });
    assert.deepEqual(cursorPlace("", 0), { line: 1, column: 1 });
  });
});

describe("planning an insertion", () => {
  it("says it changed the text, and where it went", () => {
    const plan = planInsertion({ text: "a\n  b", start: 5, end: 5 }, "X");
    assert.equal(plan.next.text, "a\n  bX");
    assert.equal(plan.changed, true);
    assert.equal(plan.said, "Put X at line 2, column 4 of the box.");
  });

  it("says it changed nothing when a selection is replaced by the same words", () => {
    const plan = planInsertion({ text: "k = evidence['a']", start: 4, end: 17 }, "evidence['a']");
    assert.equal(plan.changed, false);
    assert.equal(plan.next.text, "k = evidence['a']");
    assert.equal(plan.next.start, 17);
  });

  it("says the same place for the second of two fields, which differs from the first", () => {
    const first = planInsertion({ text: "", start: 0, end: 0 }, "a");
    const second = planInsertion(first.next, "a");
    assert.notEqual(first.said, second.said);
  });
});

describe("the one live status", () => {
  it("differs on every press, even when the same words are said twice", () => {
    const said = "Put X at line 1, column 1 of the box.";
    const texts = [1, 2, 3, 4].map((count) => insertedStatus(said, count));
    for (let i = 1; i < texts.length; i += 1) assert.notEqual(texts[i], texts[i - 1]);
    assert.ok(texts.every((text) => text.replace("\u200b", "") === said));
  });
});
