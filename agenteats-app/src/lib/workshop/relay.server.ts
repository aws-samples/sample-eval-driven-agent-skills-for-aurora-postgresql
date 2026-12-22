import { createHash, randomBytes } from "node:crypto";

import {
  MAX_REQUEST_BYTES,
  NOT_YET_STATUS,
  isRequestId,
  resolveRelayTarget,
  ACTION_REFUSALS,
  ARTIFACT_CONFLICTS,
  actionRefusal,
  busyRefusal,
  sanitizedRelayError,
  workspaceCommand,
  type RelayTarget,
} from "./relay-contract";
import { cardForAction } from "./lab-cards";

export const PARTICIPANT_COOKIE = "__Host-agenteats-participant";

const MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
const UPSTREAM_TIMEOUT_MS = 25_000;
/** A workspace loader's `missing` or `refused` answer is a few hundred bytes. */
const MAX_WORKSPACE_ERROR_BYTES = 1024;
const OPAQUE_ID = /^[A-Za-z0-9_-]{43}$/;

export type RelayCookieOptions = {
  httpOnly: true;
  secure: true;
  sameSite: "lax";
  path: "/";
  maxAge: number;
};

export type WorkshopBackendConfig = {
  baseUrl: string;
  apiKey: string | null;
};

export interface WorkshopRelayDependencies {
  backend: WorkshopBackendConfig | null;
  fetchImpl: typeof fetch;
  upstreamTimeoutMs?: number;
  allowAnonymousParticipant: boolean;
  /** Origin the browser sees behind CloudFront; `null` when the app is reached directly. */
  publicOrigin: string | null;
  authenticatedSubject(): Promise<string | null>;
  /** Obtained from the verified server session, never an incoming request header. */
  agentAccessToken?(): Promise<string | null>;
  agentRefreshToken?(): Promise<string | null>;
  getCookie(name: string): string | undefined;
  setCookie(name: string, value: string, options: RelayCookieOptions): void;
  createOpaqueId(): string;
}

const SESSION_COOKIE_OPTIONS: RelayCookieOptions = {
  httpOnly: true,
  secure: true,
  sameSite: "lax",
  path: "/",
  maxAge: 60 * 60 * 24 * 30,
};

function jsonError(status: number): Response {
  return Response.json(
    { error: sanitizedRelayError(status) },
    {
      status,
      headers: {
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
      },
    },
  );
}

function isLoopback(hostname: string): boolean {
  const normalized = hostname.replace(/^\[|\]$/g, "").toLowerCase();
  return normalized === "localhost" || normalized === "127.0.0.1" || normalized === "::1";
}

export function readWorkshopBackendConfig(
  env: NodeJS.ProcessEnv = process.env,
): WorkshopBackendConfig | null {
  const raw = (env.WORKSHOP_BACKEND_URL ?? "").trim();
  if (!raw) return null;
  try {
    const url = new URL(raw);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) return null;
    if (url.pathname !== "/" || url.search || url.hash) return null;
    if (url.protocol !== "https:" && !isLoopback(url.hostname)) return null;
    const apiKey = env.WORKSHOP_API_KEY?.trim() || null;
    if (!apiKey && !isLoopback(url.hostname)) return null;
    return {
      baseUrl: url.toString().replace(/\/+$/, ""),
      apiKey,
    };
  } catch {
    return null;
  }
}

export function allowAnonymousWorkshopParticipant(env: NodeJS.ProcessEnv = process.env): boolean {
  return /^(1|true|yes)$/i.test(env.WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT?.trim() ?? "");
}

/**
 * Behind CloudFront and nginx the app server sees the EC2 host and plain http,
 * while the browser's `Origin` header names the public https distribution.
 * `AGENTEATS_PUBLIC_URL` tells the relay which public origin to trust as its own.
 */
export function readPublicOrigin(env: NodeJS.ProcessEnv = process.env): string | null {
  const raw = (env.AGENTEATS_PUBLIC_URL ?? "").trim();
  if (!raw) return null;
  try {
    const url = new URL(raw);
    if (!["http:", "https:"].includes(url.protocol)) return null;
    return url.origin;
  } catch {
    return null;
  }
}

export function createOpaqueSessionId(): string {
  return randomBytes(32).toString("base64url");
}

function authenticatedClientId(subject: string): string {
  const direct = `auth:${subject}`;
  if (direct.length <= 256) return direct;
  return `auth-sha256:${createHash("sha256").update(subject).digest("base64url")}`;
}

async function participantClientId(deps: WorkshopRelayDependencies): Promise<string> {
  let subject: string | null = null;
  try {
    subject = await deps.authenticatedSubject();
  } catch {
    subject = null;
  }
  if (subject?.trim()) return authenticatedClientId(subject.trim());

  if (!deps.allowAnonymousParticipant) {
    throw new Error("verified participant identity is unavailable");
  }

  const existing = deps.getCookie(PARTICIPANT_COOKIE);
  if (existing && OPAQUE_ID.test(existing)) return `local:${existing}`;

  const created = deps.createOpaqueId();
  if (!OPAQUE_ID.test(created)) throw new Error("opaque participant id has invalid format");
  deps.setCookie(PARTICIPANT_COOKIE, created, SESSION_COOKIE_OPTIONS);
  return `local:${created}`;
}

async function readJsonBody(request: Request): Promise<string | Response> {
  const contentType = request.headers.get("content-type")?.split(";", 1)[0]?.trim().toLowerCase();
  if (contentType !== "application/json") return jsonError(415);

  const declaredLength = Number(request.headers.get("content-length"));
  if (Number.isFinite(declaredLength) && declaredLength > MAX_REQUEST_BYTES) {
    return jsonError(413);
  }

  const reader = request.body?.getReader();
  if (!reader) return jsonError(400);
  const chunks: Uint8Array[] = [];
  let length = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    length += value.byteLength;
    if (length > MAX_REQUEST_BYTES) {
      await reader.cancel();
      return jsonError(413);
    }
    chunks.push(value);
  }

  const bytes = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }

  try {
    const parsed = JSON.parse(new TextDecoder().decode(bytes)) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return jsonError(400);
    return JSON.stringify(parsed);
  } catch {
    return jsonError(400);
  }
}

function isSameOriginRequest(request: Request, publicOrigin: string | null): boolean {
  // Browsers omit Origin on no-cors subresource requests but still state the
  // fetch site, so a cross-site or same-site request is refused on that header
  // rather than admitted for lacking an Origin. Non-browser clients send neither.
  const site = request.headers.get("sec-fetch-site");
  if (site && site !== "same-origin" && site !== "none") return false;
  const origin = request.headers.get("origin");
  if (!origin) return true;
  return origin === new URL(request.url).origin || origin === publicOrigin;
}

function responseJson(text: string): unknown | null {
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return null;
  }
}

/**
 * Adds the server-held Cognito credentials a target needs to `headers`, from the verified
 * session and never from the browser. Returns the refusal when the request may not proceed.
 * A workspace loader takes the access token alone, and only for a verified Cognito
 * participant: the isolated deployment's anonymous `local:` participant never reads files.
 */
async function addAgentCredentials(
  target: RelayTarget,
  clientId: string,
  headers: Headers,
  deps: WorkshopRelayDependencies,
): Promise<Response | null> {
  if (!target.agentToken && !target.workspace) return null;
  if (target.workspace && !clientId.startsWith("auth:cognito:")) return jsonError(401);
  try {
    const token = await deps.agentAccessToken?.();
    if (!token) return jsonError(401);
    headers.set("x-workshop-agent-token", token);
    if (!target.agentToken) return null;
    const refreshToken = await deps.agentRefreshToken?.();
    if (!refreshToken) return jsonError(401);
    headers.set("x-workshop-agent-refresh-token", refreshToken);
    return null;
  } catch {
    return jsonError(503);
  }
}

function sameAnswer(payload: unknown, expected: Record<string, string | null>): boolean {
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) return false;
  const entries = Object.entries(payload);
  return (
    entries.length === Object.keys(expected).length &&
    entries.every(([key, value]) => expected[key] === value)
  );
}

/** The receipt loader's `missing` answer's current run, when it is one of this lab's runs or
 * none; anything else is not a statement the relay passes on. */
function missingRun(payload: unknown, lab: string): string | null | undefined {
  if (!payload || typeof payload !== "object" || !("current_run_id" in payload)) return undefined;
  const run = payload.current_run_id;
  if (run === null) return null;
  return typeof run === "string" && new RegExp(`^${lab}-\\d{8}T\\d{6}Z-[0-9a-f]{8}$`).test(run)
    ? run
    : undefined;
}

/**
 * A workspace loader's 404 keeps its exact `missing` answer, whose command creates the file,
 * or its `refused` answer, so the app can say which. The receipt's `missing` answer may also
 * name the lab's current run. Anything else is sanitized.
 */
async function workspaceMiss(
  upstream: Response,
  workspace: NonNullable<RelayTarget["workspace"]>,
): Promise<Response> {
  const payload = responseJson(
    (await readBoundedResponse(upstream, MAX_WORKSPACE_ERROR_BYTES)) ?? "",
  );
  const missing: Record<string, string | null> = {
    error: workspace.file === "solution/grader" ? "locked" : "missing",
    command: workspaceCommand(workspace.lab, workspace.file),
  };
  const run = workspace.file === "receipt" ? missingRun(payload, workspace.lab) : undefined;
  if (run !== undefined) missing.current_run_id = run;
  const refused = { error: "refused" };
  const answer = [missing, refused].find((expected) => sameAnswer(payload, expected));
  if (!answer) return jsonError(404);
  if (answer === missing) return notYet(answer);
  return Response.json(answer, {
    status: 404,
    headers: { "cache-control": "no-store", "x-content-type-options": "nosniff" },
  });
}

/** A record that does not exist yet, as `NOT_YET_STATUS` carries it. */
function notYet(answer: unknown): Response {
  return Response.json(answer, {
    status: 200,
    headers: {
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
      [NOT_YET_STATUS]: "404",
    },
  });
}

/** A save's 409 keeps its exact `changed` or `busy` answer, so the app can tell a file that moved
 * from a command that holds the lab's lock. Anything else is sanitized. */
async function artifactConflict(upstream: Response): Promise<Response> {
  const payload = responseJson(
    (await readBoundedResponse(upstream, MAX_WORKSPACE_ERROR_BYTES)) ?? "",
  );
  const answer = ARTIFACT_CONFLICTS.map((error) => ({ error })).find((expected) =>
    sameAnswer(payload, expected),
  );
  if (!answer) return jsonError(409);
  return Response.json(answer, {
    status: 409,
    headers: { "cache-control": "no-store", "x-content-type-options": "nosniff" },
  });
}

export async function relayWorkshopRequest(
  request: Request,
  splat: string,
  deps: WorkshopRelayDependencies,
): Promise<Response> {
  const requestUrl = new URL(request.url);
  // No route takes a query but the comparison list's own `?include=<comparison ID>`.
  const include = /^\?include=([^&]+)$/.exec(requestUrl.search)?.[1];
  if (requestUrl.search && !isRequestId(include)) return jsonError(404);
  if (requestUrl.hash) return jsonError(404);
  if (!isSameOriginRequest(request, deps.publicOrigin)) return jsonError(403);
  if (!deps.backend) return jsonError(503);

  const target = resolveRelayTarget(request.method, splat);
  if (!target || (include && !target.takesInclude)) return jsonError(404);
  const upstreamPath = include ? `${target.upstreamPath}?include=${include}` : target.upstreamPath;

  let body: string | undefined;
  if (target.acceptsBody) {
    const bodyResult = await readJsonBody(request);
    if (bodyResult instanceof Response) return bodyResult;
    body = bodyResult;
  }

  let clientId: string;
  try {
    clientId = await participantClientId(deps);
  } catch {
    return jsonError(401);
  }
  const headers = new Headers({
    accept: "application/json",
    "x-workshop-client-id": clientId,
  });
  if (body !== undefined) headers.set("content-type", "application/json");
  if (deps.backend.apiKey) headers.set("x-api-key", deps.backend.apiKey);
  const refused = await addAgentCredentials(target, clientId, headers, deps);
  if (refused) return refused;

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), deps.upstreamTimeoutMs ?? UPSTREAM_TIMEOUT_MS);
  try {
    const upstream = await deps.fetchImpl(`${deps.backend.baseUrl}${upstreamPath}`, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
      signal: controller.signal,
      redirect: "manual",
    });

    if (!upstream.ok) {
      if (target.workspace && upstream.status === 404) {
        return await workspaceMiss(upstream, target.workspace);
      }
      if (target.upstreamPath === "/storefront/orders/latest" && upstream.status === 404) {
        await upstream.body?.cancel();
        return notYet({ error: sanitizedRelayError(404) });
      }
      const file = target.workspace?.file;
      if (file === "eval-artifacts" && upstream.status === 409)
        return await artifactConflict(upstream);
      if (
        (file === "customer" || file === "actions" || file === "fast-track") &&
        ACTION_REFUSALS[upstream.status]
      ) {
        const text = await readBoundedResponse(upstream, MAX_RESPONSE_BYTES);
        const answer = text === null ? null : responseJson(text);
        const refusal = actionRefusal(upstream.status, answer);
        const lab = target.workspace!.lab;
        const named =
          refusal && file === "actions" && upstream.status === 409
            ? busyRefusal(answer, (action) => cardForAction(lab, action)?.title)
            : null;
        if (refusal)
          return Response.json(
            { error: named ?? refusal },
            {
              status: upstream.status,
              headers: { "cache-control": "no-store", "x-content-type-options": "nosniff" },
            },
          );
        return jsonError(upstream.status);
      }
      await upstream.body?.cancel();
      return jsonError(upstream.status);
    }

    // Receiving headers does not mean the response is complete. Keep the
    // deadline active while reading the body so a stalled stream cannot hold
    // a participant request and server connection indefinitely.
    const large =
      target.upstreamPath.startsWith("/agenteats/agent/comparisons") ||
      target.workspace?.file === "kit" ||
      target.workspace?.file === "fast-track";
    const responseText = await readBoundedResponse(
      upstream,
      large ? 8 * 1024 * 1024 : MAX_RESPONSE_BYTES,
    );
    if (responseText === null) return jsonError(controller.signal.aborted ? 503 : 502);
    const payload = responseJson(responseText);
    if (payload === null) return jsonError(502);

    return Response.json(payload, {
      status: upstream.status,
      headers: {
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
      },
    });
  } catch {
    return jsonError(503);
  } finally {
    clearTimeout(timer);
  }
}

async function readBoundedResponse(
  response: Response,
  limit = MAX_RESPONSE_BYTES,
): Promise<string | null> {
  const declared = Number(response.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > limit) return null;
  if (!response.body) return "";

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let received = 0;
  let text = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      received += value.byteLength;
      if (received > limit) {
        await reader.cancel();
        return null;
      }
      text += decoder.decode(value, { stream: true });
    }
    return text + decoder.decode();
  } catch {
    return null;
  } finally {
    reader.releaseLock();
  }
}
