import { z } from "zod";
import { browserStorage } from "./load-evidence";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import type { WeekId } from "./week";

/* Observability: three links from the lab to the console's own views of the incident.
 * The names they need come from the host's configuration through
 * `GET /agenteats/workspace/<lab>/console` (`workspace_console.py`); nothing is stored in the
 * app, and no account ID is involved. The links open in the participant's console role, so a
 * link the console cannot resolve lands on the service's page instead of failing here.
 *
 * Only the CloudWatch metrics link carries a deep link, built in the console's own share-graph
 * form (`#metricsV2?graph=~(...)`). Database Insights and GenAI Observability open on their
 * service pages, because no fragment for a single instance or agent is documented; the page
 * names the writer beside the link. */

const REGION = /^[a-z]{2}(?:-[a-z]+)+-\d{1,2}$/;
const IDENTIFIER = /^[A-Za-z][A-Za-z0-9-]{0,62}$/;

const targetSchema = z.strictObject({
  schema_version: z.literal("console-v1"),
  region: z.string().regex(REGION).nullable(),
  cluster: z.string().regex(IDENTIFIER).nullable(),
  writer: z.string().regex(IDENTIFIER).nullable(),
  proxy: z.string().regex(IDENTIFIER).nullable(),
});
export type ConsoleTarget = z.infer<typeof targetSchema>;

/** The host's answer when it is in the contract's shape; otherwise null. */
export function parseConsoleTarget(value: unknown): ConsoleTarget | null {
  const parsed = targetSchema.safeParse(value);
  return parsed.success ? parsed.data : null;
}

/** Reads the names this host's console links use; null when the host does not answer. */
export async function loadConsoleTarget(
  lab: WeekId,
  options: RelayRequestOptions = {},
): Promise<ConsoleTarget | null> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/console`,
    undefined,
    options,
  );
  return outcome.state === "ok" ? parseConsoleTarget(outcome.value) : null;
}

export type ConsoleLink = {
  id: "metrics" | "database-insights" | "genai";
  name: string;
  /** One short line (at most `WHAT_MAX_CHARS`): what the view shows of this lab's incident. */
  what: string;
  /** The metric, wait event or log group names to look for, shown in code font. */
  signals: string[];
  href: string;
  /** What to pick on the page the link opens, when the link cannot choose it. */
  pick: string | null;
};

/* The notice that leads the popover. A tester who never opened the guide met the console's
 * sign-in page from a link (28 October 2026), and another did so after the sentence led the
 * popover (30 October 2026), so the links now wait for the participant to say they have signed
 * in, once per browser; a link opened before that lands on a sign-in page they cannot use. */
export const CONSOLE_NOTE_TITLE = "Sign in to the AWS console first.";
export const CONSOLE_NOTE =
  "On your Workshop Studio Event Dashboard, select Open AWS console and keep that tab. Until you have, these links open the console's sign-in page, which you cannot use. Once signed in, they open in new tabs as your workshop console role.";
export const CONSOLE_SIGNED_IN_LABEL = "I have signed in to the AWS console";
/* What to check when a console view is empty, under the links. A tester's chart was blank and
 * GenAI Observability offered Enable Transaction Search (9 November 2026); on both test events of
 * 10 November every view opened as the participant role, so the line says how to tell the right
 * console session from another account's. The app does not know whether it runs in a Workshop
 * Studio event or in someone's own account, so the line names what the console's top right
 * shows in each: the event's participant role, or the account the stack was deployed to. */
export const CONSOLE_ROLE = "WSParticipantRole/Participant";
export const CONSOLE_ACCOUNT_NOTE = `No data, or asked to enable Transaction Search? The console may be signed in to another AWS account. Check its top right: in a Workshop Studio event it reads ${CONSOLE_ROLE}, and in your own account it names the account you deployed to. If it shows another, sign out of the console and open it again for the right account.`;
/** The participant's Event Dashboard, where Open AWS console is. */
export const EVENT_DASHBOARD_URL =
  "https://catalog.us-east-1.prod.workshops.aws/event/dashboard/en-US";
export const CONSOLE_SIGNED_IN_KEY = "agenteats-console-signed-in";

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Whether this browser's participant said they signed in; false in a browser that refuses
 * storage, so the links wait and the tick lasts for the page. */
export function readConsoleSignIn(store: Store | undefined): boolean {
  try {
    return store?.getItem(CONSOLE_SIGNED_IN_KEY) === "1";
  } catch {
    return false;
  }
}

/** Keeps the tick in this browser; unticking forgets it rather than storing a no. */
export function keepConsoleSignIn(store: Store | undefined, signedIn: boolean): void {
  try {
    if (signedIn) store?.setItem(CONSOLE_SIGNED_IN_KEY, "1");
    else store?.removeItem(CONSOLE_SIGNED_IN_KEY);
  } catch {
    /* The tick then lasts for the page only. */
  }
}

/* One tick for the whole page: the Observability popover, each run's trace link and Friday's
 * log group link all open the console, so they read one store and a tick anywhere frees them
 * all. The store reads the browser once, keeps the value for the page and writes it through. */
let signedInNow: boolean | null = null;
const listeners = new Set<() => void>();

/** Whether this browser's participant said they signed in, read from the browser on first use. */
export function consoleSignedIn(): boolean {
  if (signedInNow === null) signedInNow = readConsoleSignIn(browserStorage());
  return signedInNow;
}

/** Records the tick for the page and this browser, and tells every console link. */
export function setConsoleSignIn(signedIn: boolean): void {
  signedInNow = signedIn;
  keepConsoleSignIn(browserStorage(), signedIn);
  for (const listener of listeners) listener();
}

export function subscribeConsoleSignIn(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Where the Observability popover opens and how tall it may be: below its button when the room
 * there, down to the nearest edge that clips it (the window, or a container that hides or scrolls
 * its overflow), is at least `floor` or no less than the room above; otherwise above it. Its
 * height is capped at that room, less a margin and the gap to the button, and it scrolls inside.
 * The sign-in notice made the popover taller: on 30 October its last link sat below the clip of
 * the column, and Customer impact's Live signals sits so low on a short window that only opening
 * upward fits. */
export function popoverPlacement(
  trigger: { top: number; bottom: number },
  clip: { top: number; bottom: number },
  margin = 12,
  gap = 8,
  floor = 176,
): { side: "below" | "above"; room: number } {
  const below = Math.floor(clip.bottom - trigger.bottom - gap - margin);
  const above = Math.floor(trigger.top - clip.top - gap - margin);
  return below >= floor || below >= above
    ? { side: "below", room: Math.max(0, below) }
    : { side: "above", room: Math.max(0, above) };
}

/** Forgets the page's reading, so the next `consoleSignedIn` reads the browser again (tests). */
export function resetConsoleSignIn(): void {
  signedInNow = null;
}

export const WHAT_MAX_CHARS = 48;

const METRICS_WHAT: Record<WeekId, string> = {
  midweek: "Pinned connections climb; writer stays quiet.",
  friday: "CPU and connections stay flat.",
  superbowl: "Slot lag and retained WAL keep growing.",
};
const METRICS_SIGNALS: Record<WeekId, string[]> = {
  midweek: [
    "DatabaseConnectionsCurrentlySessionPinned",
    "Proxy pin ratio (%)",
    "DatabaseConnections",
    "CPUUtilization",
  ],
  friday: ["CPUUtilization", "DatabaseConnections"],
  superbowl: ["OldestReplicationSlotLag", "TransactionLogsDiskUsage"],
};
const DATABASE_INSIGHTS_WHAT: Record<WeekId, string> = {
  midweek: "Writer load stays low while checkouts fail.",
  friday: "Lock waits point at one blocking session.",
  superbowl: "Load by SQL and user; slow SQL plans.",
};
const DATABASE_INSIGHTS_SIGNALS: Record<WeekId, string[]> = {
  midweek: ["db.load.avg"],
  friday: ["db.load.avg", "Lock:Transactionid", "Lock:Tuple"],
  superbowl: ["db.load.avg", "db.user.name"],
};
const GENAI_WHAT = "Each run's trace and tool calls.";
const GENAI_SIGNALS = ["aws/spans"];

/** `dimensions` are name and value pairs, in the console's order. `sum` adds a metric up across
 * the nodes that publish it: RDS Proxy reports once per node. `id` names it for a math
 * expression; a hidden one feeds an expression without its own line. */
type Metric = {
  namespace: string;
  name: string;
  dimensions: readonly (readonly [string, string])[];
  sum?: boolean;
  id?: string;
  hidden?: boolean;
};
/** CloudWatch arithmetic treats a missing numerator as zero. Pinned counts cannot be negative,
 * so a sentinel in the condition drops missing samples while preserving a measured zero. */
const PIN_RATIO = {
  expression: "IF(FILL(m1,-1)>=0 AND m2>0,100*m1/m2)",
  label: "Proxy pin ratio (%)",
  id: "e1",
};

/** The Proxy target its read/write endpoint serves, as Live signals and the agent read it
 * (`proxy_tools.WRITER_TARGET`): over ProxyName alone the Proxy also counts another target. */
const PROXY_WRITER_TARGET = [
  ["TargetGroup", "default"],
  ["TargetRole", "READWRITE"],
] as const;

/** The metrics the graph opens with: the writer's by instance, the Proxy's for its writer
 * target. */
function graphMetrics(lab: WeekId, target: ConsoleTarget): Metric[] {
  const metrics: Metric[] = [];
  const rds = (name: string, dimensions: Metric["dimensions"], extra: Partial<Metric> = {}) =>
    metrics.push({ namespace: "AWS/RDS", name, dimensions, ...extra });
  if (lab === "midweek" && target.proxy) {
    const proxy = [["ProxyName", target.proxy], ...PROXY_WRITER_TARGET] as const;
    rds("DatabaseConnectionsCurrentlySessionPinned", proxy, { sum: true, id: "m1" });
    rds("DatabaseConnections", proxy, { sum: true, id: "m2", hidden: true });
  }
  if (target.writer) {
    const writer = [["DBInstanceIdentifier", target.writer]] as const;
    rds("CPUUtilization", writer);
    rds("DatabaseConnections", writer);
    if (lab === "superbowl") {
      rds("OldestReplicationSlotLag", writer);
      rds("TransactionLogsDiskUsage", writer);
    }
  }
  return metrics;
}

/** One string of the console's graph syntax: `~'` opens it and `*` escapes a reserved byte. */
function graphString(value: string): string {
  return `~'${value.replace(/[^A-Za-z0-9_-]/g, (char) => `*${char.charCodeAt(0).toString(16)}`)}`;
}

function consoleUrl(region: string | null, fragment: string): string {
  const host = region
    ? `https://${region}.console.aws.amazon.com`
    : "https://console.aws.amazon.com";
  return `${host}/cloudwatch/home${region ? `?region=${region}` : ""}#${fragment}`;
}

/** The CloudWatch link: a graph of the lab's metrics over the last three hours at one-minute
 * points (a summed Proxy metric over five minutes would add five readings), or the metrics page
 * when the host names no resource or no region. */
export function metricsUrl(lab: WeekId, target: ConsoleTarget | null): string {
  const metrics = target ? graphMetrics(lab, target) : [];
  if (!target?.region || metrics.length === 0)
    return consoleUrl(target?.region ?? null, "metricsV2:");
  const options = (m: Metric) => {
    const parts = [
      m.sum ? "stat~'Sum" : "",
      m.id ? `id${graphString(m.id)}` : "",
      m.hidden ? "visible~false" : "",
    ].filter(Boolean);
    return parts.length ? `~(${parts.join("~")})` : "";
  };
  const series = metrics
    .map(
      (m) =>
        `~(${graphString(m.namespace)}${graphString(m.name)}${m.dimensions.flat().map(graphString).join("")}${options(m)})`,
    )
    .join("");
  // The ratio needs both Proxy metrics; drawn on the right axis, so its 0 to 100 percent does not
  // flatten the connection counts on the left.
  const ratio = metrics.some((m) => m.id === "m2")
    ? `~(~(expression${graphString(PIN_RATIO.expression)}~label${graphString(PIN_RATIO.label)}~id${graphString(PIN_RATIO.id)}~yAxis~'right))`
    : "";
  const graph = `~(metrics~(${series}${ratio})~view~'timeSeries~stacked~false~region${graphString(target.region)}~start~'-PT3H~end~'P0D~period~60)`;
  return consoleUrl(target.region, `metricsV2?graph=${graph}`);
}

/** The three links for a lab, opened from How it breaks and What your skill changed. */
export function consoleLinks(lab: WeekId, target: ConsoleTarget | null): ConsoleLink[] {
  const region = target?.region ?? null;
  return [
    {
      id: "metrics",
      name: "CloudWatch metrics",
      what: METRICS_WHAT[lab],
      signals: METRICS_SIGNALS[lab],
      href: metricsUrl(lab, target),
      pick: null,
    },
    {
      id: "database-insights",
      name: "Database Insights (Advanced)",
      what: DATABASE_INSIGHTS_WHAT[lab],
      signals: DATABASE_INSIGHTS_SIGNALS[lab],
      href: consoleUrl(region, "database-insights:"),
      pick: target?.writer ? `Choose your writer, ${target.writer}.` : null,
    },
    {
      id: "genai",
      name: "GenAI Observability",
      what: GENAI_WHAT,
      signals: GENAI_SIGNALS,
      href: consoleUrl(region, "gen-ai-observability/agent-core"),
      pick: null,
    },
  ];
}
