import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { DIAGNOSTICS, matchingTopic, statementAt } from "./diagnostic-sql.ts";

const ROOT = new URL("../../../../", import.meta.url);
const read = (path: string) => readFileSync(new URL(path, ROOT), "utf8");
const FOLDER = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
} as const;
const LABS = Object.keys(FOLDER) as (keyof typeof FOLDER)[];

/** Where each query starts in its lab's inspect.sql, as reviewed. A moved query fails here, so
 * the card's line is looked at again rather than silently trusted. */
const LINES = { midweek: [13, 20], friday: [13, 31], superbowl: [12, 36, 24] };

/** A psql `\set name '...'` shortcut's statement, with psql's doubled quotes undone. */
function shortcut(psqlrc: string, name: string): string | null {
  const line = psqlrc.split("\n").find((text) => text.startsWith(`\\set ${name} '`));
  return line ? line.slice(`\\set ${name} '`.length, -1).replaceAll("''", "'") : null;
}
const words = (sql: string) =>
  sql.replace(/\s+/g, " ").replaceAll("clock_timestamp()", "now()").trim();
/** The statement from its first line-initial FROM: the rows it reads, filters and orders. */
const fromClause = (sql: string) => sql.slice(sql.search(/^FROM /m));

describe("diagnostic SQL against each lab's inspect.sql", () => {
  for (const lab of LABS) {
    const file = read(`labs/${FOLDER[lab]}/inspect.sql`);
    const psqlrc = read(`labs/${FOLDER[lab]}/psqlrc`);
    const { topics, question } = DIAGNOSTICS[lab];

    it(`${lab}: asks one question and shows each reviewed query at its line`, () => {
      assert.match(question, /\?$/);
      assert.deepEqual(
        topics.map((topic) => statementAt(file, topic.starts)?.line),
        LINES[lab],
      );
      for (const topic of topics) {
        const statement = statementAt(file, topic.starts)!;
        const lines = file.split("\n");
        const end = statement.line - 1 + statement.sql.split("\n").length;
        assert.equal(statement.sql, lines.slice(statement.line - 1, end).join("\n"));
        assert.match(statement.sql, /^SELECT [\s\S]+;$/, topic.name);
        assert.equal(statement.sql.match(/;/g)?.length, 1, `${topic.name} is one statement`);
      }
    });

    it(`${lab}: each named shortcut reads the same rows in the lab's psql session`, () => {
      for (const topic of topics.filter((item) => item.shortcut)) {
        const session = shortcut(psqlrc, topic.shortcut!);
        assert.ok(session, `psqlrc defines :${topic.shortcut}`);
        const statement = statementAt(file, topic.starts)!;
        assert.ok(
          words(session).endsWith(words(fromClause(statement.sql))),
          `:${topic.shortcut} reads the rows of ${topic.name}`,
        );
      }
    });

    it(`${lab}: each reading names only columns its query returns`, () => {
      for (const topic of topics) {
        const sql = statementAt(file, topic.starts)!.sql;
        // The columns a query returns are named before its line-initial FROM.
        const returned = sql.slice(0, sql.search(/^FROM /m));
        const named = [...topic.reading.matchAll(/`([a-z][a-z0-9_]*)`/g)].map((match) => match[1]);
        assert.ok(named.length > 0, `${topic.name} names a column`);
        for (const column of named)
          assert.match(returned, new RegExp(`\\b${column}\\b`), `${topic.name}: ${column}`);
        assert.match(
          topic.doc.url,
          /^https:\/\/(docs\.aws\.amazon\.com|www\.postgresql\.org\/docs\/18)\//,
        );
      }
    });
  }
  it("search picks the first query a word appears in, within the lab", () => {
    const pick = (lab: (typeof LABS)[number], query: string) =>
      matchingTopic(
        DIAGNOSTICS[lab].topics.map((topic) => ({
          topic,
          statement: statementAt(read(`labs/${FOLDER[lab]}/inspect.sql`), topic.starts)!,
        })),
        query,
      );
    assert.equal(pick("friday", "pg_blocking_pids"), 0);
    assert.equal(pick("friday", "same_backend_as_registered"), 1);
    assert.equal(pick("superbowl", "backend_xid"), 1);
    assert.equal(pick("superbowl", "  N_DEAD_TUP "), 2);
    assert.equal(pick("superbowl", ":horizon"), 1);
    assert.equal(pick("friday", ":owners"), 1);
    assert.equal(pick("midweek", "pg_blocking_pids"), -1);
    assert.equal(pick("midweek", ""), -1);
  });
  it("a statement that is not in the file is not found", () => {
    assert.equal(statementAt("SELECT 1;\n", "SELECT 2;"), null);
    assert.equal(statementAt("SELECT 1\nFROM t\n", "SELECT 1"), null);
    assert.deepEqual(statementAt("-- x\r\nSELECT 1\r\nFROM t;\r\n", "SELECT 1"), {
      sql: "SELECT 1\nFROM t;",
      line: 2,
    });
  });
});
