import { createHash, createHmac, randomBytes, randomUUID, timingSafeEqual } from "node:crypto";
import { createLocalJWKSet, errors as joseErrors, jwtVerify, type JSONWebKeySet } from "jose";
import { CognitoTokenStore } from "./cognito-token-store.server.ts";

/**
 * Hosted participant sign-in for the Workshop Studio deployment.
 *
 * The Code Editor host runs this app behind nginx and CloudFront with one Cognito
 * user per participant account. The flow is a plain OpenID Connect authorization
 * code exchange with PKCE, and the resulting session is an HMAC-signed cookie, so
 * nothing here needs a database and a restart of the app never signs anyone out.
 *
 * The ID token arrives straight from Cognito's token endpoint over TLS with the
 * client secret, so its issuer is already authenticated by that channel (OpenID
 * Connect Core 3.1.3.7.6). Its signature is verified anyway against the pool's
 * published keys, so the session never rests on the transport alone, and the
 * claims are checked for issuer, audience, expiry, and the nonce this app minted.
 */

export const SESSION_COOKIE = "__Host-agenteats-session";
export const LOGIN_COOKIE = "__Host-agenteats-login";
export const LOGIN_PATH = "/login";
export const LOGOUT_PATH = "/logout";
export const CALLBACK_PATH = "/api/auth/callback/cognito";

const SESSION_MAX_AGE_SECONDS = 12 * 60 * 60;
const LOGIN_MAX_AGE_SECONDS = 10 * 60;
const MIN_SECRET_LENGTH = 32;
const MAX_RETURN_PATH_LENGTH = 2048;
const UPSTREAM_TIMEOUT_MS = 15_000;
const MAX_UPSTREAM_BYTES = 1_048_576;
const KEY_SET_MAX_AGE_MS = 5 * 60 * 1000;
const ID_TOKEN_ALGORITHMS = ["RS256"];

export type CognitoConfig = {
  issuer: string;
  clientId: string;
  clientSecret: string;
  publicOrigin: string;
  secret: string;
  agentCore?: boolean;
  /** The workshop's one sign-in name, filled into Cognito's Username field (`login_hint`). */
  loginHint?: string;
};

export type AuthGate =
  | { mode: "open" }
  | { mode: "misconfigured"; problems: string[] }
  | { mode: "cognito"; config: CognitoConfig };

export type ParticipantSession = { sub: string; username: string };

export type CognitoEndpoints = {
  authorizationEndpoint: string;
  tokenEndpoint: string;
  jwksUri: string;
  /** Cognito publishes one; another issuer may not, in which case sign-out is local only. */
  endSessionEndpoint: string | null;
};

export type CognitoDependencies = {
  fetchImpl: typeof fetch;
  now: () => number;
  tokenStore?: CognitoTokenStore;
};

type Env = Record<string, string | undefined>;

const COGNITO_VARIABLES = ["COGNITO_ISSUER", "COGNITO_CLIENT_ID", "COGNITO_CLIENT_SECRET"] as const;
/** A Cognito username this app will prefill: letters, digits and . _ @ + -, as the pool issues. */
const LOGIN_HINT = /^[A-Za-z0-9._@+-]{1,128}$/;

function truthy(value: string | undefined): boolean {
  return /^(1|true|yes)$/i.test(value?.trim() ?? "");
}

function httpsOrigin(value: string, name: string, problems: string[]): string | null {
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    problems.push(`${name} must be an absolute URL`);
    return null;
  }
  const loopback = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  if (url.protocol !== "https:" && !(url.protocol === "http:" && loopback)) {
    problems.push(`${name} must use https (http is allowed only for localhost)`);
    return null;
  }
  return url.origin;
}

/**
 * Decide how requests are gated from the environment.
 *
 * - No `WORKSHOP_AUTH_REQUIRED` and no `COGNITO_*` values: the app is open, which
 *   is the local developer setup.
 * - Any sign-in intent with an incomplete or invalid configuration: fail closed
 *   and report the problems, so a half-configured host never serves the lab
 *   anonymously.
 */
export function readAuthGate(env: Env = process.env): AuthGate {
  const required =
    truthy(env.WORKSHOP_AUTH_REQUIRED) || Boolean(env.WORKSHOP_AGENTCORE_RUNTIME_ARN?.trim());
  const cognitoPresent = COGNITO_VARIABLES.some((name) => Boolean(env[name]?.trim()));
  if (!required && !cognitoPresent) return { mode: "open" };

  const problems: string[] = [];
  const issuerRaw = env.COGNITO_ISSUER?.trim() ?? "";
  const clientId = env.COGNITO_CLIENT_ID?.trim() ?? "";
  const clientSecret = env.COGNITO_CLIENT_SECRET?.trim() ?? "";
  const publicUrl = env.AGENTEATS_PUBLIC_URL?.trim() ?? "";
  const secret = env.AGENTEATS_AUTH_SECRET?.trim() ?? "";
  const loginHint = env.AGENTEATS_SIGN_IN_USERNAME?.trim() ?? "";

  let issuer: string | null = null;
  if (!issuerRaw) problems.push("COGNITO_ISSUER is required");
  else {
    const origin = httpsOrigin(issuerRaw, "COGNITO_ISSUER", problems);
    if (origin) issuer = issuerRaw.replace(/\/+$/, "");
  }
  if (!clientId) problems.push("COGNITO_CLIENT_ID is required");
  if (!clientSecret) problems.push("COGNITO_CLIENT_SECRET is required");
  let publicOrigin: string | null = null;
  if (!publicUrl) problems.push("AGENTEATS_PUBLIC_URL is required");
  else publicOrigin = httpsOrigin(publicUrl, "AGENTEATS_PUBLIC_URL", problems);
  if (secret.length < MIN_SECRET_LENGTH) {
    problems.push(`AGENTEATS_AUTH_SECRET must be at least ${MIN_SECRET_LENGTH} characters`);
  }

  if (problems.length > 0 || !issuer || !publicOrigin) return { mode: "misconfigured", problems };
  return {
    mode: "cognito",
    config: {
      issuer,
      clientId,
      clientSecret,
      publicOrigin,
      secret,
      ...(env.WORKSHOP_AGENTCORE_RUNTIME_ARN?.trim() ? { agentCore: true } : {}),
      ...(LOGIN_HINT.test(loginHint) ? { loginHint } : {}),
    },
  };
}

function encode(value: unknown): string {
  return Buffer.from(JSON.stringify(value), "utf8").toString("base64url");
}

function mac(body: string, secret: string): string {
  return createHmac("sha256", secret).update(body).digest("base64url");
}

function constantTimeEqual(a: string, b: string): boolean {
  const left = Buffer.from(a, "utf8");
  const right = Buffer.from(b, "utf8");
  return left.length === right.length && timingSafeEqual(left, right);
}

/** Sign a JSON payload as `<base64url body>.<base64url hmac>`. */
export function signPayload(payload: Record<string, unknown>, secret: string): string {
  const body = encode(payload);
  return `${body}.${mac(body, secret)}`;
}

/** Verify a signed payload; `null` when the signature or shape is wrong or `exp` has passed. */
export function verifyPayload<T extends { exp: number }>(
  token: string | undefined,
  secret: string,
  now: number,
): T | null {
  if (!token) return null;
  const separator = token.indexOf(".");
  if (separator <= 0) return null;
  const body = token.slice(0, separator);
  const signature = token.slice(separator + 1);
  if (!constantTimeEqual(signature, mac(body, secret))) return null;
  let parsed: unknown;
  try {
    parsed = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
  } catch {
    return null;
  }
  if (!parsed || typeof parsed !== "object") return null;
  const exp = (parsed as { exp?: unknown }).exp;
  if (typeof exp !== "number" || exp <= now) return null;
  return parsed as T;
}

function parseCookies(header: string | null): Map<string, string> {
  const cookies = new Map<string, string>();
  if (!header) return cookies;
  for (const part of header.split(";")) {
    const index = part.indexOf("=");
    if (index <= 0) continue;
    const name = part.slice(0, index).trim();
    if (!cookies.has(name)) cookies.set(name, part.slice(index + 1).trim());
  }
  return cookies;
}

function cookieHeader(name: string, value: string, maxAgeSeconds: number): string {
  return `${name}=${value}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=${maxAgeSeconds}`;
}

function clearCookieHeader(name: string): string {
  return cookieHeader(name, "", 0);
}

/** Only same-site absolute paths may be used as a post-login destination. */
export function safeReturnPath(candidate: string | null, publicOrigin: string): string {
  if (!candidate || candidate.length > MAX_RETURN_PATH_LENGTH) return "/";
  if (!candidate.startsWith("/") || candidate.startsWith("//") || candidate.startsWith("/\\")) {
    return "/";
  }
  let resolved: URL;
  try {
    resolved = new URL(candidate, publicOrigin);
  } catch {
    return "/";
  }
  if (resolved.origin !== publicOrigin) return "/";
  return `${resolved.pathname}${resolved.search}`;
}

const discovered = new Map<string, Promise<CognitoEndpoints>>();
const keySets = new Map<string, { fetchedAt: number; keys: JSONWebKeySet }>();

/**
 * A discovered endpoint must be https, with the same loopback exception the
 * issuer itself gets: a local provider under test can only publish http
 * endpoints, and refusing them made an http://localhost issuer unusable.
 */
function httpsEndpoint(value: unknown, name: string): string {
  if (typeof value !== "string") throw new Error(`OpenID discovery document lacks ${name}`);
  const url = new URL(value);
  const loopback = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  if (url.protocol !== "https:" && !(url.protocol === "http:" && loopback)) {
    throw new Error("OpenID discovery returned a non-https endpoint");
  }
  return value;
}

async function fetchWithTimeout(
  fetchImpl: typeof fetch,
  input: string,
  init: RequestInit,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), UPSTREAM_TIMEOUT_MS);
  try {
    const response = await fetchImpl(input, { ...init, signal: controller.signal });
    if (!response.body) return response;
    // Fetch resolves at headers. Buffer the bounded body before clearing the deadline,
    // so discovery, key reads and token exchanges cannot stall sign-in indefinitely.
    const reader = response.body.getReader();
    const chunks: Uint8Array[] = [];
    let size = 0;
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > MAX_UPSTREAM_BYTES) {
          controller.abort();
          void reader.cancel().catch(() => undefined);
          throw new Error("Cognito response exceeds the 1 MiB limit");
        }
        chunks.push(value);
      }
    } finally {
      reader.releaseLock();
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) {
      bytes.set(chunk, offset);
      offset += chunk.byteLength;
    }
    return new Response(bytes, { status: response.status, headers: response.headers });
  } finally {
    clearTimeout(timer);
  }
}

/** Resolve and cache the issuer's authorization and token endpoints. */
export function discoverEndpoints(
  issuer: string,
  fetchImpl: typeof fetch,
): Promise<CognitoEndpoints> {
  const cached = discovered.get(issuer);
  if (cached) return cached;
  const pending = (async () => {
    const response = await fetchWithTimeout(
      fetchImpl,
      `${issuer}/.well-known/openid-configuration`,
      { headers: { accept: "application/json" }, cache: "no-store" },
    );
    if (!response.ok) throw new Error(`OpenID discovery failed with HTTP ${response.status}`);
    const document = (await response.json()) as Record<string, unknown>;
    return {
      authorizationEndpoint: httpsEndpoint(
        document.authorization_endpoint,
        "authorization_endpoint",
      ),
      tokenEndpoint: httpsEndpoint(document.token_endpoint, "token_endpoint"),
      jwksUri: httpsEndpoint(document.jwks_uri, "jwks_uri"),
      endSessionEndpoint:
        typeof document.end_session_endpoint === "string"
          ? httpsEndpoint(document.end_session_endpoint, "end_session_endpoint")
          : null,
    };
  })().catch((error: unknown) => {
    discovered.delete(issuer);
    throw error;
  });
  discovered.set(issuer, pending);
  return pending;
}

/** Test seam: forget cached discovery documents and key sets. */
export function resetDiscoveryCache(): void {
  discovered.clear();
  keySets.clear();
}

/** The issuer's signing keys, cached briefly; `force` refetches after an unknown key id. */
async function fetchKeySet(
  jwksUri: string,
  deps: CognitoDependencies,
  force = false,
): Promise<JSONWebKeySet> {
  const cached = keySets.get(jwksUri);
  if (cached && !force && deps.now() - cached.fetchedAt < KEY_SET_MAX_AGE_MS) return cached.keys;
  const response = await fetchWithTimeout(deps.fetchImpl, jwksUri, {
    headers: { accept: "application/json" },
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`JWKS fetch failed with HTTP ${response.status}`);
  const keys = (await response.json()) as JSONWebKeySet;
  if (!keys || !Array.isArray(keys.keys)) throw new Error("JWKS document has no keys");
  keySets.set(jwksUri, { fetchedAt: deps.now(), keys });
  return keys;
}

/**
 * Verify the ID token's signature, issuer, audience, and expiry against the
 * pool's published keys. A key id the cached set does not know triggers one
 * refetch, which is how a rotated pool key is picked up without a restart.
 */
const KEYS_UNAVAILABLE = "signing keys unavailable";

async function verifyIdTokenSignature(
  token: unknown,
  endpoints: CognitoEndpoints,
  config: CognitoConfig,
  deps: CognitoDependencies,
  kind: "id" | "access" = "id",
): Promise<Record<string, unknown> | string> {
  if (typeof token !== "string" || !token) return `${kind}_token missing`;
  const options = {
    issuer: config.issuer,
    ...(kind === "id" ? { audience: config.clientId } : {}),
    requiredClaims: ["exp", "sub"],
    algorithms: ID_TOKEN_ALGORITHMS,
    currentDate: new Date(deps.now()),
  };
  for (const force of [false, true]) {
    let keys: JSONWebKeySet;
    try {
      keys = await fetchKeySet(endpoints.jwksUri, deps, force);
    } catch (error) {
      console.error("[auth] Cognito key set fetch failed:", error);
      return KEYS_UNAVAILABLE;
    }
    try {
      const { payload } = await jwtVerify(token, createLocalJWKSet(keys), options);
      return payload as Record<string, unknown>;
    } catch (error) {
      if (error instanceof joseErrors.JWKSNoMatchingKey && !force) continue;
      if (error instanceof joseErrors.JWTExpired) return "token expired";
      if (error instanceof joseErrors.JWTClaimValidationFailed) {
        return error.claim === "iss" ? "issuer mismatch" : `${error.claim} mismatch`;
      }
      return "signature not verified";
    }
  }
  return "signature not verified";
}

type LoginState = { s: string; n: string; v: string; r: string; exp: number };
type SessionClaims = { sub: string; u: string; iat: number; exp: number; sid?: string };

function oauthStore(config: CognitoConfig, deps: CognitoDependencies) {
  return deps.tokenStore ?? new CognitoTokenStore(config.secret, config.issuer, config.clientId);
}

/** When the access token expires, or null for a token this participant may not use.
 *
 * Throws when the signing keys cannot be read: nothing was learned about the token, so a passing
 * provider fault must not read as a refused one. */
async function accessTokenExpiry(
  token: unknown,
  sub: string,
  endpoints: CognitoEndpoints,
  config: CognitoConfig,
  deps: CognitoDependencies,
): Promise<number | null> {
  const claims = await verifyIdTokenSignature(token, endpoints, config, deps, "access");
  if (claims === KEYS_UNAVAILABLE) throw new Error(`Cognito ${KEYS_UNAVAILABLE}`);
  if (
    typeof claims === "string" ||
    claims.token_use !== "access" ||
    claims.client_id !== config.clientId ||
    claims.sub !== sub ||
    typeof claims.exp !== "number"
  )
    return null;
  return claims.exp;
}

function textResponse(status: number, message: string, headers: Record<string, string> = {}) {
  return new Response(`${message}\n`, {
    status,
    headers: {
      "content-type": "text/plain; charset=utf-8",
      "cache-control": "no-store",
      ...headers,
    },
  });
}

function redirect(location: string, cookies: string[]): Response {
  const headers = new Headers({ location, "cache-control": "no-store" });
  for (const cookie of cookies) headers.append("set-cookie", cookie);
  return new Response(null, { status: 302, headers });
}

/** Start the authorization code flow: mint state, nonce, and PKCE, then send the browser to Cognito. */
export async function beginLogin(
  request: Request,
  config: CognitoConfig,
  deps: CognitoDependencies,
): Promise<Response> {
  const requestUrl = new URL(request.url);
  const returnTo = safeReturnPath(requestUrl.searchParams.get("next"), config.publicOrigin);
  let endpoints: CognitoEndpoints;
  try {
    endpoints = await discoverEndpoints(config.issuer, deps.fetchImpl);
  } catch (error) {
    console.error("[auth] Cognito discovery failed:", error);
    return textResponse(503, "Sign-in is temporarily unavailable. Try again in a moment.");
  }

  const state = randomBytes(32).toString("base64url");
  const nonce = randomBytes(32).toString("base64url");
  const verifier = randomBytes(32).toString("base64url");
  const challenge = createHash("sha256").update(verifier).digest("base64url");
  const nowSeconds = Math.floor(deps.now() / 1000);
  const loginState: LoginState = {
    s: state,
    n: nonce,
    v: verifier,
    r: returnTo,
    exp: nowSeconds + LOGIN_MAX_AGE_SECONDS,
  };

  const authorize = new URL(endpoints.authorizationEndpoint);
  authorize.searchParams.set("response_type", "code");
  authorize.searchParams.set("client_id", config.clientId);
  authorize.searchParams.set("redirect_uri", `${config.publicOrigin}${CALLBACK_PATH}`);
  authorize.searchParams.set("scope", "openid profile");
  authorize.searchParams.set("state", state);
  authorize.searchParams.set("nonce", nonce);
  authorize.searchParams.set("code_challenge", challenge);
  authorize.searchParams.set("code_challenge_method", "S256");
  // Managed login fills Username with the hint, so a participant only pastes the password.
  if (config.loginHint) authorize.searchParams.set("login_hint", config.loginHint);

  return redirect(authorize.toString(), [
    cookieHeader(LOGIN_COOKIE, signPayload(loginState, config.secret), LOGIN_MAX_AGE_SECONDS),
  ]);
}

function validateIdToken(
  claims: Record<string, unknown>,
  config: CognitoConfig,
  expectedNonce: string,
  nowSeconds: number,
): ParticipantSession | string {
  if (claims.iss !== config.issuer) return "issuer mismatch";
  const audience = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  if (!audience.includes(config.clientId)) return "audience mismatch";
  if (typeof claims.exp !== "number" || claims.exp <= nowSeconds) return "token expired";
  if (claims.token_use !== "id") return "not an id token";
  if (typeof claims.nonce !== "string" || !constantTimeEqual(claims.nonce, expectedNonce)) {
    return "nonce mismatch";
  }
  if (typeof claims.sub !== "string" || !claims.sub) return "missing subject";
  const username = claims["cognito:username"] ?? claims.username ?? claims.sub;
  return { sub: claims.sub, username: typeof username === "string" ? username : claims.sub };
}

/** Finish the code flow: validate state, exchange the code, check the ID token, set the session. */
export async function completeLogin(
  request: Request,
  config: CognitoConfig,
  deps: CognitoDependencies,
): Promise<Response> {
  const requestUrl = new URL(request.url);
  const clearLogin = clearCookieHeader(LOGIN_COOKIE);
  const reject = (status: number, reason: string, message: string) => {
    console.warn(`[auth] Cognito callback rejected: ${reason}`);
    return textResponse(status, message, { "set-cookie": clearLogin });
  };

  const nowSeconds = Math.floor(deps.now() / 1000);
  const cookies = parseCookies(request.headers.get("cookie"));
  const login = verifyPayload<LoginState>(cookies.get(LOGIN_COOKIE), config.secret, nowSeconds);
  if (!login) {
    return reject(400, "missing or expired login state", "Sign-in expired. Open the app again.");
  }
  const providerError = requestUrl.searchParams.get("error");
  if (providerError) {
    return reject(400, `provider error ${providerError}`, "Cognito did not complete the sign-in.");
  }
  const code = requestUrl.searchParams.get("code");
  const state = requestUrl.searchParams.get("state");
  if (!code || !state || !constantTimeEqual(state, login.s)) {
    return reject(400, "state mismatch", "Sign-in state did not match. Open the app again.");
  }

  let endpoints: CognitoEndpoints;
  try {
    endpoints = await discoverEndpoints(config.issuer, deps.fetchImpl);
  } catch (error) {
    console.error("[auth] Cognito discovery failed:", error);
    return textResponse(503, "Sign-in is temporarily unavailable. Try again in a moment.");
  }

  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: config.clientId,
    code,
    redirect_uri: `${config.publicOrigin}${CALLBACK_PATH}`,
    code_verifier: login.v,
  });
  const basic = Buffer.from(`${config.clientId}:${config.clientSecret}`, "utf8").toString("base64");
  let tokenResponse: Response;
  try {
    tokenResponse = await fetchWithTimeout(deps.fetchImpl, endpoints.tokenEndpoint, {
      method: "POST",
      headers: {
        authorization: `Basic ${basic}`,
        "content-type": "application/x-www-form-urlencoded",
        accept: "application/json",
      },
      body: body.toString(),
      cache: "no-store",
    });
  } catch (error) {
    console.error("[auth] Cognito token request failed:", error);
    return textResponse(503, "Sign-in is temporarily unavailable. Try again in a moment.");
  }
  if (!tokenResponse.ok) {
    return reject(
      401,
      `token endpoint HTTP ${tokenResponse.status}`,
      "Cognito rejected the sign-in code. Open the app again.",
    );
  }
  let tokens: Record<string, unknown>;
  try {
    tokens = (await tokenResponse.json()) as Record<string, unknown>;
  } catch {
    return reject(502, "token response was not JSON", "Cognito returned an unreadable response.");
  }
  const claims = await verifyIdTokenSignature(tokens.id_token, endpoints, config, deps);
  if (typeof claims === "string") {
    return reject(401, claims, "Cognito returned a token this app cannot accept.");
  }
  const validated = validateIdToken(claims, config, login.n, nowSeconds);
  if (typeof validated === "string") {
    return reject(401, validated, "Cognito returned a token this app cannot accept.");
  }

  const session: SessionClaims = {
    sub: validated.sub,
    u: validated.username,
    iat: nowSeconds,
    exp: nowSeconds + SESSION_MAX_AGE_SECONDS,
  };
  if (config.agentCore) {
    let expiry: number | null;
    try {
      expiry = await accessTokenExpiry(tokens.access_token, validated.sub, endpoints, config, deps);
    } catch {
      return reject(
        503,
        KEYS_UNAVAILABLE,
        "Sign-in is temporarily unavailable. Try again in a moment.",
      );
    }
    if (
      !expiry ||
      typeof tokens.access_token !== "string" ||
      typeof tokens.refresh_token !== "string" ||
      !tokens.refresh_token
    )
      return reject(
        401,
        "invalid OAuth credentials",
        "Cognito did not authorize agent access. Sign in again.",
      );
    session.sid = randomUUID();
    try {
      await oauthStore(config, deps).put(session.sid, {
        sub: validated.sub,
        accessToken: tokens.access_token,
        accessExpiresAt: expiry,
        refreshToken: tokens.refresh_token,
        expiresAt: session.exp,
      });
    } catch {
      return reject(
        503,
        "OAuth session storage unavailable",
        "Sign-in is temporarily unavailable. Try again in a moment.",
      );
    }
  }
  return redirect(login.r, [
    cookieHeader(SESSION_COOKIE, signPayload(session, config.secret), SESSION_MAX_AGE_SECONDS),
    clearLogin,
  ]);
}

/** The signed-in participant for a request, or `null`. */
export function readSession(
  request: Request,
  config: CognitoConfig,
  now: number = Date.now(),
): ParticipantSession | null {
  const cookies = parseCookies(request.headers.get("cookie"));
  const claims = verifyPayload<SessionClaims>(
    cookies.get(SESSION_COOKIE),
    config.secret,
    Math.floor(now / 1000),
  );
  if (!claims || typeof claims.sub !== "string" || typeof claims.u !== "string") return null;
  return { sub: claims.sub, username: claims.u };
}

const ALWAYS_OPEN_PATHS = new Set([LOGIN_PATH, LOGOUT_PATH, CALLBACK_PATH]);
/**
 * What may be served without a session: the build output, the platform chrome,
 * the public asset directories, and a single top-level file such as the favicon.
 * The file alternative is anchored to one path segment on purpose. Matching any
 * path that merely ended in an extension let `/lab/anything.json` render a
 * gated page to an anonymous visitor.
 */
const STATIC_ASSET_PATH =
  /^\/(assets|_build|pwa|brand|food|map|people)\/|^\/[^/]+\.[a-z0-9]{1,8}$/i;

function wantsHtml(request: Request): boolean {
  if (request.method !== "GET" && request.method !== "HEAD") return false;
  const accept = request.headers.get("accept") ?? "";
  return accept.includes("text/html") || request.headers.get("sec-fetch-dest") === "document";
}

/**
 * Gate one request. Returns `null` to let it through, or the response to send
 * instead. Browsers asking for a page are redirected to sign-in with their
 * destination preserved; API and server-function calls get a 401.
 */
export function gateRequest(request: Request, gate: AuthGate, now: number = Date.now()) {
  if (gate.mode === "open") return null;
  const pathname = new URL(request.url).pathname;
  if (ALWAYS_OPEN_PATHS.has(pathname) || STATIC_ASSET_PATH.test(pathname)) return null;
  if (gate.mode === "misconfigured") {
    console.error("[auth] sign-in required but misconfigured:", gate.problems.join("; "));
    return textResponse(
      503,
      "Sign-in is required for this deployment but is not configured. Contact the facilitator.",
    );
  }
  if (readSession(request, gate.config, now)) return null;
  if (wantsHtml(request)) {
    const url = new URL(request.url);
    const next = safeReturnPath(`${url.pathname}${url.search}`, gate.config.publicOrigin);
    return redirect(`${LOGIN_PATH}?next=${encodeURIComponent(next)}`, []);
  }
  return Response.json(
    { error: "unauthorized" },
    { status: 401, headers: { "cache-control": "no-store", "x-content-type-options": "nosniff" } },
  );
}

/** Stable participant subject for the relay, or `null` when Cognito is not in use. */
export function participantSubject(
  request: Request,
  gate: AuthGate,
  now: number = Date.now(),
): string | null {
  if (gate.mode !== "cognito") return null;
  const session = readSession(request, gate.config, now);
  return session ? `cognito:${session.sub}` : null;
}

export const defaultCognitoDependencies: CognitoDependencies = {
  fetchImpl: fetch,
  now: () => Date.now(),
};

const refreshing = new Map<string, Promise<string | null>>();

/** Delegate refresh only across the trusted server relay for an accepted long-running job. */
export async function agentRefreshToken(
  request: Request,
  gate: AuthGate = readAuthGate(),
  deps: CognitoDependencies = defaultCognitoDependencies,
): Promise<string | null> {
  if (gate.mode !== "cognito" || !gate.config.agentCore) return null;
  const claims = verifyPayload<SessionClaims>(
    parseCookies(request.headers.get("cookie")).get(SESSION_COOKIE),
    gate.config.secret,
    Math.floor(deps.now() / 1000),
  );
  if (!claims?.sid || typeof claims.sub !== "string") return null;
  const retained = await oauthStore(gate.config, deps).get(
    claims.sid,
    claims.sub,
    Math.floor(deps.now() / 1000),
  );
  return retained?.refreshToken ?? null;
}

/** Only server-held, verified OAuth credentials can authorize an agent invocation. */
export async function agentAccessToken(
  request: Request,
  gate: AuthGate = readAuthGate(),
  deps: CognitoDependencies = defaultCognitoDependencies,
): Promise<string | null> {
  if (gate.mode !== "cognito" || !gate.config.agentCore) return null;
  const config = gate.config;
  const claims = verifyPayload<SessionClaims>(
    parseCookies(request.headers.get("cookie")).get(SESSION_COOKIE),
    config.secret,
    Math.floor(deps.now() / 1000),
  );
  if (!claims?.sid || typeof claims.sub !== "string") return null;
  const sid = claims.sid;
  const store = oauthStore(config, deps);
  const retained = await store.get(sid, claims.sub, Math.floor(deps.now() / 1000));
  if (!retained) return null;
  if (retained.accessExpiresAt > Math.floor(deps.now() / 1000) + 60) return retained.accessToken;
  const key = `${config.issuer}:${config.clientId}:${sid}`;
  const pending = refreshing.get(key);
  if (pending) return pending;
  const refresh = (async () => {
    const endpoints = await discoverEndpoints(config.issuer, deps.fetchImpl);
    const response = await fetchWithTimeout(deps.fetchImpl, endpoints.tokenEndpoint, {
      method: "POST",
      cache: "no-store",
      redirect: "error",
      headers: {
        "content-type": "application/x-www-form-urlencoded",
        accept: "application/json",
        authorization: `Basic ${Buffer.from(`${config.clientId}:${config.clientSecret}`).toString("base64")}`,
      },
      body: new URLSearchParams({
        grant_type: "refresh_token",
        client_id: config.clientId,
        refresh_token: retained.refreshToken,
      }).toString(),
    });
    if (!response.ok) {
      // A throttled or failing provider refused nothing: keep the session, and let the relay
      // answer 503 instead of asking the participant to sign in again.
      if (response.status === 429 || response.status >= 500)
        throw new Error(`Cognito token endpoint unavailable (HTTP ${response.status})`);
      if (response.status === 400 || response.status === 401) await store.remove(sid);
      return null;
    }
    const tokens = await response.json();
    const expiry = await accessTokenExpiry(
      tokens.access_token,
      retained.sub,
      endpoints,
      config,
      deps,
    );
    if (!expiry || typeof tokens.access_token !== "string") {
      await store.remove(sid);
      return null;
    }
    // A logout while the provider was refreshing must not resurrect the session.
    if (!(await store.get(sid, retained.sub, Math.floor(deps.now() / 1000)))) return null;
    await store.put(sid, {
      ...retained,
      accessToken: tokens.access_token,
      accessExpiresAt: expiry,
      refreshToken:
        typeof tokens.refresh_token === "string" && tokens.refresh_token
          ? tokens.refresh_token
          : retained.refreshToken,
    });
    return tokens.access_token;
  })();
  refreshing.set(key, refresh);
  try {
    return await refresh;
  } finally {
    refreshing.delete(key);
  }
}

function signInUnavailable(gate: AuthGate): Response {
  if (gate.mode === "misconfigured") {
    console.error("[auth] sign-in required but misconfigured:", gate.problems.join("; "));
    return textResponse(
      503,
      "Sign-in is required for this deployment but is not configured. Contact the facilitator.",
    );
  }
  return textResponse(404, "Sign-in is not enabled for this deployment.");
}

/** Server route entry for `/login`. */
export function handleLoginRequest(
  request: Request,
  gate: AuthGate = readAuthGate(),
  deps: CognitoDependencies = defaultCognitoDependencies,
): Promise<Response> {
  if (gate.mode !== "cognito") return Promise.resolve(signInUnavailable(gate));
  return beginLogin(request, gate.config, deps);
}

/**
 * End the participant session. Clears the signed cookie and, when the issuer
 * publishes an end-session endpoint, sends the browser there so the hosted
 * Cognito session ends too; the app client must list the public origin as an
 * allowed sign-out URL for that redirect to complete.
 */
export async function endSession(
  config: CognitoConfig,
  deps: CognitoDependencies,
  request?: Request,
): Promise<Response> {
  let refreshToRevoke: string | null = null;
  if (request) {
    const claims = verifyPayload<SessionClaims>(
      parseCookies(request.headers.get("cookie")).get(SESSION_COOKIE),
      config.secret,
      Math.floor(deps.now() / 1000),
    );
    if (claims?.sid) {
      await refreshing.get(`${config.issuer}:${config.clientId}:${claims.sid}`)?.catch(() => null);
      refreshToRevoke =
        (await oauthStore(config, deps).get(claims.sid, claims.sub, Math.floor(deps.now() / 1000)))
          ?.refreshToken ?? null;
      await oauthStore(config, deps).remove(claims.sid);
    }
  }
  const cleared = [clearCookieHeader(SESSION_COOKIE), clearCookieHeader(LOGIN_COOKIE)];
  let endpoints: CognitoEndpoints | null = null;
  try {
    endpoints = await discoverEndpoints(config.issuer, deps.fetchImpl);
  } catch (error) {
    console.error("[auth] Cognito discovery failed during sign-out:", error);
  }
  if (refreshToRevoke && endpoints) {
    try {
      const revoke = new URL(endpoints.tokenEndpoint);
      revoke.pathname = "/oauth2/revoke";
      const response = await fetchWithTimeout(deps.fetchImpl, revoke.toString(), {
        method: "POST",
        cache: "no-store",
        redirect: "error",
        headers: {
          "content-type": "application/x-www-form-urlencoded",
          authorization: `Basic ${Buffer.from(`${config.clientId}:${config.clientSecret}`).toString("base64")}`,
        },
        body: new URLSearchParams({
          token: refreshToRevoke,
          client_id: config.clientId,
        }).toString(),
      });
      if (!response.ok) console.warn("[auth] Cognito did not confirm token revocation");
    } catch {
      console.warn("[auth] Cognito token revocation is temporarily unavailable");
    }
  }
  if (!endpoints?.endSessionEndpoint) return redirect("/", cleared);
  const logout = new URL(endpoints.endSessionEndpoint);
  logout.searchParams.set("client_id", config.clientId);
  logout.searchParams.set("logout_uri", `${config.publicOrigin}/`);
  return redirect(logout.toString(), cleared);
}

/** Server route entry for `/logout`. */
export function handleLogoutRequest(
  request: Request,
  gate: AuthGate = readAuthGate(),
  deps: CognitoDependencies = defaultCognitoDependencies,
): Promise<Response> {
  if (gate.mode !== "cognito") return Promise.resolve(signInUnavailable(gate));
  const origin = request.headers.get("origin");
  if (origin !== gate.config.publicOrigin) {
    return Promise.resolve(new Response("Forbidden", { status: 403 }));
  }
  return endSession(gate.config, deps, request);
}

/** Server route entry for the Cognito redirect URI. */
export function handleCallbackRequest(
  request: Request,
  gate: AuthGate = readAuthGate(),
  deps: CognitoDependencies = defaultCognitoDependencies,
): Promise<Response> {
  if (gate.mode !== "cognito") return Promise.resolve(signInUnavailable(gate));
  return completeLogin(request, gate.config, deps);
}
