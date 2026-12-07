import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { existsSync, readFileSync } from "node:fs";
import ts from "typescript";
import {
  constantAnswerHint,
  evidenceFields,
  fieldsOfHeld,
  evidenceText,
  FIELDS_CASE,
  loadCases,
  loadCheckResults,
  outcomesByCase,
  submitRanOnOtherFile,
  practiceCheckedOtherFile,
  practiceFirst,
  type CheckResults,
  type CaseOutcome,
} from "./practice-cases.ts";

const row = (over: Partial<CaseOutcome>): CaseOutcome => ({
  case: "complete_recovery",
  expected: true,
  passed: false,
  actual: "False",
  hint: null,
  ...over,
});

describe("a check that answers the same thing every time", () => {
  it("says so for False everywhere, as the CLI does", () => {
    const hint = constantAnswerHint([row({}), row({ case: "x", expected: false, passed: true })]);
    assert.match(hint!, /returned False for every case/);
  });

  it("says so for True everywhere", () => {
    const hint = constantAnswerHint([
      row({ actual: "True", passed: true }),
      row({ case: "x", expected: false, actual: "True" }),
    ]);
    assert.match(hint!, /returned True for every case/);
  });

  it("stays quiet for mixed answers, for an error and for a constant that is right", () => {
    assert.equal(constantAnswerHint([row({}), row({ actual: "True", passed: true })]), null);
    assert.equal(constantAnswerHint([row({ actual: undefined, error: "KeyError: x" })]), null);
    assert.equal(constantAnswerHint([row({ expected: false, passed: true })]), null);
  });
});

describe("a case's evidence", () => {
  it("is indented JSON", () => {
    assert.equal(evidenceText({ evidence: { a: [1] } }), '{\n  "a": [\n    1\n  ]\n}');
  });

  it("lists practice cases before the regression cases, keeping their order", () => {
    const cases = [
      { name: "r1", suite: "regression" as const, expected: false },
      { name: "p1", suite: "practice" as const, expected: true },
      { name: "r2", suite: "regression" as const, expected: false },
      { name: "p2", suite: "practice" as const, expected: false },
    ];
    assert.deepEqual(
      practiceFirst(cases).map((item) => item.name),
      ["p1", "p2", "r1", "r2"],
    );
  });
});

describe("the case list", () => {
  it("reads every lab's list as the host serves it, capitals after the first letter included", async () => {
    const fixture = JSON.parse(
      readFileSync(
        new URL("../../../../experiments/scenarios/tests/practice-cases.json", import.meta.url),
        "utf8",
      ),
    );
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const cases = fixture[lab].map(
        ({ name, suite, expected }: { name: string; suite: string; expected: boolean }) => ({
          name,
          suite,
          expected,
        }),
      );
      const fetchImpl = (async () =>
        new Response(JSON.stringify({ lab, cases }), { status: 200 })) as typeof fetch;
      const read = await loadCases(lab, { fetchImpl });
      assert.equal(read.state, "ok", lab);
      assert.equal(read.state === "ok" && read.value.cases.length, cases.length);
    }
  });
});

describe("whether the newest practice check ran on the evaluator.py as saved", () => {
  const A = "a".repeat(64);
  const B = "b".repeat(64);
  const result = (sha: string | null): CheckResults => ({
    lab: "midweek",
    file: "result-practice-0123456789ab.json",
    completed_at: "2026-11-22T12:00:00Z",
    passed: true,
    evaluator_sha256: sha,
    matches_current_evaluator: true,
    outcomes: [row({ passed: true })],
    submit: null,
  });

  it("is false for the file the check ran on", () => {
    assert.equal(practiceCheckedOtherFile(result(A), A), false);
  });

  it("is true once the saved file has another digest, however the host last answered", () => {
    assert.equal(practiceCheckedOtherFile(result(A), B), true);
  });

  it("is true for a result that names no file, as the host says", () => {
    assert.equal(practiceCheckedOtherFile(result(null), A), true);
  });

  it("says nothing before a result or the saved file is read", () => {
    assert.equal(practiceCheckedOtherFile(null, A), false);
    assert.equal(practiceCheckedOtherFile(result(A), null), false);
    assert.equal(practiceCheckedOtherFile(result(A), undefined), false);
  });
});

describe("the newest submit result beside the newest check result", () => {
  const A = "a".repeat(64);
  const regression = (over: Partial<CaseOutcome>) => row({ case: "missing_evidence", ...over });
  const submit = (outcomes: CaseOutcome[]): NonNullable<CheckResults["submit"]> => ({
    file: "result-regression-0123456789ab.json",
    completed_at: "2026-11-22T12:05:00Z",
    passed: outcomes.every((item) => item.passed),
    evaluator_sha256: A,
    matches_current_evaluator: true,
    outcomes,
  });
  const result = (over: Partial<CheckResults>): CheckResults => ({
    lab: "midweek",
    file: "result-practice-0123456789ab.json",
    completed_at: "2026-11-22T12:00:00Z",
    passed: true,
    evaluator_sha256: A,
    matches_current_evaluator: true,
    outcomes: [row({ passed: true, actual: "True" })],
    submit: null,
    ...over,
  });

  it("reads a failing submit case from the host's answer", async () => {
    const failing = regression({ expected: false, actual: "True", hint: "Reject it." });
    const body = { ...result({ submit: submit([failing]) }) };
    const fetchImpl = (async () =>
      new Response(JSON.stringify(body), { status: 200 })) as typeof fetch;
    const read = await loadCheckResults("midweek", { fetchImpl });
    assert.equal(read.state, "ok");
    assert.equal(read.state === "ok" && read.value.submit?.passed, false);
  });

  it("reads an answer with no submit result as null, and refuses a missing field", async () => {
    const answer = (body: object) =>
      loadCheckResults("midweek", {
        fetchImpl: (async () =>
          new Response(JSON.stringify(body), { status: 200 })) as typeof fetch,
      });
    assert.equal((await answer(result({}))).state, "ok");
    const { submit: _omitted, ...without } = result({});
    assert.notEqual((await answer(without)).state, "ok");
  });

  it("shows a failing submit case as a failed outcome by name", () => {
    const failing = regression({ expected: false, actual: "True", hint: "Reject it." });
    const byName = outcomesByCase(result({ submit: submit([failing]) }));
    assert.equal(byName.get("missing_evidence")?.passed, false);
    assert.equal(byName.get("complete_recovery")?.passed, true);
  });

  it("is empty before a check and holds only the check's cases before a submit", () => {
    assert.equal(outcomesByCase(null).size, 0);
    assert.deepEqual([...outcomesByCase(result({})).keys()], ["complete_recovery"]);
  });

  it("marks the new cases as from an earlier evaluator.py once the host says the file changed", () => {
    const run = (matches: boolean) =>
      result({
        submit: { ...submit([regression({ passed: true })]), matches_current_evaluator: matches },
      });
    assert.equal(submitRanOnOtherFile(run(true)), false);
    assert.equal(submitRanOnOtherFile(run(false)), true);
    assert.equal(submitRanOnOtherFile(result({})), false, "no submit says nothing");
    assert.equal(submitRanOnOtherFile(null), false);
  });
});

describe("the fields in a case's evidence", () => {
  const root = new URL("../../../../", import.meta.url);
  const cases = JSON.parse(
    readFileSync(new URL("experiments/scenarios/tests/practice-cases.json", root), "utf8"),
  ) as Record<string, { name: string; evidence: Record<string, unknown> }[]>;
  const recordOf = (lab: string) => cases[lab].find((item) => item.name === FIELDS_CASE)!.evidence;
  const expressions = (lab: string) => evidenceFields(recordOf(lab)).map((f) => f.expression);

  it("lists each lab's names from its complete_recovery record, as Python that reads them", () => {
    assert.ok(
      expressions("midweek").includes('evidence["configuration"]["redundant_setting_removed"]'),
    );
    assert.ok(
      expressions("midweek").includes('evidence["configuration"]["acknowledged_services"]'),
    );
    assert.ok(expressions("friday").includes('evidence["decision"]["owner"]'));
    assert.ok(expressions("friday").includes('evidence["checkpoint_committed"]'));
    assert.ok(expressions("friday").includes('evidence["settlement"]["payments"]'));
    assert.ok(expressions("superbowl").includes('evidence["slot_preserved"]'));
    assert.ok(expressions("superbowl").includes('evidence["horizon"]["holder_released"]'));
    assert.ok(expressions("superbowl").includes('evidence["kitchen"]["acknowledgements"]'));
  });

  it("labels a field by where it sits and keeps the record's order", () => {
    const fields = evidenceFields({ b: { x: 1, y: [1] }, a: true });
    assert.deepEqual(fields, [
      { label: "b.x", expression: 'evidence["b"]["x"]' },
      { label: "b.y", expression: 'evidence["b"]["y"]' },
      { label: "a", expression: 'evidence["a"]' },
    ]);
  });

  it("reads the record it is given, so a new name appears and a removed one goes", () => {
    const before = recordOf("friday");
    const added = evidenceFields({ ...before, brand_new: { inner: 1 } }).map((f) => f.label);
    assert.ok(added.includes("brand_new.inner"));
    const { checkpoint_committed: _gone, ...without } = before;
    assert.ok(!evidenceFields(without).some((f) => f.label === "checkpoint_committed"));
  });

  it("makes an empty record or an empty section a field, and an empty case nothing", () => {
    assert.deepEqual(evidenceFields({}), []);
    assert.deepEqual(evidenceFields({ a: {} }), [{ label: "a", expression: 'evidence["a"]' }]);
  });

  it("quotes a key as Python reads it", () => {
    assert.equal(evidenceFields({ 'a"b': 1 })[0].expression, 'evidence["a\\"b"]');
  });

  it("names every field the solutions read, without reading a solution itself", () => {
    for (const [lab, folder] of [
      ["midweek", "01-midweek-munch"],
      ["friday", "02-friday-frenzy"],
      ["superbowl", "03-super-bowl-sunday"],
    ]) {
      const solution = readFileSync(new URL(`labs/${folder}/reference/evaluator.py`, root), "utf8");
      const listed = expressions(lab);
      const reads = [...solution.matchAll(/evidence(?:\["[a-z_]+"\])+/g)].map((m) => m[0]);
      assert.ok(reads.length > 0, lab);
      for (const read of reads)
        assert.ok(
          listed.some((expression) => expression === read || expression.startsWith(`${read}[`)),
          `${lab}: ${read} is not a field of the evidence`,
        );
    }
  });

  it("offers fields only from the record the page holds for the case", () => {
    const record = { lab: "friday", name: FIELDS_CASE, suite: "practice", expected: true } as const;
    const held = { state: "ok", value: { ...record, evidence: recordOf("friday") } } as never;
    assert.deepEqual(
      fieldsOfHeld(held).map((f) => f.expression),
      expressions("friday"),
    );
    const other = { state: "ok", value: { ...record, evidence: { only: { here: 1 } } } } as never;
    assert.deepEqual(
      fieldsOfHeld(other).map((f) => f.expression),
      ['evidence["only"]["here"]'],
    );
  });

  it("offers nothing while the record is being read, not asked for or could not be read", () => {
    assert.deepEqual(fieldsOfHeld(undefined), []);
    assert.deepEqual(fieldsOfHeld("reading"), []);
    assert.deepEqual(fieldsOfHeld({ state: "unavailable", reason: "x" } as never), []);
  });
});

describe("what the evaluator.py editor can reach", () => {
  const src = new URL("../../", import.meta.url).pathname;
  const resolveImport = (spec: string, from: string): string | null => {
    const base = spec.startsWith("@/")
      ? `${src}${spec.slice(2)}`
      : spec.startsWith(".")
        ? new URL(spec, `file://${from}`).pathname
        : null;
    if (!base) return null;
    return (
      ["", ".ts", ".tsx", "/index.ts", "/index.tsx"]
        .map((suffix) => base + suffix)
        .find((path) => /\.tsx?$/.test(path) && existsSync(path)) ?? null
    );
  };
  /** Every source module `entry` imports, directly or through others, from its import declarations. */
  const reachable = (entry: string): string[] => {
    const seen = new Set<string>();
    const queue = [entry];
    while (queue.length) {
      const file = queue.pop()!;
      if (seen.has(file)) continue;
      seen.add(file);
      const parsed = ts.createSourceFile(file, readFileSync(file, "utf8"), ts.ScriptTarget.ES2022);
      for (const node of parsed.statements) {
        if (!ts.isImportDeclaration(node) && !ts.isExportDeclaration(node)) continue;
        const spec = node.moduleSpecifier;
        const next = spec && ts.isStringLiteral(spec) ? resolveImport(spec.text, file) : null;
        if (next) queue.push(next);
      }
    }
    return [...seen].map((file) => file.slice(src.length));
  };
  const SOLUTION_OR_SUPPLIED = [
    "lib/workshop/reference.ts",
    "components/ops/recovery-fill-card.tsx",
    "lib/workshop/recovery-todos.ts",
    "lib/workshop/todo-help.ts",
    "components/ops/todo-help.tsx",
    "lib/workshop/skill-fill.ts",
  ];

  it("imports no solution or supplied-conditions module, directly or through another", () => {
    const modules = reachable(`${src}components/ops/py-editor-panels.tsx`);
    assert.ok(modules.includes("lib/workshop/practice-cases.ts"), "the walk found the fields code");
    assert.ok(modules.length > 5, "the walk followed the imports");
    for (const banned of SOLUTION_OR_SUPPLIED) {
      assert.ok(existsSync(`${src}${banned}`), `${banned} is still where this test looks`);
      assert.ok(!modules.includes(banned), `py-editor-panels.tsx reaches ${banned}`);
    }
  });

  it("would see a solution module if the panel imported one", () => {
    const entry = `${src}components/ops/recovery-fill-card.tsx`;
    assert.ok(reachable(entry).includes("lib/workshop/recovery-todos.ts"));
  });
});
