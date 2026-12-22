import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdtemp, readFile, readdir, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { CognitoTokenStore } from "./cognito-token-store.server.ts";
import { beforeEach, describe, it } from "node:test";
import { SignJWT, exportJWK, generateKeyPair } from "jose";
import {
  CALLBACK_PATH,
  LOGIN_COOKIE,
  LOGOUT_PATH,
  SESSION_COOKIE,
  beginLogin,
  agentAccessToken,
  completeLogin,
  discoverEndpoints,
  endSession,
  gateRequest,
  handleLoginRequest,
  handleLogoutRequest,
  participantSubject,
  readAuthGate,
  readSession,
  resetDiscoveryCache,
  safeReturnPath,
  signPayload,
  verifyPayload,
  type AuthGate,
  type CognitoConfig,
} from "./cognito.server.ts";

const ISSUER = "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TESTPOOL";
const AUTHORIZE = "https://auth.example.com/oauth2/authorize";
const TOKEN = "https://auth.example.com/oauth2/token";
const JWKS = `${ISSUER}/.well-known/jwks.json`;
const LOGOUT = "https://auth.example.com/logout";
const NOW = Date.UTC(2026, 8, 2, 12, 0, 0);

it("keeps the discovery deadline active after headers arrive", async (context) => {
  resetDiscoveryCache();
  context.mock.timers.enable({ apis: ["setTimeout"] });
  let signal: AbortSignal | undefined;
  let stream: ReadableStreamDefaultController<Uint8Array>;
  const pending = discoverEndpoints(ISSUER, async (_input, init) => {
    signal = init!.signal!;
    return new Response(
      new ReadableStream<Uint8Array>({
        start(controller) {
          stream = controller;
          signal!.addEventListener("abort", () => controller.error(new Error("Timed out")));
        },
      }),
    );
  });
  const refused = assert.rejects(pending, /Timed out/);
  try {
    // The fetch has returned its headers and the body has not produced a byte.
    await Promise.resolve();
    await Promise.resolve();
    context.mock.timers.tick(15_001);
    assert.equal(signal?.aborted, true);
  } finally {
    if (!signal?.aborted) stream!.error(new Error("Timed out"));
    await refused;
  }
  // A failed discovery is evicted, so a retry can succeed.
  assert.equal((await discoverEndpoints(ISSUER, fakeFetch({}))).tokenEndpoint, TOKEN);
});

it("refuses an oversized discovery body without caching it", async () => {
  resetDiscoveryCache();
  await assert.rejects(
    discoverEndpoints(ISSUER, async () => new Response(" ".repeat(1_048_577))),
    /response exceeds/,
  );
  assert.equal((await discoverEndpoints(ISSUER, fakeFetch({}))).tokenEndpoint, TOKEN);
});

// The pool's signing key and one that is not the pool's, so a forged token is
// a real forgery rather than a malformed string.
const poolKey = await generateKeyPair("RS256");
const strangerKey = await generateKeyPair("RS256");
const poolJwks = {
  keys: [{ ...(await exportJWK(poolKey.publicKey)), kid: "k", alg: "RS256", use: "sig" }],
};

const config: CognitoConfig = {
  issuer: ISSUER,
  clientId: "client-123",
  clientSecret: "client-secret",
  publicOrigin: "https://d111.cloudfront.net",
  secret: "x".repeat(48),
};

const fullEnv = {
  WORKSHOP_AUTH_REQUIRED: "1",
  COGNITO_ISSUER: `${ISSUER}/`,
  COGNITO_CLIENT_ID: "client-123",
  COGNITO_CLIENT_SECRET: "client-secret",
  AGENTEATS_PUBLIC_URL: "https://d111.cloudfront.net/",
  AGENTEATS_AUTH_SECRET: "x".repeat(48),
};

type TokenCall = { authorization: string | null; body: URLSearchParams };

function jwt(
  claims: Record<string, unknown>,
  key = poolKey.privateKey,
  kid = "k",
): Promise<string> {
  return new SignJWT(claims).setProtectedHeader({ alg: "RS256", kid }).sign(key);
}

function fakeFetch(options: {
  claims?: (nonce: string) => Record<string, unknown>;
  tokenStatus?: number;
  discoveryStatus?: number;
  calls?: TokenCall[];
  revocations?: TokenCall[];
  signingKey?: CryptoKey;
  kid?: string;
  endSession?: boolean;
  jwksFetches?: { count: number };
  accessClaims?: Record<string, unknown>;
  jwksStatus?: number;
}): typeof fetch {
  return async (input, init) => {
    const url = String(input);
    if (url === `${ISSUER}/.well-known/openid-configuration`) {
      if (options.discoveryStatus) return new Response("nope", { status: options.discoveryStatus });
      return Response.json({
        authorization_endpoint: AUTHORIZE,
        token_endpoint: TOKEN,
        jwks_uri: JWKS,
        ...(options.endSession === false ? {} : { end_session_endpoint: LOGOUT }),
      });
    }
    if (url === JWKS) {
      if (options.jwksStatus) return new Response("nope", { status: options.jwksStatus });
      if (options.jwksFetches) options.jwksFetches.count += 1;
      return Response.json(poolJwks);
    }
    if (url === new URL("/oauth2/revoke", TOKEN).toString()) {
      options.revocations?.push({
        authorization: new Headers(init?.headers).get("authorization"),
        body: new URLSearchParams(String(init?.body)),
      });
      return new Response(null, { status: 200 });
    }
    if (url === TOKEN) {
      const body = new URLSearchParams(String(init?.body));
      const headers = new Headers(init?.headers);
      options.calls?.push({ authorization: headers.get("authorization"), body });
      if (options.tokenStatus) return new Response("{}", { status: options.tokenStatus });
      const nonce = body.get("nonce") ?? "";
      const claims = options.claims?.(nonce) ?? defaultClaims(nonce);
      const idToken = await jwt(claims, options.signingKey ?? poolKey.privateKey, options.kid);
      const accessToken = await jwt(
        options.accessClaims ?? {
          iss: ISSUER,
          client_id: config.clientId,
          sub: claims.sub,
          token_use: "access",
          exp: claims.exp,
        },
        options.signingKey ?? poolKey.privateKey,
        options.kid,
      );
      return Response.json({
        id_token: idToken,
        access_token: accessToken,
        refresh_token: "retained-refresh-token",
        token_type: "Bearer",
      });
    }
    throw new Error(`unexpected fetch ${url}`);
  };
}

function defaultClaims(nonce: string): Record<string, unknown> {
  return {
    iss: ISSUER,
    aud: "client-123",
    sub: "11111111-2222-3333-4444-555555555555",
    "cognito:username": "participant",
    token_use: "id",
    nonce,
    exp: Math.floor(NOW / 1000) + 3600,
  };
}

function cookieValue(response: Response, name: string): string | undefined {
  const header = response.headers.getSetCookie().find((cookie) => cookie.startsWith(`${name}=`));
  return header?.slice(name.length + 1).split(";")[0];
}

function cookieAttributes(response: Response, name: string): string {
  return response.headers.getSetCookie().find((cookie) => cookie.startsWith(`${name}=`)) ?? "";
}

function decodeLoginCookie(value: string): { s: string; n: string; v: string; r: string } {
  return JSON.parse(Buffer.from(value.split(".")[0], "base64url").toString("utf8"));
}

async function startLogin(next = "/ops") {
  const response = await beginLogin(
    new Request(`https://d111.cloudfront.net/login?next=${encodeURIComponent(next)}`),
    config,
    { fetchImpl: fakeFetch({}), now: () => NOW },
  );
  const loginCookie = cookieValue(response, LOGIN_COOKIE);
  assert.ok(loginCookie, "login cookie was set");
  return { response, loginCookie, state: decodeLoginCookie(loginCookie) };
}

async function finishLogin(
  loginCookie: string,
  state: { s: string; n: string },
  fetchOptions: Parameters<typeof fakeFetch>[0] = {},
  query = `code=abc&state=${encodeURIComponent(state.s)}`,
) {
  const fetchImpl = fakeFetch({
    ...fetchOptions,
    claims: fetchOptions.claims ?? (() => defaultClaims(state.n)),
  });
  return completeLogin(
    new Request(`https://d111.cloudfront.net${CALLBACK_PATH}?${query}`, {
      headers: { cookie: `${LOGIN_COOKIE}=${loginCookie}` },
    }),
    config,
    { fetchImpl, now: () => NOW },
  );
}

describe("readAuthGate", () => {
  it("is open when nothing asks for sign-in", () => {
    assert.deepEqual(readAuthGate({}), { mode: "open" });
    assert.deepEqual(readAuthGate({ AGENTEATS_PUBLIC_URL: "https://x.example" }), { mode: "open" });
  });

  it("fails closed when sign-in is required but not configured", () => {
    const gate = readAuthGate({ WORKSHOP_AUTH_REQUIRED: "1" });
    assert.equal(gate.mode, "misconfigured");
    assert.ok(gate.mode === "misconfigured" && gate.problems.length === 5);
  });

  it("fails closed when Cognito is partially configured without the flag", () => {
    const gate = readAuthGate({ COGNITO_ISSUER: ISSUER });
    assert.equal(gate.mode, "misconfigured");
  });

  it("rejects a plain-http public URL that is not loopback and a short secret", () => {
    const gate = readAuthGate({
      ...fullEnv,
      AGENTEATS_PUBLIC_URL: "http://example.com",
      AGENTEATS_AUTH_SECRET: "short",
    });
    assert.equal(gate.mode, "misconfigured");
    assert.ok(
      gate.mode === "misconfigured" &&
        gate.problems.some((problem) => problem.startsWith("AGENTEATS_PUBLIC_URL")) &&
        gate.problems.some((problem) => problem.startsWith("AGENTEATS_AUTH_SECRET")),
    );
  });

  it("reads the sign-in name for login_hint and ignores one Cognito would not issue", () => {
    const hinted = readAuthGate({ ...fullEnv, AGENTEATS_SIGN_IN_USERNAME: " participant " });
    assert.ok(hinted.mode === "cognito" && hinted.config.loginHint === "participant");
    for (const bad of ["", "two words", "a&b=c", "x".repeat(129)]) {
      const gate = readAuthGate({ ...fullEnv, AGENTEATS_SIGN_IN_USERNAME: bad });
      assert.ok(gate.mode === "cognito" && gate.config.loginHint === undefined, bad);
    }
  });

  it("normalizes a complete configuration and allows http localhost", () => {
    const gate = readAuthGate(fullEnv);
    assert.equal(gate.mode, "cognito");
    assert.deepEqual(gate.mode === "cognito" && gate.config, config);
    const local = readAuthGate({ ...fullEnv, AGENTEATS_PUBLIC_URL: "http://localhost:3100/x" });
    assert.ok(local.mode === "cognito" && local.config.publicOrigin === "http://localhost:3100");
  });
});

describe("signed payloads", () => {
  it("round-trips, rejects tampering, and honors expiry", () => {
    const now = Math.floor(NOW / 1000);
    const token = signPayload({ sub: "a", exp: now + 60 }, config.secret);
    assert.deepEqual(verifyPayload(token, config.secret, now), { sub: "a", exp: now + 60 });
    assert.equal(verifyPayload(token, "y".repeat(48), now), null);
    assert.equal(verifyPayload(`${token}x`, config.secret, now), null);
    assert.equal(verifyPayload(token, config.secret, now + 60), null);
    assert.equal(verifyPayload("garbage", config.secret, now), null);
    assert.equal(verifyPayload(undefined, config.secret, now), null);
  });
});

describe("safeReturnPath", () => {
  it("keeps same-site paths and falls back to / for everything else", () => {
    const origin = config.publicOrigin;
    assert.equal(safeReturnPath("/ops?event=friday", origin), "/ops?event=friday");
    assert.equal(safeReturnPath(null, origin), "/");
    assert.equal(safeReturnPath("//evil.example/x", origin), "/");
    assert.equal(safeReturnPath("/\\evil.example", origin), "/");
    assert.equal(safeReturnPath("https://evil.example/", origin), "/");
    assert.equal(safeReturnPath("ops", origin), "/");
    assert.equal(safeReturnPath(`/${"a".repeat(5000)}`, origin), "/");
  });
});

describe("beginLogin", () => {
  beforeEach(resetDiscoveryCache);

  it("redirects to Cognito with state, nonce, and an S256 PKCE challenge", async () => {
    const { response, state } = await startLogin("/ops?event=midweek");
    assert.equal(response.status, 302);
    const location = new URL(response.headers.get("location") ?? "");
    assert.equal(`${location.origin}${location.pathname}`, AUTHORIZE);
    assert.equal(location.searchParams.get("response_type"), "code");
    assert.equal(location.searchParams.get("client_id"), "client-123");
    assert.equal(
      location.searchParams.get("redirect_uri"),
      `https://d111.cloudfront.net${CALLBACK_PATH}`,
    );
    assert.equal(location.searchParams.get("scope"), "openid profile");
    assert.equal(location.searchParams.get("state"), state.s);
    assert.equal(location.searchParams.get("nonce"), state.n);
    assert.equal(location.searchParams.get("code_challenge_method"), "S256");
    assert.equal(
      location.searchParams.get("code_challenge"),
      createHash("sha256").update(state.v).digest("base64url"),
    );
    assert.equal(state.r, "/ops?event=midweek");
    const attributes = cookieAttributes(response, LOGIN_COOKIE);
    for (const expected of ["HttpOnly", "Secure", "SameSite=Lax", "Path=/", "Max-Age=600"]) {
      assert.ok(attributes.includes(expected), `${expected} in ${attributes}`);
    }
  });

  it("fills Username with the workshop's sign-in name when it has one", async () => {
    const plain = await startLogin();
    const location = new URL(plain.response.headers.get("location") ?? "");
    assert.equal(location.searchParams.get("login_hint"), null);
    const hinted = await beginLogin(
      new Request("https://d111.cloudfront.net/login?next=%2Fops"),
      { ...config, loginHint: "participant" },
      { fetchImpl: fakeFetch({}), now: () => NOW },
    );
    const hintedLocation = new URL(hinted.headers.get("location") ?? "");
    assert.equal(hintedLocation.searchParams.get("login_hint"), "participant");
  });

  it("accepts http endpoints only from a loopback issuer", async () => {
    const localIssuer = "http://127.0.0.1:9400";
    const localConfig = { ...config, issuer: localIssuer };
    const localFetch: typeof fetch = async (input) => {
      const url = String(input);
      if (url === `${localIssuer}/.well-known/openid-configuration`) {
        return Response.json({
          authorization_endpoint: `${localIssuer}/authorize`,
          token_endpoint: `${localIssuer}/token`,
          jwks_uri: `${localIssuer}/jwks`,
        });
      }
      throw new Error(`unexpected fetch ${url}`);
    };
    const response = await beginLogin(
      new Request("https://d111.cloudfront.net/login"),
      localConfig,
      {
        fetchImpl: localFetch,
        now: () => NOW,
      },
    );
    assert.equal(response.status, 302);
    assert.match(
      response.headers.get("location") ?? "",
      /^http:\/\/127\.0\.0\.1:9400\/authorize\?/,
    );

    resetDiscoveryCache();
    const remoteHttp: typeof fetch = async () =>
      Response.json({
        authorization_endpoint: "http://auth.example.com/authorize",
        token_endpoint: TOKEN,
        jwks_uri: JWKS,
      });
    const refused = await beginLogin(new Request("https://d111.cloudfront.net/login"), config, {
      fetchImpl: remoteHttp,
      now: () => NOW,
    });
    assert.equal(refused.status, 503);
  });

  it("returns 503 when discovery fails", async () => {
    const response = await beginLogin(new Request("https://d111.cloudfront.net/login"), config, {
      fetchImpl: fakeFetch({ discoveryStatus: 500 }),
      now: () => NOW,
    });
    assert.equal(response.status, 503);
  });

  it("is 404 when sign-in is not enabled and 503 when misconfigured", async () => {
    const request = new Request("https://d111.cloudfront.net/login");
    assert.equal((await handleLoginRequest(request, { mode: "open" })).status, 404);
    const broken = await handleLoginRequest(request, { mode: "misconfigured", problems: ["x"] });
    assert.equal(broken.status, 503);
  });
});

describe("completeLogin", () => {
  beforeEach(resetDiscoveryCache);

  it("exchanges the code with client credentials and PKCE, then issues a session", async () => {
    const { loginCookie, state } = await startLogin("/ops");
    const calls: TokenCall[] = [];
    const response = await finishLogin(loginCookie, state, { calls });
    assert.equal(response.status, 302, await response.text());
    assert.equal(response.headers.get("location"), "/ops");

    assert.equal(calls.length, 1);
    const expectedBasic = Buffer.from("client-123:client-secret").toString("base64");
    assert.equal(calls[0].authorization, `Basic ${expectedBasic}`);
    assert.equal(calls[0].body.get("grant_type"), "authorization_code");
    assert.equal(calls[0].body.get("code"), "abc");
    assert.equal(calls[0].body.get("code_verifier"), state.v);
    assert.equal(calls[0].body.get("redirect_uri"), `https://d111.cloudfront.net${CALLBACK_PATH}`);

    const session = cookieValue(response, SESSION_COOKIE);
    assert.ok(session);
    assert.ok(cookieAttributes(response, SESSION_COOKIE).includes("Max-Age=43200"));
    assert.ok(cookieAttributes(response, LOGIN_COOKIE).includes("Max-Age=0"));

    const authed = new Request("https://d111.cloudfront.net/ops", {
      headers: { cookie: `${SESSION_COOKIE}=${session}` },
    });
    assert.deepEqual(readSession(authed, config, NOW), {
      sub: "11111111-2222-3333-4444-555555555555",
      username: "participant",
    });
    // The fixture clock, not the wall clock: this session expires at a fixed
    // instant and the real date passes it.
    assert.equal(
      participantSubject(authed, { mode: "cognito", config }, NOW),
      "cognito:11111111-2222-3333-4444-555555555555",
    );
    assert.equal(participantSubject(authed, { mode: "cognito", config }, NOW + 43_200_001), null);
    assert.equal(readSession(authed, config, NOW + 13 * 60 * 60 * 1000), null);
  });

  it("rejects a missing login cookie, a state mismatch, and a provider error", async () => {
    const { loginCookie, state } = await startLogin();
    const noCookie = await completeLogin(
      new Request(`https://d111.cloudfront.net${CALLBACK_PATH}?code=abc&state=${state.s}`),
      config,
      { fetchImpl: fakeFetch({}), now: () => NOW },
    );
    assert.equal(noCookie.status, 400);

    const wrongState = await finishLogin(loginCookie, state, {}, "code=abc&state=other");
    assert.equal(wrongState.status, 400);
    assert.ok(cookieAttributes(wrongState, LOGIN_COOKIE).includes("Max-Age=0"));

    const denied = await finishLogin(loginCookie, state, {}, "error=access_denied");
    assert.equal(denied.status, 400);
  });

  it("rejects ID tokens with the wrong nonce, audience, issuer, or an expired time", async () => {
    const { loginCookie, state } = await startLogin();
    const variants: Array<[string, Partial<Record<string, unknown>>]> = [
      ["nonce", { nonce: "other" }],
      ["audience", { aud: "someone-else" }],
      ["issuer", { iss: "https://evil.example" }],
      ["expiry", { exp: Math.floor(NOW / 1000) - 1 }],
      ["token_use", { token_use: "access" }],
    ];
    for (const [label, override] of variants) {
      resetDiscoveryCache();
      const response = await finishLogin(loginCookie, state, {
        claims: () => ({ ...defaultClaims(state.n), ...override }),
      });
      assert.equal(response.status, 401, label);
      assert.equal(cookieValue(response, SESSION_COOKIE), undefined, label);
    }
  });

  it("rejects an ID token the pool did not sign, and one that omits token_use", async () => {
    const { loginCookie, state } = await startLogin();
    const forged = await finishLogin(loginCookie, state, { signingKey: strangerKey.privateKey });
    assert.equal(forged.status, 401);
    assert.equal(cookieValue(forged, SESSION_COOKIE), undefined);

    const { loginCookie: cookie2, state: state2 } = await startLogin();
    const untyped = await finishLogin(cookie2, state2, {
      claims: (nonce) => {
        const claims = defaultClaims(nonce);
        delete claims.token_use;
        return claims;
      },
    });
    assert.equal(untyped.status, 401);
  });

  it("refetches the key set once for an unknown key id, then verifies", async () => {
    const { loginCookie, state } = await startLogin();
    const jwksFetches = { count: 0 };
    // Prime the cache with the pool keys, then present a token under a key id
    // the cached set does not know: one refetch, then rejection rather than a
    // retry loop, because the pool still does not publish that id.
    const primed = await finishLogin(loginCookie, state, { jwksFetches });
    assert.equal(primed.status, 302);
    assert.equal(jwksFetches.count, 1);
    const { loginCookie: cookie2, state: state2 } = await startLogin();
    const rotated = await finishLogin(cookie2, state2, { jwksFetches, kid: "unknown" });
    assert.equal(rotated.status, 401);
    assert.equal(jwksFetches.count, 2);
  });

  it("rejects when the token endpoint refuses the code", async () => {
    const { loginCookie, state } = await startLogin();
    const response = await finishLogin(loginCookie, state, { tokenStatus: 400 });
    assert.equal(response.status, 401);
  });
});

describe("gateRequest", () => {
  const cognito: AuthGate = { mode: "cognito", config };

  it("lets everything through when the gate is open", () => {
    assert.equal(
      gateRequest(new Request("https://d111.cloudfront.net/ops"), { mode: "open" }),
      null,
    );
  });

  it("fails closed with 503 when misconfigured, except for sign-in and asset paths", () => {
    const gate: AuthGate = { mode: "misconfigured", problems: ["COGNITO_ISSUER is required"] };
    assert.equal(gateRequest(new Request("https://d111.cloudfront.net/ops"), gate)?.status, 503);
    assert.equal(gateRequest(new Request("https://d111.cloudfront.net/login"), gate), null);
    assert.equal(gateRequest(new Request("https://d111.cloudfront.net/assets/a.js"), gate), null);
  });

  it("redirects page requests to sign-in and returns 401 for API calls", () => {
    const page = gateRequest(
      new Request("https://d111.cloudfront.net/ops?event=friday", {
        headers: { accept: "text/html,application/xhtml+xml" },
      }),
      cognito,
      NOW,
    );
    assert.equal(page?.status, 302);
    assert.equal(page?.headers.get("location"), "/login?next=%2Fops%3Fevent%3Dfriday");

    const api = gateRequest(
      new Request("https://d111.cloudfront.net/api/workshop/ping", {
        method: "POST",
        headers: { accept: "application/json" },
      }),
      cognito,
      NOW,
    );
    assert.equal(api?.status, 401);
    assert.equal(api?.headers.get("cache-control"), "no-store");

    const serverFn = gateRequest(
      new Request("https://d111.cloudfront.net/_serverFn/abc", { method: "POST" }),
      cognito,
      NOW,
    );
    assert.equal(serverFn?.status, 401);
  });

  it("leaves sign-in, sign-out, callback, and static asset paths open", () => {
    for (const path of [
      "/login",
      LOGOUT_PATH,
      CALLBACK_PATH,
      "/favicon.svg",
      "/og.jpg",
      "/maplibre-gl-worker.mjs",
      "/_build/x.js",
      "/assets/app-abc.css",
      "/pwa/m",
      "/brand/mark.svg",
      "/food/tacos.jpg",
      "/map/fonts/Noto%20Sans%20Regular/0-255.pbf",
      "/people/a.jpg",
    ]) {
      assert.equal(
        gateRequest(new Request(`https://d111.cloudfront.net${path}`), cognito, NOW),
        null,
        path,
      );
    }
  });

  it("does not mistake a gated page or relay path for an asset because of its suffix", () => {
    for (const path of [
      "/ops/anything.json",
      "/ops/friday.html",
      "/dish/123.html",
      "/api/workshop/agenteats/workshop/scenarios.json",
      "/api/workshop/ping.js",
      "/_serverFn/abc.json",
    ]) {
      const denied = gateRequest(new Request(`https://d111.cloudfront.net${path}`), cognito, NOW);
      assert.notEqual(denied, null, path);
      assert.equal(denied?.status, 401, path);
    }
  });

  it("admits a valid session and rejects an expired one", async () => {
    const { loginCookie, state } = await startLogin();
    const login = await finishLogin(loginCookie, state);
    const session = cookieValue(login, SESSION_COOKIE);
    const request = new Request("https://d111.cloudfront.net/ops", {
      headers: { cookie: `${SESSION_COOKIE}=${session}`, accept: "text/html" },
    });
    assert.equal(gateRequest(request, cognito, NOW), null);
    assert.equal(gateRequest(request, cognito, NOW + 13 * 60 * 60 * 1000)?.status, 302);
    assert.equal(participantSubject(request, { mode: "open" }), null);
  });
});

describe("endSession", () => {
  beforeEach(resetDiscoveryCache);

  it("clears the session and ends the hosted Cognito session", async () => {
    const response = await endSession(config, { fetchImpl: fakeFetch({}), now: () => NOW });
    assert.equal(response.status, 302);
    const location = new URL(response.headers.get("location") ?? "");
    assert.equal(`${location.origin}${location.pathname}`, LOGOUT);
    assert.equal(location.searchParams.get("client_id"), "client-123");
    assert.equal(location.searchParams.get("logout_uri"), "https://d111.cloudfront.net/");
    for (const name of [SESSION_COOKIE, LOGIN_COOKIE]) {
      assert.match(cookieAttributes(response, name), /Max-Age=0/);
      assert.match(cookieAttributes(response, name), /HttpOnly; Secure; SameSite=Lax/);
    }
  });

  it("signs out locally when the issuer publishes no end-session endpoint or is unreachable", async () => {
    const local = await endSession(config, {
      fetchImpl: fakeFetch({ endSession: false }),
      now: () => NOW,
    });
    assert.equal(local.status, 302);
    assert.equal(local.headers.get("location"), "/");
    assert.match(cookieAttributes(local, SESSION_COOKIE), /Max-Age=0/);

    resetDiscoveryCache();
    const offline = await endSession(config, {
      fetchImpl: fakeFetch({ discoveryStatus: 503 }),
      now: () => NOW,
    });
    assert.equal(offline.status, 302);
    assert.equal(offline.headers.get("location"), "/");
    assert.match(cookieAttributes(offline, SESSION_COOKIE), /Max-Age=0/);
  });

  it("is 404 when sign-in is not enabled and 503 when misconfigured", async () => {
    const request = new Request(`${config.publicOrigin}/logout`, {
      method: "POST",
      headers: { origin: config.publicOrigin },
    });
    assert.equal((await handleLogoutRequest(request, { mode: "open" })).status, 404);
    const broken = await handleLogoutRequest(request, {
      mode: "misconfigured",
      problems: ["x"],
    });
    assert.equal(broken.status, 503);
  });

  it("rejects a cross-site sign-out request", async () => {
    const response = await handleLogoutRequest(
      new Request(`${config.publicOrigin}/logout`, {
        method: "POST",
        headers: { origin: "https://attacker.example" },
      }),
      { mode: "cognito", config },
    );
    assert.equal(response.status, 403);
  });

  it("a session that was signed out no longer admits the request", async () => {
    const { loginCookie, state } = await startLogin();
    const login = await finishLogin(loginCookie, state);
    const session = cookieValue(login, SESSION_COOKIE);
    assert.ok(session);
    const request = new Request("https://d111.cloudfront.net/ops", {
      headers: { cookie: `${SESSION_COOKIE}=${session}`, accept: "text/html" },
    });
    assert.equal(gateRequest(request, { mode: "cognito", config }, NOW), null);
    const cleared = new Request("https://d111.cloudfront.net/ops", {
      headers: { cookie: `${SESSION_COOKIE}=`, accept: "text/html" },
    });
    assert.equal(gateRequest(cleared, { mode: "cognito", config }, NOW)?.status, 302);
    assert.equal(readSession(cleared, config, NOW), null);
  });
});

describe("Cognito credentials for AgentCore", () => {
  beforeEach(resetDiscoveryCache);
  it("requires Cognito when a runtime is configured", () => {
    assert.equal(
      readAuthGate({ WORKSHOP_AGENTCORE_RUNTIME_ARN: "configured" }).mode,
      "misconfigured",
    );
  });
  it("retains encrypted tokens, refreshes once for concurrent calls, and removes them at logout", async (t) => {
    const directory = await mkdtemp(join(tmpdir(), "agenteats-oauth-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const tokenStore = new CognitoTokenStore(
      config.secret,
      config.issuer,
      config.clientId,
      directory,
    );
    const agentConfig = { ...config, agentCore: true };
    const gate: AuthGate = { mode: "cognito", config: agentConfig };
    const { loginCookie, state } = await startLogin("/lab");
    const calls: TokenCall[] = [];
    const revocations: TokenCall[] = [];
    const fetchImpl = fakeFetch({ claims: () => defaultClaims(state.n), calls, revocations });
    const deps = { fetchImpl, now: () => NOW, tokenStore };
    const response = await completeLogin(
      new Request(`https://d111.cloudfront.net${CALLBACK_PATH}?code=abc&state=${state.s}`, {
        headers: { cookie: `${LOGIN_COOKIE}=${loginCookie}` },
      }),
      agentConfig,
      deps,
    );
    assert.equal(response.status, 302);
    const session = cookieValue(response, SESSION_COOKIE)!;
    const claims = JSON.parse(Buffer.from(session.split(".")[0], "base64url").toString());
    assert.deepEqual(Object.keys(claims).sort(), ["exp", "iat", "sid", "sub", "u"]);
    const authed = new Request(
      "https://d111.cloudfront.net/api/workshop/agenteats/agent/comparisons",
      {
        headers: { cookie: `${SESSION_COOKIE}=${session}` },
      },
    );
    const token = await agentAccessToken(authed, gate, deps);
    assert.ok(token);
    const files = await readdir(directory);
    assert.equal(files.length, 1);
    const encrypted = await readFile(join(directory, files[0]));
    assert.equal(encrypted.includes(Buffer.from(token)), false);
    assert.equal(encrypted.includes(Buffer.from("retained-refresh-token")), false);
    const wrongSubject = signPayload({ ...claims, sub: "another-participant" }, config.secret);
    assert.equal(
      await agentAccessToken(
        new Request(authed.url, { headers: { cookie: `${SESSION_COOKIE}=${wrongSubject}` } }),
        gate,
        deps,
      ),
      null,
    );
    const refreshedDeps = {
      ...deps,
      now: () => NOW + 3_550_000,
      fetchImpl: fakeFetch({
        claims: () => ({ ...defaultClaims(state.n), exp: Math.floor(NOW / 1000) + 7200 }),
        calls,
      }),
    };
    const renewed = await Promise.all([
      agentAccessToken(authed, gate, refreshedDeps),
      agentAccessToken(authed, gate, refreshedDeps),
    ]);
    assert.ok(renewed[0]);
    assert.equal(renewed[0], renewed[1]);
    assert.notEqual(renewed[0], token);
    assert.equal(calls.filter((call) => call.body.get("grant_type") === "refresh_token").length, 1);
    await endSession(agentConfig, deps, authed);
    assert.equal(revocations.length, 1);
    assert.equal(revocations[0].body.get("token"), "retained-refresh-token");
    assert.equal(
      revocations[0].authorization,
      `Basic ${Buffer.from(`${config.clientId}:${config.clientSecret}`).toString("base64")}`,
    );
    assert.equal(await agentAccessToken(authed, gate, deps), null);
    assert.deepEqual(await readdir(directory), []);
    assert.equal(
      await agentAccessToken(
        new Request(authed.url, { headers: { authorization: `Bearer ${token}` } }),
        gate,
        deps,
      ),
      null,
    );
  });
  it("rejects an access token for a different participant before issuing the session", async (t) => {
    const directory = await mkdtemp(join(tmpdir(), "agenteats-oauth-reject-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const tokenStore = new CognitoTokenStore(
      config.secret,
      config.issuer,
      config.clientId,
      directory,
    );
    const { loginCookie, state } = await startLogin("/lab");
    const response = await completeLogin(
      new Request(`https://d111.cloudfront.net${CALLBACK_PATH}?code=abc&state=${state.s}`, {
        headers: { cookie: `${LOGIN_COOKIE}=${loginCookie}` },
      }),
      { ...config, agentCore: true },
      {
        tokenStore,
        now: () => NOW,
        fetchImpl: fakeFetch({
          claims: () => defaultClaims(state.n),
          accessClaims: {
            iss: ISSUER,
            client_id: config.clientId,
            sub: "another-user",
            token_use: "access",
            exp: Math.floor(NOW / 1000) + 3600,
          },
        }),
      },
    );
    assert.equal(response.status, 401);
    assert.equal(cookieValue(response, SESSION_COOKIE), undefined);
    assert.deepEqual(await readdir(directory), []);
  });

  it("keeps the session through a passing provider fault, and ends it on a refusal", async (t) => {
    const directory = await mkdtemp(join(tmpdir(), "agenteats-oauth-fault-"));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const tokenStore = new CognitoTokenStore(
      config.secret,
      config.issuer,
      config.clientId,
      directory,
    );
    const agentConfig = { ...config, agentCore: true };
    const gate: AuthGate = { mode: "cognito", config: agentConfig };
    const { loginCookie, state } = await startLogin("/lab");
    const claims = () => ({ ...defaultClaims(state.n), exp: Math.floor(NOW / 1000) + 7200 });
    const response = await completeLogin(
      new Request(`https://d111.cloudfront.net${CALLBACK_PATH}?code=abc&state=${state.s}`, {
        headers: { cookie: `${LOGIN_COOKIE}=${loginCookie}` },
      }),
      agentConfig,
      {
        fetchImpl: fakeFetch({ claims: () => defaultClaims(state.n) }),
        now: () => NOW,
        tokenStore,
      },
    );
    const authed = new Request("https://d111.cloudfront.net/api/workshop/ping", {
      headers: { cookie: `${SESSION_COOKIE}=${cookieValue(response, SESSION_COOKIE)}` },
    });
    const later = (options: Parameters<typeof fakeFetch>[0]) => ({
      fetchImpl: fakeFetch({ claims, ...options }),
      now: () => NOW + 3_550_000,
      tokenStore,
    });
    for (const fault of [{ jwksStatus: 503 }, { tokenStatus: 500 }, { tokenStatus: 429 }]) {
      await assert.rejects(
        agentAccessToken(authed, gate, later(fault)),
        /unavailable/,
        JSON.stringify(fault),
      );
      assert.equal((await readdir(directory)).length, 1, "the session is kept");
    }
    assert.equal(await agentAccessToken(authed, gate, later({ tokenStatus: 400 })), null);
    assert.deepEqual(await readdir(directory), [], "a refused refresh ends the session");
  });
});
