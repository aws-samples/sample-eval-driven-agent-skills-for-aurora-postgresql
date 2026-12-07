import { LAB_CLI } from "./lab-flow";
import { cliLab, type WeekId } from "./week";

/* Short, optional pointers from the minutes a comparison runs to the authoritative sources the
 * agent's own diagnostics tools read; `watch` (workshop/live/observe.py) reads them from the
 * terminal without a database session. The lane's read-only `inspect` waits until the comparison
 * finishes, because its database session would appear in what the agent reads. They name the
 * CloudWatch signals the agent reads (`agents/agentcore-diagnostics/proxy_tools.py` for the Proxy
 * metric, the vendored `extract_cw_metric`, `extract_db_load_with_dimensions` and the
 * `/aws/rds/cluster/<name>/postgresql` log group of `execute_read_only_cwli_query`). The app
 * reads nothing from AWS to show them; the one console link is built from the cluster the
 * report already names. */

const CLUSTER_ARN =
  /^arn:aws:rds:([a-z]{2}(?:-[a-z]+)+-\d{1,2}):\d{12}:cluster:([A-Za-z0-9-]{1,63})$/;

/** The region and name of the cluster an ARN names, or null for anything else. */
export function clusterOf(arn?: string | null): { region: string; name: string } | null {
  const match = arn ? CLUSTER_ARN.exec(arn) : null;
  return match ? { region: match[1], name: match[2] } : null;
}

/** The cluster's PostgreSQL log group, the name the agent's logs tool queries. */
export function postgresLogGroup(cluster: string): string {
  return `/aws/rds/cluster/${cluster}/postgresql`;
}

/** The CloudWatch console link to the cluster's PostgreSQL log group. The console writes a
 * log group's name into the URL fragment with each slash as `$252F`. Null without a cluster. */
export function postgresLogUrl(arn?: string | null): string | null {
  const cluster = clusterOf(arn);
  if (!cluster) return null;
  const name = postgresLogGroup(cluster.name).replaceAll("/", "$252F");
  return `https://${cluster.region}.console.aws.amazon.com/cloudwatch/home?region=${cluster.region}#logsV2:log-groups/log-group/${name}`;
}

export type SourcePointers = {
  /** `watch`, in Code Editor's terminal: it opens no database session while a comparison runs. */
  watch: { command: string; look: string };
  afterComparison: { command: string; look: string };
  cloudwatch: { signal: string; where: string; link?: { url: string } };
};

/** What `watch` shows while the comparison runs. */
export const WATCH =
  "It refreshes every two seconds: the comparison's phase, the agent's tool calls where the host can read them, its SQL in CloudWatch Database Insights and the incident's CloudWatch signals. While any comparison runs it opens no database session, and a value only a session could read says so.";

const LOOK: Record<WeekId, string> = {
  midweek:
    "Look at each service's sessions on the database side of the Proxy and at `redundant_set`: the service that still has it true is the one holding connections the Proxy cannot share.",
  friday:
    "Follow the blocked checkout to its blocker in the lock graph (who waits on whom and for what), then use the registry to identify the owner of the blocking transaction.",
  superbowl:
    "Look at the slot (its position, the write-ahead log (WAL) it retains and whether a reader is active) and at the horizon census, which names the oldest session holding the vacuum horizon.",
};

const SIGNAL: Record<WeekId, { signal: string; where: string }> = {
  midweek: {
    signal:
      "RDS Proxy metric DatabaseConnectionsCurrentlySessionPinned for the writer target (namespace AWS/RDS, dimensions ProxyName, TargetGroup default and TargetRole READWRITE, statistic Sum: the Proxy reports once per node, and over ProxyName alone it also counts another target).",
    where:
      "In the CloudWatch console open Metrics, then All metrics, then RDS, choose the group whose dimensions are ProxyName, TargetGroup and TargetRole, and graph that metric for your proxy's READWRITE target over the last hour.",
  },
  friday: {
    signal:
      "Database load by wait event (db.wait_event) for your writer over this incident's time window. Which waits actually appear? The cluster's PostgreSQL log holds the same window in text.",
    where:
      "In the CloudWatch console open Database Insights, choose your writer instance, set the time range to this incident's window and slice database load by wait event. Then open the cluster's PostgreSQL log group in CloudWatch Logs.",
  },
  superbowl: {
    signal:
      "RDS metrics OldestReplicationSlotLag and TransactionLogsDiskUsage (namespace AWS/RDS, dimension DBInstanceIdentifier, your writer instance): both rise while the slot is stalled.",
    where:
      "In the CloudWatch console open Metrics, then All metrics, then RDS, choose the group whose dimension is DBInstanceIdentifier, and graph both metrics for your writer over the last hour.",
  },
};

/** The pointers for one lab. Friday's PostgreSQL log gets a console link when the report names
 * the cluster; the metric pointers stay in words because their console links are not stable. */
export function sourcePointers(lab: WeekId, clusterArn?: string | null): SourcePointers {
  const url = lab === "friday" ? postgresLogUrl(clusterArn) : null;
  return {
    watch: { command: `${LAB_CLI} watch ${lab}`, look: WATCH },
    afterComparison: { command: `${LAB_CLI} live ${cliLab(lab)} inspect`, look: LOOK[lab] },
    cloudwatch: {
      ...SIGNAL[lab],
      ...(url ? { link: { url } } : {}),
    },
  };
}
