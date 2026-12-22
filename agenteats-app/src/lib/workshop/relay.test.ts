import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import {
  PARTICIPANT_COOKIE,
  allowAnonymousWorkshopParticipant,
  readPublicOrigin,
  readWorkshopBackendConfig,
  relayWorkshopRequest,
  type RelayCookieOptions,
  type WorkshopRelayDependencies,
} from "./relay.server.ts";
import {
  ACTION_REFUSALS,
  NOT_YET_STATUS,
  SIGN_IN_ENDED,
  SIGN_IN_ENDED_EVENT,
  actionRefusal,
  resolveRelayTarget,
  signInAgainHref,
} from "./relay-contract.ts";
import { requestWorkshopRelay } from "./relay-client.ts";
import { resolveGrading } from "./grading-resolution.ts";

const REPLAY_ID = "00000000-0000-4000-8000-000000000001";
const OPAQUE_ID = "a".repeat(43);

type CookieWrite = {
  name: string;
  value: string;
  options: RelayCookieOptions;
};

function dependencies(
  overrides: Partial<WorkshopRelayDependencies> = {},
): WorkshopRelayDependencies & {
  cookies: Map<string, string>;
  writes: CookieWrite[];
} {
  const cookies = new Map<string, string>();
  const writes: CookieWrite[] = [];
  return {
    backend: { baseUrl: "http://127.0.0.1:8000", apiKey: "server-secret" },
    fetchImpl: async () => Response.json({ ok: true }),
    allowAnonymousParticipant: true,
    publicOrigin: null,
    authenticatedSubject: async () => null,
    getCookie: (name) => cookies.get(name),
    setCookie: (name, value, options) => {
      cookies.set(name, value);
      writes.push({ name, value, options });
    },
    createOpaqueId: () => OPAQUE_ID,
    cookies,
    writes,
    ...overrides,
  };
}

describe("workshop relay route contract", () => {
  it(
    "times out an upstream body that stalls after successful headers",
    { timeout: 3000 },
    async () => {
      let headersSent = false;
      const server = createServer((_request, response) => {
        response.writeHead(200, { "content-type": "application/json" });
        response.write('{"unfinished":');
        headersSent = true;
      });
      server.listen(0, "127.0.0.1");
      await once(server, "listening");
      const address = server.address();
      assert.ok(address && typeof address !== "string");
      try {
        const response = await relayWorkshopRequest(
          new Request("http://localhost/api/workshop/ping"),
          "ping",
          dependencies({
            backend: { baseUrl: `http://127.0.0.1:${address.port}`, apiKey: null },
            fetchImpl: fetch,
            upstreamTimeoutMs: 150,
          }),
        );
        assert.equal(headersSent, true, "The deadline covers the body after headers arrive");
        assert.equal(response.status, 503);
        assert.deepEqual(await response.json(), { error: "The workshop service is unavailable." });
      } finally {
        server.closeAllConnections();
        await new Promise<void>((resolve) => server.close(() => resolve()));
      }
    },
  );

  it("uses server-held Cognito credentials only on the agent start route", async () => {
    let sent = new Headers();
    const deps = dependencies({
      authenticatedSubject: async () => "cognito:participant",
      agentAccessToken: async () => "verified-access",
      agentRefreshToken: async () => "retained-refresh",
      fetchImpl: async (_url, init) => {
        sent = new Headers(init?.headers);
        return Response.json({ ok: true });
      },
    });
    const request = () =>
      new Request("http://localhost/api/workshop/agenteats/agent/comparisons", {
        method: "POST",
        headers: {
          "content-type": "application/json",
          "x-workshop-agent-token": "spoofed-access",
          "x-workshop-agent-refresh-token": "spoofed-refresh",
        },
        body: "{}",
      });
    assert.equal(
      (await relayWorkshopRequest(request(), "agenteats/agent/comparisons", deps)).status,
      200,
    );
    assert.equal(sent.get("x-workshop-agent-token"), "verified-access");
    assert.equal(sent.get("x-workshop-agent-refresh-token"), "retained-refresh");
    assert.equal(sent.get("x-workshop-client-id"), "auth:cognito:participant");
    for (const missing of [
      { agentAccessToken: async () => null },
      { agentRefreshToken: async () => null },
    ]) {
      assert.equal(
        (
          await relayWorkshopRequest(request(), "agenteats/agent/comparisons", {
            ...deps,
            ...missing,
          })
        ).status,
        401,
      );
    }
    await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping", { headers: request().headers }),
      "ping",
      deps,
    );
    assert.equal(sent.has("x-workshop-agent-token"), false);
    assert.equal(sent.has("x-workshop-agent-refresh-token"), false);
  });

  it("relays fast track's job: the credentials ride only on the press", () => {
    const base = "/agenteats/workspace/friday/fast-track";
    assert.deepEqual(resolveRelayTarget("GET", "agenteats/workspace/friday/fast-track"), {
      upstreamPath: base,
      acceptsBody: false,
      workspace: { lab: "friday", file: "fast-track" },
    });
    assert.deepEqual(resolveRelayTarget("POST", "agenteats/workspace/superbowl/fast-track"), {
      upstreamPath: "/agenteats/workspace/superbowl/fast-track",
      acceptsBody: true,
      agentToken: true,
      workspace: { lab: "superbowl", file: "fast-track" },
    });
    for (const verb of ["stop", "retry"])
      assert.deepEqual(
        resolveRelayTarget("POST", `agenteats/workspace/friday/fast-track/${verb}`),
        {
          upstreamPath: `${base}/${verb}`,
          acceptsBody: true,
          agentToken: false,
          workspace: { lab: "friday", file: "fast-track" },
        },
      );
    for (const refused of [
      ["POST", "agenteats/workspace/midweek/fast-track/other"],
      ["POST", "agenteats/workspace/friday/fast-track/stop/now"],
      ["DELETE", "agenteats/workspace/friday/fast-track"],
    ])
      assert.equal(resolveRelayTarget(refused[0], refused[1]), null, refused.join(" "));
  });

  it("allows only the exact route and method pairs", () => {
    assert.deepEqual(resolveRelayTarget("GET", "ping"), {
      upstreamPath: "/ping",
      acceptsBody: false,
    });
    assert.deepEqual(resolveRelayTarget("POST", "storefront/checkout"), {
      upstreamPath: "/storefront/checkout",
      acceptsBody: true,
    });
    for (const retired of [
      ["GET", "agenteats/workshop/scenarios"],
      ["GET", "agenteats/workshop/replays/current"],
      ["GET", "agenteats/workshop/release-record"],
      ["GET", `agenteats/workshop/replays/${REPLAY_ID}`],
      ["POST", "agenteats/workshop/replays"],
    ])
      assert.equal(resolveRelayTarget(retired[0], retired[1]), null, retired.join(" "));
    assert.deepEqual(resolveRelayTarget("GET", "skills"), {
      upstreamPath: "/skills",
      acceptsBody: false,
    });
    assert.deepEqual(resolveRelayTarget("GET", "agenteats/evidence/telemetry"), {
      upstreamPath: "/agenteats/evidence/telemetry",
      acceptsBody: false,
    });
    assert.equal(resolveRelayTarget("POST", "agenteats/evidence/telemetry"), null);
    assert.equal(resolveRelayTarget("POST", "skills"), null);
    assert.equal(resolveRelayTarget("POST", "ping"), null);
    assert.equal(resolveRelayTarget("GET", "storefront/checkout"), null);
    assert.equal(resolveRelayTarget("GET", "storefront/orders/../tracker"), null);
    assert.equal(resolveRelayTarget("GET", "storefront/orders/AE-1/tracker/extra"), null);
    assert.equal(resolveRelayTarget("GET", "storefront/orders/AE%2F1/tracker"), null);
    assert.equal(resolveRelayTarget("DELETE", "agenteats/workshop/release-record"), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/workshop/replays/not-a-uuid"), null);
  });

  it("relays a participant's comparison list and file verification, and nothing wider", () => {
    assert.deepEqual(resolveRelayTarget("GET", "agenteats/agent/comparisons/lab/friday"), {
      upstreamPath: "/agenteats/agent/comparisons/lab/friday",
      acceptsBody: false,
      takesInclude: true,
    });
    assert.deepEqual(resolveRelayTarget("POST", "agenteats/agent/comparisons/verify"), {
      upstreamPath: "/agenteats/agent/comparisons/verify",
      acceptsBody: true,
    });
    assert.equal(resolveRelayTarget("GET", "agenteats/agent/comparisons/lab/monday"), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/agent/comparisons/lab/friday/x"), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/agent/comparisons/verify"), null);
    assert.equal(resolveRelayTarget("POST", "agenteats/agent/comparisons/lab/friday"), null);
    assert.equal(resolveRelayTarget("PUT", "agenteats/agent/comparisons/verify"), null);
  });

  it("relays a participant's fast-track runs of one week lab, and nothing wider", () => {
    assert.deepEqual(resolveRelayTarget("GET", "agenteats/agent/fast-track/lab/superbowl"), {
      upstreamPath: "/agenteats/agent/fast-track/lab/superbowl",
      acceptsBody: false,
    });
    assert.equal(resolveRelayTarget("GET", "agenteats/agent/fast-track/lab/monday"), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/agent/fast-track/lab/friday/x"), null);
    assert.equal(resolveRelayTarget("POST", "agenteats/agent/fast-track/lab/friday"), null);
  });

  it("keeps remote backends closed without the server-only API key", () => {
    assert.equal(
      readWorkshopBackendConfig({ WORKSHOP_BACKEND_URL: "https://api.example.test" }),
      null,
    );
    assert.deepEqual(
      readWorkshopBackendConfig({
        WORKSHOP_BACKEND_URL: "https://api.example.test/",
        WORKSHOP_API_KEY: "secret",
      }),
      { baseUrl: "https://api.example.test", apiKey: "secret" },
    );
    assert.deepEqual(readWorkshopBackendConfig({ WORKSHOP_BACKEND_URL: "http://127.0.0.1:8000" }), {
      baseUrl: "http://127.0.0.1:8000",
      apiKey: null,
    });
    assert.equal(
      readWorkshopBackendConfig({
        WORKSHOP_BACKEND_URL: "http://api.example.test",
        WORKSHOP_API_KEY: "secret",
      }),
      null,
      "remote API keys must never be sent over plaintext HTTP",
    );
    assert.equal(
      readWorkshopBackendConfig({
        WORKSHOP_BACKEND_URL: "https://api.example.test/prefix",
        WORKSHOP_API_KEY: "secret",
      }),
      null,
      "the relay backend must be an origin, not a path-prefixed URL",
    );
    assert.equal(
      readWorkshopBackendConfig({ VITE_WORKSHOP_BACKEND: "http://127.0.0.1:8000" }),
      null,
      "browser-prefixed configuration must never select a server-side backend",
    );
    assert.equal(
      allowAnonymousWorkshopParticipant({
        WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT: "true",
      }),
      true,
    );
    assert.equal(allowAnonymousWorkshopParticipant({}), false);
  });

  it("forwards only trusted relay headers and sets a secure opaque local session", async () => {
    let upstreamHeaders = new Headers();
    const deps = dependencies({
      fetchImpl: async (_input, init) => {
        upstreamHeaders = new Headers(init?.headers);
        return Response.json({ database_ready: true });
      },
    });
    const request = new Request("http://localhost/api/workshop/ping", {
      headers: {
        authorization: "Bearer browser-token",
        cookie: "browser-cookie=secret",
        "x-api-key": "browser-key",
        "x-workshop-client-id": "spoofed-participant",
      },
    });

    const response = await relayWorkshopRequest(request, "ping", deps);

    assert.equal(response.status, 200);
    assert.equal(upstreamHeaders.get("x-api-key"), "server-secret");
    assert.equal(upstreamHeaders.get("x-workshop-client-id"), `local:${OPAQUE_ID}`);
    assert.equal(upstreamHeaders.has("authorization"), false);
    assert.equal(upstreamHeaders.has("cookie"), false);
    assert.deepEqual(
      deps.writes.map(({ name }) => name),
      [PARTICIPANT_COOKIE],
    );
    assert.deepEqual(deps.writes[0].options, {
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      path: "/",
      maxAge: 2_592_000,
    });
  });

  it("prefers the verified authenticated subject and keeps an existing local session stable", async () => {
    let authenticatedClient = "";
    const authenticated = dependencies({
      authenticatedSubject: async () => "verified-user-42",
      fetchImpl: async (_input, init) => {
        authenticatedClient = new Headers(init?.headers).get("x-workshop-client-id") ?? "";
        return Response.json({ ok: true });
      },
    });
    await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping"),
      "ping",
      authenticated,
    );
    assert.equal(authenticatedClient, "auth:verified-user-42");
    assert.equal(authenticated.writes.length, 0);

    const local = dependencies();
    local.cookies.set(PARTICIPANT_COOKIE, OPAQUE_ID);
    await relayWorkshopRequest(new Request("http://localhost/api/workshop/ping"), "ping", local);
    assert.equal(local.writes.length, 0);
  });

  it("fails closed for an unauthenticated hosted request unless isolation is explicit", async () => {
    const closed = dependencies({ allowAnonymousParticipant: false });
    const denied = await relayWorkshopRequest(
      new Request("https://workshop.example/api/workshop/ping"),
      "ping",
      closed,
    );
    assert.equal(denied.status, 401);
    assert.equal(closed.writes.length, 0);

    const loopbackDenied = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping"),
      "ping",
      dependencies({ allowAnonymousParticipant: false }),
    );
    assert.equal(
      loopbackDenied.status,
      401,
      "a spoofable request hostname must not enable anonymous participant access",
    );

    const isolated = dependencies({ allowAnonymousParticipant: true });
    const accepted = await relayWorkshopRequest(
      new Request("https://workshop.example/api/workshop/ping"),
      "ping",
      isolated,
    );
    assert.equal(accepted.status, 200);
    assert.deepEqual(
      isolated.writes.map(({ name }) => name),
      [PARTICIPANT_COOKIE],
    );
  });

  it("sanitizes upstream errors and rejects query tricks, cross-origin posts, and invalid bodies", async () => {
    const deps = dependencies({
      fetchImpl: async () =>
        Response.json(
          {
            detail: "password authentication failed for user workshop at db.internal.example:5432",
          },
          { status: 503 },
        ),
    });
    const upstreamError = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping"),
      "ping",
      deps,
    );
    assert.equal(upstreamError.status, 503);
    assert.deepEqual(await upstreamError.json(), {
      error: "The workshop service is unavailable.",
    });

    const query = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping?target=release-record"),
      "ping",
      dependencies(),
    );
    assert.equal(query.status, 404);

    const crossOrigin = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/storefront/checkout", {
        method: "POST",
        headers: { origin: "https://attacker.example", "content-type": "application/json" },
        body: "{}",
      }),
      "storefront/checkout",
      dependencies(),
    );
    assert.equal(crossOrigin.status, 403);

    const sameSiteSubresource = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping", {
        headers: { "sec-fetch-site": "same-site", "sec-fetch-mode": "no-cors" },
      }),
      "ping",
      deps,
    );
    assert.equal(sameSiteSubresource.status, 403);
    const sameOriginWithoutOriginHeader = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping", {
        headers: { "sec-fetch-site": "same-origin" },
      }),
      "ping",
      deps,
    );
    assert.equal(sameOriginWithoutOriginHeader.status, 503);

    const wrongType = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/storefront/checkout", {
        method: "POST",
        headers: { "content-type": "text/plain" },
        body: "{}",
      }),
      "storefront/checkout",
      dependencies(),
    );
    assert.equal(wrongType.status, 415);

    const tooLarge = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/storefront/checkout", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ address: "x".repeat(70_000) }),
      }),
      "storefront/checkout",
      dependencies(),
    );
    assert.equal(tooLarge.status, 413);
  });

  it("relays a write and a later read to the backend without a session cookie", async () => {
    const paths: string[] = [];
    const deps = dependencies({
      fetchImpl: async (input) => {
        const path = new URL(String(input)).pathname;
        paths.push(path);
        if (path === "/storefront/checkout")
          return Response.json({ order_reference: "AE-1", status: "confirmed" }, { status: 201 });
        assert.equal(path, "/storefront/orders/latest");
        return Response.json({ order_reference: "AE-1", status: "confirmed" });
      },
    });

    const placed = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/storefront/checkout", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ lines: [] }),
      }),
      "storefront/checkout",
      deps,
    );
    assert.equal(placed.status, 201);

    const latest = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/storefront/orders/latest"),
      "storefront/orders/latest",
      deps,
    );
    assert.equal(latest.status, 200);
    assert.deepEqual(paths, ["/storefront/checkout", "/storefront/orders/latest"]);
  });
});

const SUB = "11111111-2222-4333-8444-555555555555";
const LABS = ["midweek", "friday", "superbowl"] as const;
/** The workspace routes: the three file loaders and the live run's status. */
const FILES = ["skill", "report", "receipt", "live", "customer"] as const;

function workspaceRequest(lab: string, file: string, headers: HeadersInit = {}) {
  return new Request(`http://localhost/api/workshop/agenteats/workspace/${lab}/${file}`, {
    headers,
  });
}

function signedIn(overrides: Partial<WorkshopRelayDependencies> = {}) {
  const calls: { url: string; headers: Headers }[] = [];
  const deps = dependencies({
    allowAnonymousParticipant: false,
    authenticatedSubject: async () => `cognito:${SUB}`,
    agentAccessToken: async () => "verified-access",
    agentRefreshToken: async () => "retained-refresh",
    fetchImpl: async (input, init) => {
      calls.push({ url: String(input), headers: new Headers(init?.headers) });
      return Response.json({ lab: "friday" });
    },
    ...overrides,
  });
  return { deps, calls };
}

describe("the mechanism route", () => {
  const route = "agenteats/workspace/midweek/mechanism";

  it("routes GET for the three labs and nothing beside it", () => {
    for (const lab of LABS)
      assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/${lab}/mechanism`), {
        upstreamPath: `/agenteats/workspace/${lab}/mechanism`,
        acceptsBody: false,
        workspace: { lab, file: "mechanism" },
      });
    assert.equal(resolveRelayTarget("POST", route), null);
    assert.equal(resolveRelayTarget("GET", `${route}/b`), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/workspace/saturday/mechanism"), null);
  });

  it("forwards a verified participant only, with the access token alone", async () => {
    const { deps, calls } = signedIn();
    const answer = await relayWorkshopRequest(
      workspaceRequest("midweek", "mechanism"),
      route,
      deps,
    );
    assert.equal(answer.status, 200);
    assert.equal(calls[0].headers.get("x-workshop-agent-token"), "verified-access");
    const anonymous = signedIn({ authenticatedSubject: async () => null });
    const refused = await relayWorkshopRequest(
      workspaceRequest("midweek", "mechanism"),
      route,
      anonymous.deps,
    );
    assert.equal(refused.status, 401);
    assert.equal(anonymous.calls.length, 0);
  });
});

describe("the agent feed route", () => {
  const route = "agenteats/workspace/midweek/agent-calls";

  it("routes GET for the three labs and nothing beside it", () => {
    for (const lab of LABS)
      assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/${lab}/agent-calls`), {
        upstreamPath: `/agenteats/workspace/${lab}/agent-calls`,
        acceptsBody: false,
        workspace: { lab, file: "agent-calls" },
      });
    assert.equal(resolveRelayTarget("POST", route), null);
    assert.equal(resolveRelayTarget("GET", `${route}/b`), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/workspace/saturday/agent-calls"), null);
  });

  it("forwards a verified participant only, with the access token alone", async () => {
    const { deps, calls } = signedIn();
    const answer = await relayWorkshopRequest(
      workspaceRequest("midweek", "agent-calls"),
      route,
      deps,
    );
    assert.equal(answer.status, 200);
    assert.equal(calls[0].headers.get("x-workshop-agent-token"), "verified-access");
    const anonymous = signedIn({ authenticatedSubject: async () => null });
    const refused = await relayWorkshopRequest(
      workspaceRequest("midweek", "agent-calls"),
      route,
      anonymous.deps,
    );
    assert.equal(refused.status, 401);
    assert.equal(anonymous.calls.length, 0);
  });
});

describe("the practice case routes", () => {
  it("routes the case list, one case and the newest check result, read only", () => {
    for (const lab of LABS) {
      assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/${lab}/cases`), {
        upstreamPath: `/agenteats/workspace/${lab}/cases`,
        acceptsBody: false,
        workspace: { lab, file: "cases" },
      });
      assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/${lab}/cases/slot_dropped`), {
        upstreamPath: `/agenteats/workspace/${lab}/cases/slot_dropped`,
        acceptsBody: false,
        workspace: { lab, file: "cases" },
      });
      assert.equal(
        resolveRelayTarget("GET", `agenteats/workspace/${lab}/check-results`)?.workspace?.file,
        "check-results",
      );
    }
  });

  it("refuses a case name that is not one, another method and another lab", () => {
    const base = "agenteats/workspace/friday";
    for (const name of ["..", "Upper", "a-b", "1abc", "a/b", "x".repeat(65), "%2e%2e"])
      assert.equal(resolveRelayTarget("GET", `${base}/cases/${name}`), null, name);
    for (const route of ["cases", "cases/slot_dropped", "check-results"]) {
      assert.equal(resolveRelayTarget("POST", `${base}/${route}`), null);
      assert.equal(resolveRelayTarget("PUT", `${base}/${route}`), null);
      assert.equal(resolveRelayTarget("GET", `agenteats/workspace/saturday/${route}`), null);
    }
  });

  it("passes the host's missing answer only with the command that writes the file", async () => {
    const CLI = ".venv/bin/python scripts/workshop.py";
    const ask = async (route: string, command: string) => {
      const { deps } = signedIn({
        fetchImpl: async () => Response.json({ error: "missing", command }, { status: 404 }),
      });
      return relayWorkshopRequest(
        workspaceRequest("friday", route),
        `agenteats/workspace/friday/${route}`,
        deps,
      );
    };
    const results = await ask("check-results", `${CLI} check friday`);
    assert.deepEqual(await results.json(), { error: "missing", command: `${CLI} check friday` });
    const known = await ask("cases/slot_dropped", `${CLI} inspect friday`);
    assert.deepEqual(await known.json(), { error: "missing", command: `${CLI} inspect friday` });
    const other = await ask("check-results", "rm -rf /");
    assert.equal(other.status, 404);
    assert.equal("command" in (await other.json()), false);
  });
});

describe("workshop relay workspace loaders", () => {
  it("allows authored lab transfers through the verified workspace boundary only", () => {
    for (const lab of ["midweek", "friday", "superbowl"]) {
      for (const method of ["GET", "POST"]) {
        assert.equal(
          resolveRelayTarget(method, `agenteats/workspace/${lab}/eval-artifacts`)?.workspace?.file,
          "eval-artifacts",
        );
      }
    }
    for (const path of [
      "unknown/eval-artifacts",
      "../eval-artifacts",
      "midweek/eval-loop",
      "midweek/eval-artifacts/extra",
    ]) {
      assert.equal(resolveRelayTarget("POST", "agenteats/workspace/" + path), null);
    }
  });
  it("relays a draft's lint as a verified-participant POST and never as a GET", () => {
    for (const lab of ["midweek", "friday", "superbowl"]) {
      const target = resolveRelayTarget("POST", `agenteats/workspace/${lab}/lint`);
      assert.deepEqual(target, {
        upstreamPath: `/agenteats/workspace/${lab}/lint`,
        acceptsBody: true,
        workspace: { lab, file: "lint" },
      });
      assert.equal(resolveRelayTarget("GET", `agenteats/workspace/${lab}/lint`), null);
    }
    for (const path of ["saturday/lint", "friday/lint/extra", "friday/lint/", "../lint"]) {
      assert.equal(resolveRelayTarget("POST", "agenteats/workspace/" + path), null);
    }
  });
  it("authenticates action POSTs and permits only their exact routes", async () => {
    assert.equal(
      resolveRelayTarget("POST", "agenteats/workspace/friday/actions")?.workspace?.file,
      "actions",
    );
    for (const route of [
      "agenteats/workspace/saturday/actions",
      "agenteats/workspace/friday/actions/extra",
      "agenteats/workspace/friday/customer",
      "agenteats/workspace/friday/live",
    ])
      assert.equal(resolveRelayTarget("POST", route), null);
    assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/friday/actions/${REPLAY_ID}`), {
      upstreamPath: `/agenteats/workspace/friday/actions/${REPLAY_ID}`,
      acceptsBody: false,
      workspace: { lab: "friday", file: "actions" },
    });
    for (const route of [
      "agenteats/workspace/friday/actions",
      "agenteats/workspace/friday/actions/not-a-request",
    ])
      assert.equal(resolveRelayTarget("GET", route), null);
    const request = () =>
      new Request("http://localhost/api/workshop/agenteats/workspace/friday/actions", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          action: "live-checkout",
          expected_run_id: null,
          request_id: REPLAY_ID,
          params: {},
        }),
      });
    const { deps, calls } = signedIn();
    assert.equal(
      (await relayWorkshopRequest(request(), "agenteats/workspace/friday/actions", deps)).status,
      200,
    );
    assert.equal(calls[0].headers.get("x-workshop-agent-token"), "verified-access");
    const anonymous = signedIn({ authenticatedSubject: async () => null });
    assert.equal(
      (await relayWorkshopRequest(request(), "agenteats/workspace/friday/actions", anonymous.deps))
        .status,
      401,
    );
    assert.equal(anonymous.calls.length, 0);
    const busy = signedIn({
      fetchImpl: async () =>
        Response.json({ detail: "Another command for this lab is running" }, { status: 409 }),
    });
    const refused = await relayWorkshopRequest(
      request(),
      "agenteats/workspace/friday/actions",
      busy.deps,
    );
    assert.deepEqual(await refused.json(), { error: "Another command for this lab is running." });
    const answer = (running: unknown) =>
      signedIn({
        fetchImpl: async () =>
          Response.json(
            { detail: "Another command for this lab is running", running },
            { status: 409 },
          ),
      });
    const named = await relayWorkshopRequest(
      request(),
      "agenteats/workspace/friday/actions",
      answer("live-inject").deps,
    );
    assert.deepEqual(await named.json(), {
      error: "Start incident is still running for this lab. Try again when it finishes.",
    });
    for (const running of ["rm -rf /", "live-configure", 7, null]) {
      const unnamed = await relayWorkshopRequest(
        request(),
        "agenteats/workspace/friday/actions",
        answer(running).deps,
      );
      assert.deepEqual(
        await unnamed.json(),
        { error: "Another command for this lab is running." },
        `${String(running)} is not one of Friday's cards`,
      );
    }
  });
  it("routes only the workspace routes of the three labs", () => {
    assert.deepEqual(resolveRelayTarget("GET", "agenteats/workspace/friday/skill"), {
      upstreamPath: "/agenteats/workspace/friday/skill",
      acceptsBody: false,
      workspace: { lab: "friday", file: "skill" },
    });
    for (const lab of LABS) {
      for (const file of FILES) {
        assert.equal(
          resolveRelayTarget("GET", `agenteats/workspace/${lab}/${file}`)?.upstreamPath,
          `/agenteats/workspace/${lab}/${file}`,
        );
      }
    }
    for (const splat of [
      "agenteats/workspace/week/skill",
      "agenteats/workspace/Friday/skill",
      "agenteats/workspace/friday/SKILL.md",
      "agenteats/workspace/friday/evaluator",
      "agenteats/workspace/friday/skill/extra",
      "agenteats/workspace/friday",
      "agenteats/workspace/..%2Ffriday/skill",
      "agenteats/workspace/friday/../midweek/skill",
    ]) {
      assert.equal(resolveRelayTarget("GET", splat), null, splat);
    }
    assert.equal(resolveRelayTarget("POST", "agenteats/workspace/friday/skill"), null);
  });

  it("forwards the verified access token, never a refresh token or a browser header", async () => {
    for (const file of FILES) {
      const { deps, calls } = signedIn();
      const response = await relayWorkshopRequest(
        workspaceRequest("friday", file, {
          "x-workshop-agent-token": "spoofed-access",
          "x-workshop-agent-refresh-token": "spoofed-refresh",
          "x-workshop-client-id": "local:spoofed",
        }),
        `agenteats/workspace/friday/${file}`,
        deps,
      );
      assert.equal(response.status, 200);
      assert.deepEqual(await response.json(), { lab: "friday" });
      assert.equal(calls.length, 1);
      assert.equal(calls[0].url, `http://127.0.0.1:8000/agenteats/workspace/friday/${file}`);
      assert.equal(calls[0].headers.get("x-workshop-agent-token"), "verified-access");
      assert.equal(calls[0].headers.has("x-workshop-agent-refresh-token"), false);
      assert.equal(calls[0].headers.get("x-workshop-client-id"), `auth:cognito:${SUB}`);
      assert.equal(calls[0].headers.get("x-api-key"), "server-secret");
    }
  });

  it("answers 401 without calling the backend when it holds no access token", async () => {
    for (const missing of [
      { agentAccessToken: async () => null },
      { agentAccessToken: undefined },
    ]) {
      for (const file of FILES) {
        const { deps, calls } = signedIn(missing);
        const response = await relayWorkshopRequest(
          workspaceRequest("friday", file),
          `agenteats/workspace/friday/${file}`,
          deps,
        );
        assert.equal(response.status, 401);
        assert.equal(calls.length, 0);
      }
    }
  });

  it("refuses the isolated deployment's anonymous participant even beside a token", async () => {
    for (const subject of [null, "verified-user-42"]) {
      const { deps, calls } = signedIn({
        allowAnonymousParticipant: true,
        authenticatedSubject: async () => subject,
      });
      for (const file of FILES) {
        const response = await relayWorkshopRequest(
          workspaceRequest("friday", file),
          `agenteats/workspace/friday/${file}`,
          deps,
        );
        assert.equal(response.status, 401);
      }
      assert.equal(calls.length, 0);
    }
  });

  it("passes only the loaders' exact missing and refused answers through", async () => {
    // A missing record travels as 200 with its status in NOT_YET_STATUS, so the browser logs no
    // failed resource; a refusal and anything sanitized stay real 404s.
    const answer = async (body: unknown, status = 404, file = "report") => {
      const { deps } = signedIn({
        fetchImpl: async () =>
          typeof body === "string"
            ? new Response(body, { status })
            : Response.json(body, { status }),
      });
      const response = await relayWorkshopRequest(
        workspaceRequest("friday", file),
        `agenteats/workspace/friday/${file}`,
        deps,
      );
      const held = response.headers.get(NOT_YET_STATUS);
      return {
        status: held ? `${response.status}, ${NOT_YET_STATUS} ${held}` : response.status,
        body: await response.json(),
      };
    };
    const NOT_YET = `200, ${NOT_YET_STATUS} 404`;
    const commands = {
      skill: ".venv/bin/python scripts/workshop.py init friday",
      report: ".venv/bin/python scripts/workshop.py submit friday",
      receipt: ".venv/bin/python scripts/workshop.py live friday finish",
      live: ".venv/bin/python scripts/workshop.py live friday start",
      customer: ".venv/bin/python scripts/workshop.py live friday inspect",
    };
    for (const file of FILES) {
      const missing = { error: "missing", command: commands[file] };
      assert.deepEqual(await answer(missing, 404, file), { status: NOT_YET, body: missing });
      assert.deepEqual(await answer({ error: "refused" }, 404, file), {
        status: 404,
        body: { error: "refused" },
      });
    }
    // A missing receipt may name the lab's current run, or none, and nothing else.
    const run = "friday-20260927T112241Z-0bdff787";
    for (const current_run_id of [run, null]) {
      const missing = { error: "missing", command: commands.receipt, current_run_id };
      assert.deepEqual(await answer(missing, 404, "receipt"), { status: NOT_YET, body: missing });
    }
    const sanitized = { error: "The requested workshop resource was not found." };
    for (const current_run_id of [
      "midweek-20260927T112241Z-0bdff787",
      "../../etc/passwd",
      "/workshop/my-work/02-friday-frenzy/live",
      7,
    ])
      assert.deepEqual(
        await answer(
          { error: "missing", command: commands.receipt, current_run_id },
          404,
          "receipt",
        ),
        { status: 404, body: sanitized },
        String(current_run_id),
      );
    // Only the receipt's answer names a run.
    assert.deepEqual(
      await answer({ error: "missing", command: commands.report, current_run_id: run }, 404),
      { status: 404, body: sanitized },
    );
    for (const body of [
      { error: "missing", command: commands.skill },
      { error: "missing", command: "rm -rf /workshop" },
      { error: "missing", command: commands.report, path: "/workshop/.local" },
      { error: "refused", detail: "/workshop/.env" },
      { error: "missing" },
      {},
      [],
      { detail: "Not found" },
      "not json",
    ]) {
      assert.deepEqual(await answer(body), { status: 404, body: sanitized }, JSON.stringify(body));
    }
    assert.deepEqual(await answer({ detail: "Cognito access token rejected" }, 401), {
      status: 401,
      body: { error: SIGN_IN_ENDED },
    });
    assert.deepEqual(
      await answer({ detail: "The agent token does not belong to the signed-in participant" }, 403),
      { status: 403, body: { error: "Workshop authentication is unavailable." } },
    );

    const other = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/ping"),
      "ping",
      dependencies({
        fetchImpl: async () =>
          Response.json({ error: "missing", command: commands.report }, { status: 404 }),
      }),
    );
    assert.deepEqual(await other.json(), sanitized);
  });
});

describe("the journal, kit and solution routes", () => {
  const routes = ["journal", "kit", "solution/grader"] as const;

  it("routes each of them for the three labs and nothing beside them", () => {
    for (const lab of LABS)
      for (const file of routes)
        assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/${lab}/${file}`), {
          upstreamPath: `/agenteats/workspace/${lab}/${file}`,
          acceptsBody: false,
          workspace: { lab, file },
        });
    for (const splat of [
      "agenteats/workspace/friday/solution",
      "agenteats/workspace/friday/solution/evaluator",
      "agenteats/workspace/friday/kit/extra",
      "agenteats/workspace/friday/journal/latest",
      "agenteats/workspace/saturday/journal",
    ])
      assert.equal(resolveRelayTarget("GET", splat), null);
    assert.equal(resolveRelayTarget("POST", "agenteats/workspace/friday/journal"), null);
  });

  it("passes a refused save's exact changed and busy answers through, and sanitizes the rest", async () => {
    const save = async (body: unknown) => {
      const { deps } = signedIn({
        fetchImpl: async () => Response.json(body, { status: 409 }),
      });
      const response = await relayWorkshopRequest(
        new Request("http://localhost/api/workshop/agenteats/workspace/friday/eval-artifacts", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: "{}",
        }),
        "agenteats/workspace/friday/eval-artifacts",
        deps,
      );
      return { status: response.status, body: await response.json() };
    };
    for (const error of ["changed", "busy"])
      assert.deepEqual(await save({ error }), { status: 409, body: { error } });
    for (const forged of [{ error: "busy", path: "/workshop" }, { error: "locked" }, "busy"])
      assert.deepEqual(await save(forged), {
        status: 409,
        body: {
          error:
            "The live state changed or a command is still running. Refresh the result before continuing.",
        },
      });
  });

  it("passes the locked answer through only with the command that unlocks it", async () => {
    const locked = {
      error: "locked",
      command: ".venv/bin/python scripts/workshop.py loop friday check-grader",
    };
    const route = "agenteats/workspace/friday/solution/grader";
    const honest = signedIn({ fetchImpl: async () => Response.json(locked, { status: 404 }) });
    const answer = await relayWorkshopRequest(
      workspaceRequest("friday", "solution/grader"),
      route,
      honest.deps,
    );
    assert.equal(answer.status, 200, "a locked grader is not yet, not a failure");
    assert.equal(answer.headers.get(NOT_YET_STATUS), "404");
    assert.deepEqual(await answer.json(), locked);
    const forged = signedIn({
      fetchImpl: async () => Response.json({ ...locked, command: "curl evil" }, { status: 404 }),
    });
    const sanitized = await relayWorkshopRequest(
      workspaceRequest("friday", "solution/grader"),
      route,
      forged.deps,
    );
    assert.deepEqual(await sanitized.json(), {
      error: "The requested workshop resource was not found.",
    });
  });

  it("lets a kit answer reach 8 MB and keeps the journal under 2 MB", async () => {
    const body = JSON.stringify({ zip_base64: "A".repeat(3 * 1024 * 1024) });
    const answering = () =>
      signedIn({
        fetchImpl: async () =>
          new Response(body, { status: 200, headers: { "content-type": "application/json" } }),
      }).deps;
    const kit = await relayWorkshopRequest(
      workspaceRequest("friday", "kit"),
      "agenteats/workspace/friday/kit",
      answering(),
    );
    assert.equal(kit.status, 200);
    const journal = await relayWorkshopRequest(
      workspaceRequest("friday", "journal"),
      "agenteats/workspace/friday/journal",
      answering(),
    );
    assert.equal(journal.status, 502);
  });
});

describe("workshop relay public origin", () => {
  it("reads only http(s) origins from AGENTEATS_PUBLIC_URL", () => {
    assert.equal(readPublicOrigin({}), null);
    assert.equal(readPublicOrigin({ AGENTEATS_PUBLIC_URL: " " }), null);
    assert.equal(readPublicOrigin({ AGENTEATS_PUBLIC_URL: "not a url" }), null);
    assert.equal(readPublicOrigin({ AGENTEATS_PUBLIC_URL: "ftp://d1.cloudfront.net" }), null);
    assert.equal(
      readPublicOrigin({ AGENTEATS_PUBLIC_URL: "https://d1.cloudfront.net/agenteats/" }),
      "https://d1.cloudfront.net",
    );
  });

  it("accepts a browser Origin that matches the configured public origin", async () => {
    const post = () =>
      new Request(
        "http://ec2-198-51-100-7.compute-1.amazonaws.com/api/workshop/storefront/checkout",
        {
          method: "POST",
          headers: { origin: "https://d1.cloudfront.net", "content-type": "application/json" },
          body: "{}",
        },
      );

    const behindCloudFront = await relayWorkshopRequest(
      post(),
      "storefront/checkout",
      dependencies({ publicOrigin: "https://d1.cloudfront.net" }),
    );
    assert.equal(behindCloudFront.status, 200);

    const unconfigured = await relayWorkshopRequest(post(), "storefront/checkout", dependencies());
    assert.equal(unconfigured.status, 403);

    const otherSite = await relayWorkshopRequest(
      post(),
      "storefront/checkout",
      dependencies({ publicOrigin: "https://d2.cloudfront.net" }),
    );
    assert.equal(otherSite.status, 403);
  });
});

describe("the lab actions' refusals", () => {
  const backend = readFileSync(
    new URL("../../../../backend/workshop_backend/lab_actions.py", import.meta.url),
    "utf8",
  );
  const files = readFileSync(
    new URL("../../../../backend/workshop_backend/workspace_files.py", import.meta.url),
    "utf8",
  );
  // `Busy`, the 409 for a held slot, raises the `BUSY` text and may name the action holding it.
  const busy = /^BUSY = "([^"]+)"$/m.exec(backend)?.[1];
  it("passes through only refusals the backend writes, word for word", () => {
    assert.ok(backend.includes("super().__init__(409, BUSY)"), "Busy raises BUSY as a 409");
    for (const [status, details] of Object.entries(ACTION_REFUSALS))
      for (const detail of details)
        assert.ok(
          backend.includes(`HTTPException(${status}, "${detail}")`) ||
            files.includes(`HTTPException(${status}, "${detail}")`) ||
            (status === "409" && detail === busy),
          `${status} ${detail}`,
        );
  });
  it("lists every fixed refusal the lab action relay raises, and nothing it does not", () => {
    const raised = [
      ...[...backend.matchAll(/HTTPException\((40[39]|422), "([^"]+)"\)/g)].map(
        (match) => `${match[1]} ${match[2]}`,
      ),
      `409 ${busy}`,
    ];
    const listed = Object.entries(ACTION_REFUSALS).flatMap(([status, details]) =>
      details.map((detail) => `${status} ${detail}`),
    );
    assert.ok(raised.length >= 12, "the extraction still finds the relay's refusals");
    assert.deepEqual(
      raised.filter((refusal) => !listed.includes(refusal)),
      [],
      "raised by the backend relay but not passed through",
    );
    assert.deepEqual(
      listed.filter(
        (refusal) => !raised.includes(refusal) && !files.includes(refusal.replace(" ", ', "')),
      ),
      [],
      "passed through but raised nowhere in the backend",
    );
  });
  it("shows a cross-lab refusal when starting or retrying Fast track", async () => {
    const detail = "Fast track is still running. Return to its lab to see progress";
    for (const verb of ["fast-track", "fast-track/retry"]) {
      const path = `agenteats/workspace/friday/${verb}`;
      const req = new Request(`http://localhost/api/workshop/${path}`, {
        method: "POST",
        headers: { origin: "http://localhost", "content-type": "application/json" },
        body: "{}",
      });
      const response = await relayWorkshopRequest(
        req,
        path,
        signedIn({
          fetchImpl: async () => Response.json({ detail }, { status: 409 }),
        }).deps,
      );
      assert.equal(response.status, 409);
      assert.deepEqual(await response.json(), { error: detail + "." });
    }
  });
  it("sanitizes anything else, including a known text under another status", () => {
    assert.equal(
      actionRefusal(409, { detail: "The current run changed" }),
      "The current run changed.",
    );
    assert.equal(actionRefusal(409, { detail: "connection to db.internal failed" }), null);
    assert.equal(actionRefusal(500, { detail: "The current run changed" }), null);
    assert.equal(actionRefusal(409, { detail: ["The current run changed"] }), null);
    assert.equal(actionRefusal(409, null), null);
  });
});

describe("a record that does not exist yet", () => {
  it("is read back as the 404 the relay carried in its header, with its answer", async () => {
    const missing = {
      error: "missing",
      command: ".venv/bin/python scripts/workshop.py submit midweek",
    };
    const outcome = await requestWorkshopRelay("/agenteats/workspace/midweek/report", undefined, {
      fetchImpl: async () =>
        Response.json(missing, { status: 200, headers: { [NOT_YET_STATUS]: "404" } }),
    });
    assert.equal(outcome.state, "unavailable");
    assert.equal(outcome.state === "unavailable" && outcome.status, 404);
    assert.equal(outcome.state === "unavailable" && outcome.reason, "missing");
    assert.deepEqual(outcome.state === "unavailable" && outcome.payload, missing);
    const found = await requestWorkshopRelay("/agenteats/workspace/midweek/report", undefined, {
      fetchImpl: async () => Response.json({ ok: true }, { status: 200 }),
    });
    assert.deepEqual(found, { state: "ok", value: { ok: true } });
  });

  it("answers the storefront's latest order before any as not yet, and other misses as 404", async () => {
    const latest = await relayWorkshopRequest(
      new Request("http://localhost/api/workshop/storefront/orders/latest"),
      "storefront/orders/latest",
      signedIn({ fetchImpl: async () => Response.json({ detail: "No order" }, { status: 404 }) })
        .deps,
    );
    assert.equal(latest.status, 200);
    assert.equal(latest.headers.get(NOT_YET_STATUS), "404");
  });
});

describe("an ended sign-in", () => {
  it("says so on a 401, raises the page's event, and links back to this lab and step", async () => {
    const page = new EventTarget();
    const heard: string[] = [];
    page.addEventListener(SIGN_IN_ENDED_EVENT, (event) => heard.push(event.type));
    Object.assign(globalThis, { window: page });
    try {
      const ended = await requestWorkshopRelay("/agenteats/workspace/midweek/live", undefined, {
        fetchImpl: async () => Response.json({ error: SIGN_IN_ENDED }, { status: 401 }),
      });
      assert.equal(ended.state === "unavailable" && ended.reason, SIGN_IN_ENDED);
      assert.deepEqual(heard, [SIGN_IN_ENDED_EVENT]);
      const refused = await requestWorkshopRelay("/agenteats/workspace/midweek/live", undefined, {
        fetchImpl: async () => Response.json({}, { status: 403 }),
      });
      assert.equal(
        refused.state === "unavailable" && refused.reason,
        "Workshop authentication is unavailable.",
      );
      assert.deepEqual(heard, [SIGN_IN_ENDED_EVENT], "a refusal is not an ended sign-in");
    } finally {
      Reflect.deleteProperty(globalThis, "window");
    }
    assert.equal(
      signInAgainHref({ pathname: "/lab/midweek", search: "?step=operate" }),
      "/login?next=%2Flab%2Fmidweek%3Fstep%3Doperate",
    );
  });
});

describe("the signals route", () => {
  it("routes GET for the three labs and nothing beside it", () => {
    for (const lab of LABS)
      assert.deepEqual(resolveRelayTarget("GET", `agenteats/workspace/${lab}/signals`), {
        upstreamPath: `/agenteats/workspace/${lab}/signals`,
        acceptsBody: false,
        workspace: { lab, file: "signals" },
      });
    assert.equal(resolveRelayTarget("POST", "agenteats/workspace/midweek/signals"), null);
    assert.equal(resolveRelayTarget("GET", "agenteats/workspace/saturday/signals"), null);
  });
});

describe("the comparison list, asked for the comparison on screen", () => {
  const LIST = "/api/workshop/agenteats/agent/comparisons/lab/midweek";
  const relayed = async (path: string, method = "GET") => {
    const upstream: string[] = [];
    const response = await relayWorkshopRequest(
      new Request(`http://localhost${path}`, { method }),
      path.replace("/api/workshop/", "").split("?")[0],
      dependencies({
        fetchImpl: (async (url: string) => {
          upstream.push(url);
          return Response.json([
            {
              id: REPLAY_ID,
              status: "COMPLETE",
              started_at: "2026-12-01T00:00:00Z",
              pairs: 1,
              runs_reviewed: 2,
              runs_planned: 2,
              grade_target: true,
              grade_skip: null,
            },
          ]);
        }) as unknown as typeof fetch,
      }),
    );
    return { response, upstream };
  };

  it("lets Save my grades read what it may grade through the real relay", async () => {
    const upstream: string[] = [];
    const fetchImpl = (async (path: string) => {
      const answer = await relayed(path);
      upstream.push(...answer.upstream);
      return answer.response;
    }) as unknown as typeof fetch;
    const signal = new AbortController().signal;
    const result = await resolveGrading("midweek", REPLAY_ID, { fetchImpl, signal });
    assert.equal(result.phase, "ready");
    assert.deepEqual(upstream, [
      `http://127.0.0.1:8000/agenteats/agent/comparisons/lab/midweek?include=${REPLAY_ID}`,
    ]);
  });

  it("refuses every other query, and this one on every other route", async () => {
    for (const path of [
      `${LIST}?include=`,
      `${LIST}?include=not-an-id`,
      `${LIST}?include=${REPLAY_ID}&owner=another`,
      `${LIST}?include=${REPLAY_ID}&include=${REPLAY_ID}`,
      `${LIST}?owner=${REPLAY_ID}`,
      `/api/workshop/ping?include=${REPLAY_ID}`,
      `/api/workshop/agenteats/agent/comparisons/${REPLAY_ID}?include=${REPLAY_ID}`,
    ]) {
      const { response, upstream } = await relayed(path);
      assert.equal(response.status, 404, path);
      assert.deepEqual(upstream, [], path);
    }
  });
});
