import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readFileSync } from "node:fs";
import {
  CONSOLE_ACCOUNT_NOTE,
  CONSOLE_NOTE,
  CONSOLE_NOTE_TITLE,
  CONSOLE_ROLE,
  CONSOLE_SIGNED_IN_KEY,
  EVENT_DASHBOARD_URL,
  WHAT_MAX_CHARS,
  consoleLinks,
  consoleSignedIn,
  keepConsoleSignIn,
  loadConsoleTarget,
  metricsUrl,
  parseConsoleTarget,
  popoverPlacement,
  readConsoleSignIn,
  resetConsoleSignIn,
  setConsoleSignIn,
  subscribeConsoleSignIn,
  type ConsoleTarget,
} from "./console-links";
import { WEEK_IDS } from "./week";

const TARGET: ConsoleTarget = {
  schema_version: "console-v1",
  region: "eu-west-1",
  cluster: "eval-skills-e1-cluster",
  writer: "eval-skills-e1-writer",
  proxy: "eval-skills-e1-midweek",
};

/** The graph fragment with the console's `*xx` escapes undone, as a reader would see it. */
function readable(href: string): string {
  return decodeURIComponent(new URL(href).hash).replace(/\*([0-9a-f]{2})/g, (_m, hex: string) =>
    String.fromCharCode(Number.parseInt(hex, 16)),
  );
}

describe("the host's console names", () => {
  it("accept the backend's shape and nothing outside it", () => {
    assert.deepEqual(parseConsoleTarget(TARGET), TARGET);
    assert.equal(parseConsoleTarget({ ...TARGET, account: "123456789012" }), null);
    assert.equal(parseConsoleTarget({ ...TARGET, region: "eu-west-1/../x" }), null);
    assert.equal(parseConsoleTarget({ ...TARGET, writer: "a b" }), null);
    assert.equal(parseConsoleTarget({ ...TARGET, schema_version: "other" }), null);
    assert.equal(parseConsoleTarget(null), null);
  });

  it("are read through the relay, and null when the host does not answer", async () => {
    const paths: string[] = [];
    const answer = (status: number, body: unknown) =>
      (async (input: RequestInfo | URL) => {
        paths.push(String(input));
        return Response.json(body, { status });
      }) as typeof fetch;
    assert.deepEqual(
      await loadConsoleTarget("friday", { fetchImpl: answer(200, TARGET), baseUrl: "/relay" }),
      TARGET,
    );
    assert.deepEqual(paths, ["/relay/agenteats/workspace/friday/console"]);
    assert.equal(await loadConsoleTarget("friday", { fetchImpl: answer(503, {}) }), null);
    assert.equal(await loadConsoleTarget("friday", { fetchImpl: answer(200, { x: 1 }) }), null);
  });
});

describe("the three console links", () => {
  it("are CloudWatch metrics, Database Insights and GenAI Observability, in the lab's region", () => {
    for (const lab of WEEK_IDS) {
      const links = consoleLinks(lab, TARGET);
      assert.deepEqual(
        links.map((link) => link.name),
        ["CloudWatch metrics", "Database Insights (Advanced)", "GenAI Observability"],
      );
      for (const link of links) {
        const url = new URL(link.href);
        assert.equal(url.protocol, "https:");
        assert.equal(url.hostname, "eu-west-1.console.aws.amazon.com");
        assert.equal(url.pathname, "/cloudwatch/home");
        assert.equal(url.searchParams.get("region"), "eu-west-1");
        assert.ok(link.what.length >= 15, link.id);
      }
    }
    const [, insights, genai] = consoleLinks("friday", TARGET);
    assert.equal(new URL(insights.href).hash, "#database-insights:");
    assert.equal(new URL(genai.href).hash, "#gen-ai-observability/agent-core");
    assert.equal(insights.pick, "Choose your writer, eval-skills-e1-writer.");
  });

  it("name what to look for under each link, and graph every CloudWatch metric they name", () => {
    for (const lab of WEEK_IDS) {
      const links = consoleLinks(lab, TARGET);
      for (const link of links) assert.ok(link.signals.length > 0, `${lab} ${link.id}`);
      const graph = readable(links[0].href);
      for (const signal of links[0].signals)
        assert.ok(graph.includes(`~'${signal}`), `${lab}: ${signal} is in the graph`);
    }
    assert.ok(
      consoleLinks("midweek", TARGET)[0].signals.includes(
        "DatabaseConnectionsCurrentlySessionPinned",
      ),
    );
  });

  it("graph the Proxy's pinned connections for Midweek, and the slot's lag for Sunday", () => {
    const midweek = decodeURIComponent(new URL(metricsUrl("midweek", TARGET)).hash);
    assert.match(midweek, /^#metricsV2\?graph=~\(metrics~\(/);
    assert.ok(
      midweek.includes(
        "~(~'AWS*2fRDS~'DatabaseConnectionsCurrentlySessionPinned~'ProxyName~'eval-skills-e1-midweek~'TargetGroup~'default~'TargetRole~'READWRITE~(stat~'Sum~id~'m1))",
      ),
      "the Proxy's pins for its writer target add up across its nodes",
    );
    assert.equal(midweek.split("stat~'Sum").length - 1, 2, "only the Proxy's metrics are summed");
    assert.ok(midweek.includes("~'CPUUtilization~'DBInstanceIdentifier~'eval-skills-e1-writer)"));
    assert.ok(midweek.includes("~region~'eu-west-1~start~'-PT3H~end~'P0D~period~60)"));
    const superbowl = decodeURIComponent(new URL(metricsUrl("superbowl", TARGET)).hash);
    assert.ok(superbowl.includes("OldestReplicationSlotLag"));
    assert.ok(superbowl.includes("TransactionLogsDiskUsage"));
    assert.ok(!superbowl.includes("SessionPinned"));
    const friday = decodeURIComponent(
      new URL(metricsUrl("friday", { ...TARGET, proxy: null })).hash,
    );
    assert.ok(!friday.includes("ProxyName") && friday.includes("DatabaseConnections"));
  });

  it("graph Midweek’s pin ratio only for a published pinned count and a positive pool", () => {
    const midweek = readable(metricsUrl("midweek", TARGET));
    assert.ok(
      midweek.includes(
        "~(~'AWS/RDS~'DatabaseConnectionsCurrentlySessionPinned~'ProxyName~'eval-skills-e1-midweek~'TargetGroup~'default~'TargetRole~'READWRITE~(stat~'Sum~id~'m1))",
      ),
    );
    assert.ok(
      midweek.includes(
        "~(~'AWS/RDS~'DatabaseConnections~'ProxyName~'eval-skills-e1-midweek~'TargetGroup~'default~'TargetRole~'READWRITE~(stat~'Sum~id~'m2~visible~false))",
      ),
      "the denominator is the Proxy's own connections to the same target, summed and hidden",
    );
    assert.ok(
      midweek.includes(
        "~(~(expression~'IF(FILL(m1,-1)>=0 AND m2>0,100*m1/m2)~label~'Proxy pin ratio (%)~id~'e1~yAxis~'right))",
      ),
    );
    assert.ok(consoleLinks("midweek", TARGET)[0].signals.includes("Proxy pin ratio (%)"));
    assert.ok(!readable(metricsUrl("friday", TARGET)).includes("pin ratio"));
  });

  /* The share-graph fragment is not a documented URL form. These strings pin it byte for byte,
   * so a change to its structure fails here and is made on purpose, after a test event has
   * opened the new link in the participant role. */
  it("pin the CloudWatch graph link's exact shape for each lab", () => {
    const host = "https://eu-west-1.console.aws.amazon.com/cloudwatch/home?region=eu-west-1";
    const tail =
      "~view~'timeSeries~stacked~false~region~'eu-west-1~start~'-PT3H~end~'P0D~period~60)";
    const writer = "~'AWS*2fRDS~'CPUUtilization~'DBInstanceIdentifier~'eval-skills-e1-writer)";
    const connections =
      "~(~'AWS*2fRDS~'DatabaseConnections~'DBInstanceIdentifier~'eval-skills-e1-writer)";
    const friday = `${host}#metricsV2?graph=~(metrics~(~(${writer}${connections})${tail}`;
    const superbowl =
      `${host}#metricsV2?graph=~(metrics~(~(${writer}${connections}` +
      "~(~'AWS*2fRDS~'OldestReplicationSlotLag~'DBInstanceIdentifier~'eval-skills-e1-writer)" +
      "~(~'AWS*2fRDS~'TransactionLogsDiskUsage~'DBInstanceIdentifier~'eval-skills-e1-writer))" +
      tail;
    const proxy =
      "~'ProxyName~'eval-skills-e1-midweek~'TargetGroup~'default~'TargetRole~'READWRITE";
    const midweek =
      `${host}#metricsV2?graph=~(metrics~(` +
      `~(~'AWS*2fRDS~'DatabaseConnectionsCurrentlySessionPinned${proxy}~(stat~'Sum~id~'m1))` +
      `~(~'AWS*2fRDS~'DatabaseConnections${proxy}~(stat~'Sum~id~'m2~visible~false))` +
      `~(${writer}${connections}` +
      "~(~(expression~'IF*28FILL*28m1*2c-1*29*3e*3d0*20AND*20m2*3e0*2c100*2am1*2fm2*29~label~'Proxy*20pin*20ratio*20*28*25*29" +
      "~id~'e1~yAxis~'right)))" +
      tail;
    assert.equal(metricsUrl("friday", TARGET), friday);
    assert.equal(metricsUrl("superbowl", TARGET), superbowl);
    assert.equal(metricsUrl("midweek", TARGET), midweek);
  });

  it("keep each graph fragment's parentheses balanced and its escapes valid", () => {
    for (const lab of WEEK_IDS) {
      const fragment = new URL(metricsUrl(lab, TARGET)).hash;
      assert.match(fragment, /^#metricsV2\?graph=~\(metrics~\(/);
      let depth = 0;
      for (const char of fragment) {
        depth += char === "(" ? 1 : char === ")" ? -1 : 0;
        assert.ok(depth >= 0, `${lab}: a closing parenthesis comes first`);
      }
      assert.equal(depth, 0, `${lab}: parentheses balance`);
      assert.ok(!/[^A-Za-z0-9_\-~'()*#?=.]/.test(fragment), `${lab}: only the grammar's bytes`);
      assert.ok(!/\*(?![0-9a-f]{2})/.test(fragment), `${lab}: every * escapes two hex digits`);
    }
  });

  it("fall back to the service's page when the host names nothing to graph", () => {
    const bare = { ...TARGET, writer: null, proxy: null };
    assert.equal(
      metricsUrl("midweek", bare),
      "https://eu-west-1.console.aws.amazon.com/cloudwatch/home?region=eu-west-1#metricsV2:",
    );
    assert.equal(consoleLinks("midweek", bare)[1].pick, null);
  });

  it("use the console's own region redirect when the host does not answer at all", () => {
    for (const link of consoleLinks("midweek", null)) {
      assert.ok(link.href.startsWith("https://console.aws.amazon.com/cloudwatch/home#"), link.href);
    }
  });

  it("say what each view shows in one short line, with no dash or middle dot", () => {
    for (const lab of WEEK_IDS)
      for (const link of consoleLinks(lab, TARGET)) {
        assert.ok(link.what.length <= WHAT_MAX_CHARS, `${lab} ${link.id}: ${link.what.length}`);
        assert.ok(link.what.trim().split(/\s+/).length <= 8, `${lab} ${link.id}: at most 8 words`);
        assert.doesNotMatch(link.what, /[\u2014\u00b7]/);
      }
  });

  it("never carry an account ID or a secret, and the notice names the sign-in", () => {
    for (const link of consoleLinks("midweek", TARGET)) assert.doesNotMatch(link.href, /\d{12}/);
    assert.equal(CONSOLE_NOTE_TITLE, "Sign in to the AWS console first.");
    assert.match(CONSOLE_NOTE, /^On your Workshop Studio Event Dashboard, select Open AWS console/);
    assert.match(CONSOLE_NOTE, /sign-in page/, "says what happens to a link opened before it");
    assert.equal(
      EVENT_DASHBOARD_URL,
      "https://catalog.us-east-1.prod.workshops.aws/event/dashboard/en-US",
    );
  });

  it("remember the participant's sign-in in this browser, and treat a refusing browser as not signed in", () => {
    // A tester opened a console link before signing in and met the console's sign-in page
    // (30 October 2026): the links now wait for the participant to say they have signed in,
    // once per browser.
    const values = new Map<string, string>();
    const store = {
      getItem: (key: string) => values.get(key) ?? null,
      setItem: (key: string, value: string) => void values.set(key, value),
      removeItem: (key: string) => void values.delete(key),
    };
    assert.equal(readConsoleSignIn(store), false);
    keepConsoleSignIn(store, true);
    assert.equal(readConsoleSignIn(store), true);
    assert.equal(values.get(CONSOLE_SIGNED_IN_KEY), "1");
    keepConsoleSignIn(store, false);
    assert.equal(readConsoleSignIn(store), false);
    assert.equal(values.has(CONSOLE_SIGNED_IN_KEY), false, "unticking forgets, never stores a no");
    const refusing = {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
      removeItem: () => {
        throw new Error("SecurityError");
      },
    };
    assert.equal(readConsoleSignIn(refusing), false);
    assert.doesNotThrow(() => keepConsoleSignIn(refusing, true));
    assert.equal(readConsoleSignIn(undefined), false);
  });

  it("open the popover where it fits, capped at that room", () => {
    // A button at 280 to 324 px in a 900 px window clipped by a column ending at 760 px: 416 px
    // below (760 - 324 - 8 - 12), so it opens below. Low in a short column (button at 540 to 584
    // px, clip 0 to 600): 0 below and 520 above, so it opens above. A cramped spot with less
    // than the floor on both sides takes the larger.
    assert.deepEqual(popoverPlacement({ top: 280, bottom: 324 }, { top: 0, bottom: 760 }), {
      side: "below",
      room: 416,
    });
    assert.deepEqual(popoverPlacement({ top: 540, bottom: 584 }, { top: 0, bottom: 600 }), {
      side: "above",
      room: 520,
    });
    assert.deepEqual(popoverPlacement({ top: 100, bottom: 144 }, { top: 0, bottom: 300 }), {
      side: "below",
      room: 136,
    });
    assert.deepEqual(popoverPlacement({ top: 200, bottom: 244 }, { top: 100, bottom: 300 }), {
      side: "above",
      room: 80,
    });
  });

  it("share one tick across every console link on the page", () => {
    // Outside a browser the store reads nothing, so it starts not signed in; a tick anywhere
    // tells every subscriber, and unticking does too.
    resetConsoleSignIn();
    assert.equal(consoleSignedIn(), false);
    const seen: boolean[] = [];
    const stop = subscribeConsoleSignIn(() => seen.push(consoleSignedIn()));
    setConsoleSignIn(true);
    assert.equal(consoleSignedIn(), true);
    setConsoleSignIn(false);
    assert.deepEqual(seen, [true, false]);
    stop();
    setConsoleSignIn(true);
    assert.deepEqual(seen, [true, false], "a stopped subscriber hears nothing more");
    resetConsoleSignIn();
    assert.equal(consoleSignedIn(), false, "the next read asks the browser again");
  });

  it("are drawn as the orange pill wherever the app opens the AWS console, behind one sign-in tick", () => {
    // The maintainer's request of 28 October 2026: every console redirect is the familiar filled
    // pill, marked data-console-link so the browser suites leave it out of a view's one filled
    // action. Since 30 October every one of them is the shared ConsoleLink, which waits for the
    // sign-in tick: the Observability popover's views, each run's trace and Friday's log group.
    const shared = readFileSync(
      new URL("../../components/ops/console-link.tsx", import.meta.url),
      "utf8",
    );
    const anchors = [...shared.matchAll(/<a\b[^>]*?>/gs)].map((match) => match[0]);
    assert.equal(anchors.length, 1, "one anchor, the signed-in form");
    assert.match(anchors[0], /href=\{href\}/);
    assert.match(anchors[0], /data-console-link=\{id\}/);
    assert.match(anchors[0], /\bPRIMARY\b/);
    assert.match(anchors[0], /target="_blank"/);
    assert.match(anchors[0], /rel="noopener noreferrer"/);
    assert.match(shared, /data-console-link-waiting/, "the inert form before the tick");
    assert.match(shared, /<ConsoleGate compact \/>/, "the compact step under a pressed inert link");
    const sites: [string, string][] = [
      ["../../components/ops/console-links.tsx", "link.href"],
      ["../../components/ops/comparison-wait-aids.tsx", "cloudwatch.link.url"],
      ["../../components/ops/skill-comparison.tsx", "trace.url"],
      ["../../components/ops/answers-side-by-side.tsx", "trace.url"],
    ];
    for (const [path, href] of sites) {
      const source = readFileSync(new URL(path, import.meta.url), "utf8");
      assert.match(
        source,
        new RegExp(
          `<ConsoleLink[^>]*href=\\{${href.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\}`,
          "s",
        ),
        `${path}: a ConsoleLink`,
      );
      assert.doesNotMatch(
        source,
        /<a\b[^>]*href=\{(?:link\.href|cloudwatch\.link\.url|trace\.url)\}/s,
        `${path}: no raw console anchor`,
      );
    }
  });

  it("say to sign in before the links, where a participant who skips the guide reads it", () => {
    // A tester who never opened the guide met the console's sign-in page: the note sat in small
    // grey text under the three links. It now leads the popover.
    const source = readFileSync(
      new URL("../../components/ops/console-links.tsx", import.meta.url),
      "utf8",
    );
    const gate = readFileSync(
      new URL("../../components/ops/console-gate.tsx", import.meta.url),
      "utf8",
    );
    const step = source.indexOf("<ConsoleGate />");
    assert.ok(step > 0 && step < source.indexOf("links.map("), "the step comes before the links");
    assert.ok(gate.indexOf("{CONSOLE_NOTE_TITLE}") < gate.indexOf("{CONSOLE_NOTE}"), "title first");
    assert.doesNotMatch(CONSOLE_NOTE, /[\u2014\u2013\u00b7]/);
    assert.doesNotMatch(CONSOLE_NOTE_TITLE, /[\u2014\u2013\u00b7]/);
  });

  it("end on how to tell the right console session from another account's", () => {
    // A tester's chart was blank and GenAI Observability offered Enable Transaction Search
    // (9 November 2026). The same links showed every view as the participant role on both test
    // events of 10 November. The app cannot tell an event from an own-account run, so the line
    // says what the console shows in each and never sends an own-account reader to an Event
    // Dashboard they do not have.
    assert.equal(CONSOLE_ROLE, "WSParticipantRole/Participant");
    assert.match(CONSOLE_ACCOUNT_NOTE, /^No data, or asked to enable Transaction Search\?/);
    assert.ok(CONSOLE_ACCOUNT_NOTE.includes(`in a Workshop Studio event it reads ${CONSOLE_ROLE}`));
    assert.match(CONSOLE_ACCOUNT_NOTE, /in your own account it names the account you deployed to/);
    assert.doesNotMatch(CONSOLE_ACCOUNT_NOTE, /Event Dashboard/);
    assert.doesNotMatch(CONSOLE_ACCOUNT_NOTE, /[\u2014\u2013\u00b7]/);
    const source = readFileSync(
      new URL("../../components/ops/console-links.tsx", import.meta.url),
      "utf8",
    );
    const drawn = source.indexOf("{CONSOLE_ACCOUNT_NOTE}");
    assert.ok(drawn > source.indexOf("links.map("), "the line comes after the links");
  });

  it("are drawn in new tabs that cannot reach the opener", () => {
    const source = readFileSync(
      new URL("../../components/ops/console-links.tsx", import.meta.url),
      "utf8",
    );
    const shared = readFileSync(
      new URL("../../components/ops/console-link.tsx", import.meta.url),
      "utf8",
    );
    assert.match(shared, /target="_blank"/);
    assert.match(shared, /rel="noopener noreferrer"/);
    // The browser suites skip this wrapper when they count a view's filled actions.
    assert.match(source, /data-console-links/);
    // The trigger is the outlined ACTION, so the task's next action is the only fill in the title
    // row (the maintainer's decision, 8 November 2026); the links are the shared ConsoleLink pill.
    assert.doesNotMatch(source, /\bPRIMARY\b/, "the trigger is not a second fill");
    assert.match(source, /className=\{ACTION\}[\s\S]{0,80}title="Observability"/);
    // The gate leads the popover, whole, before the links, which then carry no step of their own.
    assert.ok(source.indexOf("<ConsoleGate />") < source.indexOf("links.map("));
    assert.match(source, /<ConsoleLink[^>]*inlineGate=\{false\}/s);
    const gate = readFileSync(
      new URL("../../components/ops/console-gate.tsx", import.meta.url),
      "utf8",
    );
    assert.match(gate, /data-console-notice/);
    assert.match(gate, /data-console-dashboard/);
    assert.match(gate, /data-console-signed-in/);
    assert.match(gate, /setConsoleSignIn\(event\.target\.checked\)/, "one tick for the page");
    // The popover sits above the map's portraits (z-index 20 to 23 in styles.css).
    assert.match(source, /z-50/);
  });
});
