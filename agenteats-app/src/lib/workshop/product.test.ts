/* Product contracts: the promises the interface makes about itself.
 *
 * These are the ones a redesign breaks quietly. A route that claims a real AWS
 * invocation, a control whose only accessible name is an icon, a component tree no
 * route reaches - none of it fails a typecheck, and all of it is a defect in a
 * product an instructor projects and an engineer drives by keyboard.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

import { AGENT_NAME, AGENT_ROLE, AGENT_LABEL } from "./agent-name.ts";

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

/** Comments explain why a claim is banned, so they cannot be scanned for it. */
function code(path: string): string {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

const ALL_FILES = [...sources(join(SRC, "components")), ...sources(join(SRC, "routes"))];

describe("truth boundary", () => {
  it("keeps the participant Ops route off the deterministic simulator", () => {
    const route = code(join(SRC, "routes", "lab", "$eventId.tsx"));
    assert.doesNotMatch(route, /lib\/sim|useSim|AppShell/);
    assert.match(route, /WeekNotebook/);
    assert.doesNotMatch(route, /LiveOpsWorkspace|!legacy/);
  });

  it("keeps the customer map's tile and basemap free of the retired simulator", () => {
    // The lab's map is one constant tile: the canvas fills it, and a strip along its bottom
    // holds the phases, the customers and their status. No second, unreachable layout.
    const tile = code(join(SRC, "components", "ops", "week-scenario-map.tsx"));
    assert.match(tile, /data-map-canvas className="absolute inset-0"/);
    assert.match(tile, /data-map-strip/);
    assert.match(tile, /Illustration of the scenario, not your run/);
    assert.match(tile, /Example locations, not live/);
    const fallback = code(join(SRC, "components", "ops", "scenario-map-frame.tsx"));
    assert.doesNotMatch(fallback, /ScenarioMapFrame|compact/, "no second, unreachable layout");

    const basemap = code(join(SRC, "components", "ops", "nyc-basemap.tsx"));
    assert.match(basemap, /from "@\/lib\/workshop\/nyc"/);
    assert.doesNotMatch(basemap, /PINS, ZONES \} from "@\/lib\/sim\/model"/);
    assert.match(basemap, /const size = pin\.kind === "customer" \? 34 : 30/);
    assert.match(basemap, /anchor: "center"/);
    assert.match(basemap, /focusOrderIds/);
    assert.doesNotMatch(basemap, /bounds: initialBounds/);
    assert.match(basemap, /requestAnimationFrame/);
    assert.match(basemap, /instance\.resize\(\)/);
    assert.match(basemap, /duration:\s*0/);
    assert.match(basemap, /if \(personaPinIds\.has\(pin\.id\)\) continue/);
    assert.doesNotMatch(basemap, /window\.setTimeout/);
    assert.doesNotMatch(basemap, /instance\.easeTo/);

    const styles = readFileSync(join(SRC, "styles.css"), "utf8");
    assert.match(styles, /\.ae-marker\s*\{[^}]*position:\s*absolute/s);
    assert.match(styles, /\.ae-marker\.is-stalled\s*\{[^}]*background:\s*var\(--color-ink\)/s);
    assert.match(styles, /\.ae-persona\s*\{[^}]*position:\s*absolute/s);
    assert.match(styles, /\.ae-marker-alert\s*\{[^}]*left:\s*50%/s);
  });

  it("claims no real invocation anywhere in the product", () => {
    for (const file of ALL_FILES) {
      const body = code(file);
      for (const claim of [
        "published to AWS successfully",
        "Published successfully",
        "Live custom agent",
        "Invocation completed",
        "connected to Aurora",
        "querying Database Insights",
      ]) {
        assert.ok(!body.includes(claim), `${file.slice(SRC.length + 1)} claims "${claim}"`);
      }
    }
  });

});

describe("accessible controls", () => {
  it("labels every icon-only control", () => {
    /* An icon with no accessible name is a mystery control. Anything whose only
       child is an icon component must carry an aria-label. */
    for (const file of ALL_FILES) {
      const body = code(file);
      const buttons = body.match(/<button[\s\S]{0,600}?<\/button>/g) ?? [];
      for (const button of buttons) {
        const iconOnly =
          /<(ArrowRight|ArrowUpRight|Play|Pause|ChevronDown|Check|Lock|Gauge|Search|Plus|Minus|X)\b/.test(
            button,
          ) && !/>[^<>{}]*[A-Za-z]{3}/.test(button.replace(/className="[^"]*"/g, ""));
        if (iconOnly) {
          assert.match(
            button,
            /aria-label|sr-only/,
            `${file.slice(SRC.length + 1)} has an icon-only control with no name`,
          );
        }
      }
    }
  });
});

describe("reachable surface", () => {
  it("ships no unreachable component tree and no forbidden names", () => {
    assert.equal(existsSync(join(SRC, "components", "app")), false);
    assert.equal(existsSync(join(SRC, "lib", "sim")), false);
    // Widened beyond ALL_FILES: a retired name can survive in src/lib data files
    // that no component or route re-exports verbatim. Test files are excluded
    // because this file's own regex literals would otherwise match themselves.
    const nameGuardFiles = [
      ...ALL_FILES,
      ...sources(join(SRC, "lib")).filter((file) => !file.endsWith(".test.ts")),
    ];
    for (const file of nameGuardFiles) {
      const body = code(file);
      assert.doesNotMatch(
        body,
        /OpsConsole|Ops Console/,
        `${file.slice(SRC.length + 1)} uses the retired hub name`,
      );
      // The retired Midweek story: its tool names, its table, its version numbers,
      // and the variant letters a participant must never see. A data table under
      // src/lib can carry all of these while every component reads none of them.
      assert.doesNotMatch(
        body,
        /inspect_top_sql|reporting\.orders_90d|starter version|Variant [AB]\b|v0\.9\.1|v1\.1\.0/,
        `${file.slice(SRC.length + 1)} uses retired Midweek vocabulary`,
      );
    }
  });

  it("links to nothing in the source repository, which a participant cannot open", () => {
    // The participant's copy of the source is the archive on the event host (the guide's
    // Wrap-up). A link to the repository answers 404 for them, so no screen carries one.
    const shipped = [
      ...ALL_FILES,
      ...sources(join(SRC, "lib")).filter((file) => !file.endsWith(".test.ts")),
    ];
    for (const file of shipped)
      assert.doesNotMatch(
        code(file),
        /github\.com\/aws-samples\/sample-eval-driven/,
        `${file.slice(SRC.length + 1)} links to the source repository`,
      );
  });

  it("names the agent through the shared constant, never as a bare literal", () => {
    assert.equal(AGENT_NAME, "AgentEats Agent");
    assert.equal(AGENT_ROLE, "Agent");
    assert.equal(AGENT_LABEL, "AgentEats Agent");
    // agent-name.ts legitimately defines AGENT_NAME and AGENT_ROLE; every other
    // occurrence, anywhere else under these two trees, must reach the role through
    // the shared constant. Only the definition lines are stripped from that file
    // before matching. Test files are excluded because their own assertions and
    // regex literals would otherwise match themselves.
    const namePath = join(SRC, "lib", "workshop", "agent-name.ts");
    const scanned = [
      ...sources(join(SRC, "components")),
      ...sources(join(SRC, "lib", "workshop")),
    ].filter((file) => !file.endsWith(".test.ts"));
    for (const file of scanned) {
      const body =
        file === namePath
          ? code(file).replace(/^export const AGENT_(?:ROLE|NAME) = "[^"]+";$/gm, "")
          : code(file);
      assert.doesNotMatch(
        body,
        /\b(?:DBA agent|AgentEats Agent)\b/i,
        `${file.slice(SRC.length + 1)} hardcodes the role instead of using AGENT_LABEL`,
      );
    }
  });
});
