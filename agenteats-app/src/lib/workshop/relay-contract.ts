export const WORKSHOP_RELAY_BASE = "/api/workshop";
/** A record that does not exist yet (a workspace file's `missing` or `locked` answer, the
 * storefront's latest order before any) is the normal answer to a poll, not a failure. The relay
 * sends it as 200 with its status in this header, so the browser logs no failed resource, and
 * `requestWorkshopRelay` reads it back as that status. */
export const NOT_YET_STATUS = "x-workshop-status";
/** The most the relay reads of a request body, a comparison start included (413 beyond). */
export const MAX_REQUEST_BYTES = 64 * 1024;

const ORDER_REFERENCE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;
/** A practice case's name, as `cases.py` spells them. */
const CASE_NAME = /^[a-z][a-z0-9_]{0,63}$/;
const REQUEST_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export const WORKSPACE_LABS = ["midweek", "friday", "superbowl"] as const;
export const WORKSPACE_FILES = ["skill", "report", "receipt"] as const;
/** Workspace files, live run status, the customer snapshot, the registered lab actions, the
 * observer's waterfall and agent feed, and the draft lint (a POST only). */
export const WORKSPACE_ROUTES = [
  ...WORKSPACE_FILES,
  "live",
  "customer",
  "eval-loop",
  "eval-artifacts",
  "actions",
  "journal",
  "kit",
  "solution/grader",
  "mechanism",
  "agent-calls",
  "console",
  "signals",
  "cases",
  "check-results",
  "lint",
  "customer-chat/impact",
  "customer-chat/return",
  "fast-track",
] as const;
export type WorkspaceLab = (typeof WORKSPACE_LABS)[number];
export type WorkspaceFile = (typeof WORKSPACE_FILES)[number];
export type WorkspaceRoute = (typeof WORKSPACE_ROUTES)[number];

export type RelayTarget = {
  upstreamPath: string;
  acceptsBody: boolean;
  /** Forward the server-held Cognito access and refresh tokens (the comparison start). */
  agentToken?: boolean;
  /** The comparison list, the one route that takes a query: `?include=<comparison ID>`. */
  takesInclude?: boolean;
  /** A workspace route: a verified Cognito participant only, with the access token alone. */
  workspace?: { lab: WorkspaceLab; file: WorkspaceRoute };
};

const WORKSPACE_VERBS: Record<WorkspaceRoute, string> = {
  skill: "init {lab}",
  report: "submit {lab}",
  receipt: "live {lab} finish",
  live: "live {lab} start",
  customer: "live {lab} inspect",
  "eval-loop": "loop {lab} status",
  "eval-artifacts": "init {lab}",
  actions: "status {lab}",
  journal: "init {lab}",
  kit: "loop {lab} export",
  "solution/grader": "loop {lab} check-grader",
  mechanism: "live {lab} start",
  "agent-calls": "status {lab}",
  console: "status {lab}",
  signals: "live {lab} start",
  cases: "inspect {lab}",
  "check-results": "check {lab}",
  lint: "lint {lab}",
  "customer-chat/impact": "status {lab}",
  "customer-chat/return": "status {lab}",
  "fast-track": "status {lab}",
};

/** The command a route's `missing` answer names: the one that writes the file. */
export function workspaceCommand(lab: WorkspaceLab, file: WorkspaceRoute): string {
  return `.venv/bin/python scripts/workshop.py ${WORKSPACE_VERBS[file].replace("{lab}", lab === "superbowl" ? "sunday" : lab)}`;
}

function isWorkspaceLab(value: string): value is WorkspaceLab {
  return (WORKSPACE_LABS as readonly string[]).includes(value);
}

function isWorkspaceRoute(value: string): value is WorkspaceRoute {
  return (WORKSPACE_ROUTES as readonly string[]).includes(value);
}

const GET_ROUTES = new Map<string, string>([
  ["ping", "/ping"],
  ["skills", "/skills"],
  ["agenteats/agent/availability", "/agenteats/agent/availability"],
  ["agenteats/week", "/agenteats/week"],
  ["storefront/orders/latest", "/storefront/orders/latest"],
  ["agenteats/evidence/activity", "/agenteats/evidence/activity"],
  ["agenteats/evidence/telemetry", "/agenteats/evidence/telemetry"],
]);

/** No route of the retired evidence-replay workflow (`agenteats/workshop/*`) is relayed: no
 * participant surface uses it, and its backend routes stay for maintainers behind the API key. */
const POST_ROUTES = new Map<string, string>([["storefront/checkout", "/storefront/checkout"]]);

export function isRequestId(value: string | null | undefined): value is string {
  return typeof value === "string" && REQUEST_ID.test(value);
}

export function resolveRelayTarget(method: string, splat: string): RelayTarget | null {
  if (!splat || splat.startsWith("/") || splat.endsWith("/") || splat.includes("%")) {
    return null;
  }

  const normalizedMethod = method.toUpperCase();
  if (normalizedMethod === "GET") {
    const staticPath = GET_ROUTES.get(splat);
    if (staticPath) return { upstreamPath: staticPath, acceptsBody: false };

    const tracker = /^storefront\/orders\/([^/]+)\/tracker$/.exec(splat);
    if (tracker && ORDER_REFERENCE.test(tracker[1])) {
      return {
        upstreamPath: `/storefront/orders/${encodeURIComponent(tracker[1])}/tracker`,
        acceptsBody: false,
      };
    }

    const comparison = /^agenteats\/agent\/comparisons\/([^/]+)$/.exec(splat);
    if (comparison && isRequestId(comparison[1]))
      return { upstreamPath: `/agenteats/agent/comparisons/${comparison[1]}`, acceptsBody: false };

    const listed = /^agenteats\/agent\/comparisons\/lab\/([^/]+)$/.exec(splat);
    if (listed && isWorkspaceLab(listed[1]))
      return {
        upstreamPath: `/agenteats/agent/comparisons/lab/${listed[1]}`,
        acceptsBody: false,
        takesInclude: true,
      };

    const fastTracks = /^agenteats\/agent\/fast-track\/lab\/([^/]+)$/.exec(splat);
    if (fastTracks && isWorkspaceLab(fastTracks[1]))
      return {
        upstreamPath: `/agenteats/agent/fast-track/lab/${fastTracks[1]}`,
        acceptsBody: false,
      };

    const job = /^agenteats\/workspace\/([^/]+)\/actions\/([^/]+)$/.exec(splat);
    if (job && isWorkspaceLab(job[1]) && isRequestId(job[2]))
      return {
        upstreamPath: `/agenteats/workspace/${job[1]}/actions/${job[2]}`,
        acceptsBody: false,
        workspace: { lab: job[1], file: "actions" },
      };

    const practiceCase = /^agenteats\/workspace\/([^/]+)\/cases\/([^/]+)$/.exec(splat);
    if (practiceCase && isWorkspaceLab(practiceCase[1]) && CASE_NAME.test(practiceCase[2]))
      return {
        upstreamPath: `/agenteats/workspace/${practiceCase[1]}/cases/${practiceCase[2]}`,
        acceptsBody: false,
        workspace: { lab: practiceCase[1], file: "cases" },
      };

    const [lab, file] =
      /^agenteats\/workspace\/([^/]+)\/([^/]+(?:\/[^/]+)?)$/.exec(splat)?.slice(1) ?? [];
    if (
      lab &&
      file &&
      file !== "actions" &&
      file !== "lint" &&
      isWorkspaceLab(lab) &&
      isWorkspaceRoute(file)
    ) {
      return {
        upstreamPath: `/agenteats/workspace/${lab}/${file}`,
        acceptsBody: false,
        workspace: { lab, file },
      };
    }
    return null;
  }

  if (normalizedMethod === "POST") {
    const artifact = /^agenteats\/workspace\/([^/]+)\/eval-artifacts$/.exec(splat);
    if (artifact && isWorkspaceLab(artifact[1]))
      return {
        upstreamPath: `/${splat}`,
        acceptsBody: true,
        workspace: { lab: artifact[1], file: "eval-artifacts" },
      };
    const draft = /^agenteats\/workspace\/([^/]+)\/lint$/.exec(splat);
    if (draft && isWorkspaceLab(draft[1]))
      return {
        upstreamPath: `/agenteats/workspace/${draft[1]}/lint`,
        acceptsBody: true,
        workspace: { lab: draft[1], file: "lint" },
      };
    const chat = /^agenteats\/workspace\/([^/]+)\/customer-chat\/(impact|return)$/.exec(splat);
    if (chat && isWorkspaceLab(chat[1]))
      return {
        upstreamPath: `/${splat}`,
        acceptsBody: true,
        workspace: { lab: chat[1], file: `customer-chat/${chat[2]}` as WorkspaceRoute },
      };
    // Starting a fast track carries the Cognito credentials its agent run needs; stopping it and
    // running its stopped step again do not.
    const fastTrack = /^agenteats\/workspace\/([^/]+)\/fast-track(?:\/(stop|retry))?$/.exec(splat);
    if (fastTrack && isWorkspaceLab(fastTrack[1]))
      return {
        upstreamPath: `/agenteats/workspace/${fastTrack[1]}/fast-track${fastTrack[2] ? `/${fastTrack[2]}` : ""}`,
        acceptsBody: true,
        agentToken: !fastTrack[2],
        workspace: { lab: fastTrack[1], file: "fast-track" },
      };
    const actions = /^agenteats\/workspace\/([^/]+)\/actions$/.exec(splat);
    if (actions && isWorkspaceLab(actions[1]))
      return {
        upstreamPath: `/agenteats/workspace/${actions[1]}/actions`,
        acceptsBody: true,
        workspace: { lab: actions[1], file: "actions" },
      };
    if (splat === "agenteats/agent/comparisons/verify")
      return { upstreamPath: "/agenteats/agent/comparisons/verify", acceptsBody: true };
    if (splat === "agenteats/agent/comparisons")
      return { upstreamPath: "/agenteats/agent/comparisons", acceptsBody: true, agentToken: true };
    const staticPath = POST_ROUTES.get(splat);
    if (!staticPath) return null;
    return {
      upstreamPath: staticPath,
      acceptsBody: true,
    };
  }

  return null;
}

/** The lab action routes' own refusals, fixed strings in `lab_actions.py` that name no path,
 * host or identity. The relay passes exactly these through so a refused button says why; any
 * other answer is sanitized like every other route's. */
export const ACTION_REFUSALS: Record<number, readonly string[]> = {
  403: [
    "Live controls require the provisioned Code Editor host",
    "Workspace files are off outside a single-participant deployment",
  ],
  409: [
    "This request ID belongs to a different action",
    "Another command for this lab is running",
    "The current run changed",
    "Fast track is still running. Return to its lab to see progress",
    "An agent run is still running. Return to its lab to see progress",
    "Traffic is starting. Wait for it to finish",
    "Inspect the current run before this action",
    "The live customer evidence cannot be read safely",
    "The action could not be recorded safely",
    "The action record cannot be read safely",
  ],
  422: [
    "Unknown action for this lab",
    "This action takes no expected run",
    "Invalid expected run",
    "An idle-run check requires a stop bound to the current run",
    "Invalid action parameters",
  ],
};

/** The busy refusal as the page reads it: the fixed 409 text, or the one `busyRefusal` names. A
 * queued freeze sends itself again on this refusal alone; any other refusal lasts. */
export const BUSY_REFUSAL = "Another command for this lab is running.";

export function isBusyRefusal(reason: string | null): boolean {
  return (
    reason !== null &&
    (reason === BUSY_REFUSAL ||
      / is still running for this lab\. Try again when it finishes\.$/.test(reason))
  );
}

/** The refusal to show for a lab action answer, or null to sanitize it. */
export function actionRefusal(status: number, payload: unknown): string | null {
  const detail =
    payload && typeof payload === "object" && "detail" in payload ? payload.detail : null;
  return typeof detail === "string" && (ACTION_REFUSALS[status] ?? []).includes(detail)
    ? `${detail}.`
    : null;
}

/** A busy refusal (409) that names the action holding the lab's slot, when the backend names
 * one and `title` finds it among the lab's own cards; otherwise null, and the fixed refusal
 * stands. Only a card's own title reaches the page, never the backend's text. */
export function busyRefusal(
  payload: unknown,
  title: (action: string) => string | undefined,
): string | null {
  const running =
    payload && typeof payload === "object" && "running" in payload ? payload.running : null;
  const name = typeof running === "string" ? title(running) : undefined;
  return name ? `${name} is still running for this lab. Try again when it finishes.` : null;
}

/** The two fixed answers of a refused save (409): the file is no longer the version the save was
 * based on (`changed`), or a command holds the lab's lock and the same save may be retried
 * (`busy`). */
export const ARTIFACT_CONFLICTS = ["changed", "busy"] as const;

/** What a 401 means here: the participant's sign-in ended or could no longer be renewed. Their
 * files and live run are on the host, so signing in again loses nothing. */
export const SIGN_IN_ENDED =
  "Your sign-in ended. Sign in again; your lab work and live run are kept.";

/** The window event a 401 raises, so the page can offer Sign in again once, wherever it was. */
export const SIGN_IN_ENDED_EVENT = "workshop:sign-in-ended";

/** Where Sign in again returns: this page, with its open lab and step. */
export function signInAgainHref(location: Pick<Location, "pathname" | "search">): string {
  return `/login?next=${encodeURIComponent(`${location.pathname}${location.search}`)}`;
}

export function sanitizedRelayError(status: number): string {
  if (status === 400 || status === 422) return "The workshop request was invalid.";
  if (status === 401) return SIGN_IN_ENDED;
  if (status === 403) return "Workshop authentication is unavailable.";
  if (status === 404) return "The requested workshop resource was not found.";
  if (status === 409)
    return "The live state changed or a command is still running. Refresh the result before continuing.";
  if (status === 413) return "The workshop request was too large.";
  if (status === 415) return "The workshop request must use JSON.";
  if (status === 429) return "The workshop service is busy. Try again shortly.";
  if (status >= 500) return "The workshop service is unavailable.";
  return "The workshop request could not be completed.";
}

export function isTerminalRelayStatus(status: number | undefined): boolean {
  return status === 401 || status === 403 || status === 404;
}
