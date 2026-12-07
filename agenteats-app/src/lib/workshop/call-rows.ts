/* The Trace's one-line call rows: the second line that tells a call from its neighbours, the order
 * a run's rows are listed in, and which rows are open. Pure, so each rule has a test. */

/** The tools whose calls name a metric; the CloudWatch and RDS Proxy readers. */
const METRIC_TOOLS: ReadonlySet<string> = new Set(["extract_proxy_metric", "extract_cw_metric"]);
/** The tools whose argument is SQL or a log query. */
const QUERY_TOOLS: ReadonlySet<string> = new Set([
  "execute_read_only_db_query",
  "execute_read_only_cwli_query",
]);
/** A metric call's one-line result starts with the metric's name: "ClientConnections: 42 ...". */
const METRIC_RESULT = /^([A-Za-z][A-Za-z0-9_.]*): \d+ datapoints?\b/;

type RowCall = { tool: string; argument: string | null; result: string | null };

/** The short mono line of a call row: the metric name for a metric tool, the start of the query
 * for a query tool, otherwise the raw tool name. A call whose metric or query is not known
 * (still running, or refused before the Gateway) shows the raw tool name. The row's CSS cuts
 * it with an ellipsis; this only folds the whitespace of a multi-line query. */
export function callShort(call: RowCall): string {
  if (METRIC_TOOLS.has(call.tool)) {
    const metric = METRIC_RESULT.exec(call.result ?? "")?.[1];
    if (metric) return metric;
  }
  if (QUERY_TOOLS.has(call.tool) && call.argument) {
    const query = call.argument.replace(/\s+/g, " ").trim();
    if (query) return query;
  }
  return call.tool;
}

/** A run's calls in the order the Trace lists them. A run still investigating lists its newest
 * call first, so what the agent is doing now stays in view and a new call never pushes the open
 * rows out of sight; a run that has stopped lists them in the order it made them. `calls` come
 * oldest first. */
export function callOrder<T>(calls: readonly T[], investigating: boolean): T[] {
  return investigating ? [...calls].reverse() : [...calls];
}

/** The rows open in one run's list. `chosen` is null until the participant opens or closes a
 * row of this run; from then on it is theirs alone. Before that, a run still investigating has
 * its newest call open and every other row, or every row of a finished run, is folded. */
export function openRows(
  newestKey: string | null,
  investigating: boolean,
  chosen: ReadonlySet<string> | null,
): ReadonlySet<string> {
  if (chosen) return chosen;
  return investigating && newestKey !== null ? new Set([newestKey]) : new Set();
}

/** The participant's choice after pressing `key`: the rows as shown a moment ago, with that one
 * flipped. The first press takes over from the automatic newest-call row, so it never closes by
 * itself afterwards. */
export function toggleRow(
  newestKey: string | null,
  investigating: boolean,
  chosen: ReadonlySet<string> | null,
  key: string,
): ReadonlySet<string> {
  const next = new Set(openRows(newestKey, investigating, chosen));
  if (!next.delete(key)) next.add(key);
  return next;
}
