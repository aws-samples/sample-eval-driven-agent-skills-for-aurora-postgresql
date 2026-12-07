import type { WeekId } from "./week";

/** One query of a lab's `inspect.sql`, shown in the Lab reference with how to read its result. */
export type DiagnosticTopic = {
  name: string;
  /** The query's first line in `inspect.sql`, exactly, which finds it there. */
  starts: string;
  /** The lab's `psql <lab>` shortcut that reads the same rows, or null when it has none. */
  shortcut: string | null;
  /** What to compare in the result. Each column in backticks is one the query returns. */
  reading: string;
  doc: { title: string; url: string };
};

export type Diagnostic = { question: string; topics: readonly DiagnosticTopic[] };

/** Each lab's incident question and the queries that answer it, as `diagnostic-sql.test.ts`
 * holds them to `labs/<NN-lab>/inspect.sql` and the lab's `psqlrc`. */
export const DIAGNOSTICS: Record<WeekId, Diagnostic> = {
  midweek: {
    question: "Why can checkout stall while the writer still has capacity?",
    topics: [
      {
        name: "Session waits",
        starts: "SELECT application_name, state, wait_event_type, wait_event, count(*) AS sessions",
        shortcut: null,
        reading:
          "Each row counts one service's sessions in one `state` and wait. An idle row waiting on `ClientRead` is a connection held open with no query running. This view sees only the Proxy-to-Aurora side, so a pinned connection looks like any idle one. To count pins, read `DatabaseConnectionsCurrentlySessionPinned` in CloudWatch. Over the same minutes, `DatabaseConnectionsBorrowLatency` is how long the Proxy took to get a connection, in microseconds.",
        doc: {
          title: "Amazon RDS Proxy: CloudWatch metrics",
          url: "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.monitoring.html",
        },
      },
      {
        name: "Committed orders",
        starts: "SELECT service, version, redundant_set, count(*) AS committed_orders,",
        shortcut: "orders",
        reading:
          "Each row is one `service`, configuration `version` and `redundant_set` value in this run. Once both services run the corrected version, new orders arrive at that version with `redundant_set` false. Equal counts are not proof: a missing order and an unexpected commit can cancel out, so your recovery check compares order IDs.",
        doc: {
          title: "Amazon RDS Proxy: avoiding pinning",
          url: "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html",
        },
      },
    ],
  },
  friday: {
    question: "Which backend is blocking checkout, and who owns it?",
    topics: [
      {
        name: "Lock graph",
        starts: "SELECT pid, application_name, state, wait_event_type, wait_event,",
        shortcut: "lockgraph",
        reading:
          "Find a checkout row waiting on `Lock` and read its `blocked_by` list. Then read the blocker's own row: its `state` and `transaction_seconds`. A session that is idle in transaction still holds its locks, and its `query` shows the last statement it ran, not current work.",
        doc: {
          title: "PostgreSQL 18: session information functions",
          url: "https://www.postgresql.org/docs/18/functions-info.html#FUNCTIONS-INFO-SESSION",
        },
      },
      {
        name: "Owner binding",
        starts: "SELECT r.worker_run, r.owner, r.interruption, r.lifecycle, r.registry_version,",
        shortcut: "owners",
        reading:
          "Trust a registry row only when `same_backend_as_registered` is true: the live backend has the registered `backend_pid` and the same start time. A reused PID or a missing backend leaves the `owner` unknown, so nothing should act on it. The registry says who may act; whether a payment went out is in the provider's ledger, which `live friday inspect` reads.",
        doc: {
          title: "PostgreSQL 18: the pg_stat_activity view",
          url: "https://www.postgresql.org/docs/18/monitoring-stats.html#MONITORING-PG-STAT-ACTIVITY-VIEW",
        },
      },
    ],
  },
  superbowl: {
    question: "Is the delivery consumer behind, or is an old transaction also holding back VACUUM?",
    topics: [
      {
        name: "Slot position",
        starts:
          "SELECT slot_name, plugin, active, active_pid, restart_lsn, confirmed_flush_lsn, wal_status,",
        shortcut: "slot",
        reading:
          "`active` and `active_pid` say whether a consumer is attached. Read `confirmed_flush_lsn` twice, a minute apart, while orders are still arriving: if it has not moved, the consumer is not acknowledging new changes. `retained_wal` is the WAL the slot keeps, counted back to `restart_lsn`. The slot cannot prove delivery: each paid order still needs its kitchen ticket.",
        doc: {
          title: "PostgreSQL 18: the pg_replication_slots view",
          url: "https://www.postgresql.org/docs/18/view-pg-replication-slots.html",
        },
      },
      {
        name: "Oldest transaction",
        starts: "SELECT pid, application_name, state, backend_type, backend_xmin, backend_xid,",
        shortcut: "horizon",
        reading:
          "The top row is the oldest backend holding the horizon: VACUUM cannot remove row versions it may still see. The query reads `backend_xid` too, because a transaction that wrote holds the horizon with its xid even when `backend_xmin` is empty. Read its `state` and how long its transaction has run, then find its owner with `:owners` in `psql sunday`. Only an idle in transaction session is asked, through its owner, to end its transaction. A prepared transaction or a slot's xmin can also hold the horizon: `:holders` lists them.",
        doc: {
          title: "PostgreSQL 18: recovering disk space with VACUUM",
          url: "https://www.postgresql.org/docs/18/routine-vacuuming.html#VACUUM-FOR-SPACE-RECOVERY",
        },
      },
      {
        name: "Reclamation",
        starts:
          "SELECT n_live_tup, n_dead_tup, vacuum_count, autovacuum_count, last_vacuum, last_autovacuum",
        shortcut: "deadtuples",
        reading:
          "`n_dead_tup` is an estimate from statistics, so read it as a trend. After the horizon is released and the lab's VACUUM runs, `vacuum_count` should rise and `n_dead_tup` should fall. Your receipt reads the same two columns: it checks that a VACUUM ran after the release and that the estimate fell by at least half. VACUUM frees that space for reuse inside the table.",
        doc: {
          title: "PostgreSQL 18: the pg_stat_all_tables view",
          url: "https://www.postgresql.org/docs/18/monitoring-stats.html#MONITORING-PG-STAT-ALL-TABLES-VIEW",
        },
      },
    ],
  },
};

/** A query as it stands in the file, and the 1-based line it starts on. */
export type Statement = { sql: string; line: number };

/** The query in `file` whose first line is exactly `starts`, through the line that ends it with
 * `;`, or null when the file has no such line or the query never ends. */
export function statementAt(file: string, starts: string): Statement | null {
  const lines = file.split(/\r?\n/);
  const first = lines.indexOf(starts);
  if (first < 0) return null;
  const last = lines.findIndex((line, index) => index >= first && line.trimEnd().endsWith(";"));
  if (last < 0) return null;
  return { sql: lines.slice(first, last + 1).join("\n"), line: first + 1 };
}

export type ShownTopic = { topic: DiagnosticTopic; statement: Statement };

/** The first query whose name, SQL or reading holds `query`, ignoring case, or -1. */
export function matchingTopic(shown: readonly ShownTopic[], query: string): number {
  const q = query.trim().toLowerCase();
  if (!q) return -1;
  return shown.findIndex(({ topic, statement }) =>
    [topic.name, statement.sql, topic.reading, topic.shortcut ? `:${topic.shortcut}` : ""].some(
      (text) => text.toLowerCase().includes(q),
    ),
  );
}
