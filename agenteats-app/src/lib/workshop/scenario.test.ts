/* The presentation layer owns no scenario fact.
 *
 * A component may display a current PID. It may not turn that PID into durable
 * approval authority; Friday's executable targets are semantic identities. So the
 * components and routes carry none of the scenario's identifiers, and branch on no
 * event id.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const SRC = join(import.meta.dirname, "..", "..");

function sources(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) out.push(...sources(path));
    else if (/\.tsx?$/.test(entry)) out.push(path);
  }
  return out;
}

/** Comments explain why a fact is banned, so they cannot be scanned for it. */
function code(path: string): string {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}



describe("presentation owns no scenario facts", () => {
  const files = [...sources(join(SRC, "components")), ...sources(join(SRC, "routes"))];

  it("scans a real set of files", () => {
    assert.ok(files.length > 15, `found ${files.length} presentation files`);
  });

  it("contains no PID, protected resource or catalog identifier", () => {
    const banned: [RegExp, string][] = [
      [/\b(55201|77012|77018|44109|84112|90211|77401)\b/, "a session PID"],
      [/catalog_xmin|backend_xmin/, "a vacuum-horizon field name"],
      [/pg_stat_activity|pg_stat_statements|pg_locks/, "a catalog relation"],
      [/reporting\.orders_90d|checkout\.get_cart/, "a scenario statement"],
      [/checkout\.payment|inventory\.reservation/, "a protected resource"],
      [/promo\.counter|idx_item_sku/, "a scenario object"],
      [/AuroraReplicaLag/, "an Aurora metric name"],
      [
        /aurora-(hot-query|connection-storm|vacuum-horizon|replica-lag)|locks-and-concurrency/,
        "a skill id",
      ],
    ];
    for (const file of files) {
      const body = code(file);
      for (const [pattern, what] of banned) {
        const hit = body.match(pattern);
        assert.ok(
          !hit,
          `${file.slice(SRC.length + 1)} contains ${what} (${hit?.[0]}). Scenario facts belong in the backend's data, never in a component.`,
        );
      }
    }
  });

  it("branches on no event id and no variant literal", () => {
    /* Per-event content branches are how the facts got into JSX in the first
       place. A panel may vary with a property of the event - "this event composes
       several skills" - but not with its name. */
    for (const file of files) {
      const body = code(file);
      assert.ok(
        !/eventId\s*===\s*["']/.test(body),
        `${file.slice(SRC.length + 1)} branches on an event id`,
      );
      assert.ok(
        !/variant\s*===\s*["']/.test(body),
        `${file.slice(SRC.length + 1)} branches on a variant literal`,
      );
    }
  });
});
