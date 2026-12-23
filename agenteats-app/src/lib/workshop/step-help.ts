import type { WeekId } from "./week";

/** One topic of the help beside a step (`components/ops/step-help.tsx`). */
export type HelpTopic = {
  id: "new" | "work" | "real";
  name: string;
  /** A read-only command for the participant's own systems, never the lab's. */
  command?: { about: string; text: string; copy: string };
  points: readonly (readonly [title: string, text: string])[];
  source?: { name: string; url: string };
};

/* Customer impact's help, shown once the participant's own order has shown the symptom, so it may
 * explain the lab's mechanism. Write skill and Choose the fix still lie ahead: no line may name a
 * repair, its order or an option (`step-help.test.ts`, by the What changed cards' rule). Each
 * command reads only, and reads what the lab's own psql shortcut reads. */
export const IMPACT_HELP: Record<WeekId, readonly HelpTopic[]> = {
  midweek: [
    {
      id: "new",
      name: "New to this?",
      points: [
        [
          "A pool keeps connections open",
          "Opening one for each request is slow, so an app opens a set and uses it again and again.",
        ],
        [
          "A proxy lends them out",
          "RDS Proxy can lend one database connection to many clients in turn.",
        ],
        [
          "A pin stops the lending",
          "When a client changes its session, the proxy can reserve that connection for this one client.",
        ],
      ],
      source: {
        name: "Avoiding pinning, in the Aurora User Guide",
        url: "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html",
      },
    },
    {
      id: "work",
      name: "At work",
      command: {
        about:
          "Read the same metric for your own proxy. Change the Region, the proxy name and the times.",
        text: `aws cloudwatch get-metric-statistics \\
  --region YOUR_REGION \\
  --namespace AWS/RDS \\
  --metric-name DatabaseConnectionsCurrentlySessionPinned \\
  --dimensions Name=ProxyName,Value=YOUR_PROXY \\
    Name=TargetGroup,Value=default \\
    Name=TargetRole,Value=READWRITE \\
  --statistics Sum --period 60 \\
  --start-time 2026-12-01T09:00:00Z \\
  --end-time 2026-12-01T10:00:00Z`,
        copy: "Copy command",
      },
      points: [
        ["Near zero", "Clients take turns on the proxy's connections. Look elsewhere."],
        [
          "Near your open connections",
          "Almost every connection is held for one client. Look at what each app changes when it connects.",
        ],
      ],
    },
    {
      id: "real",
      name: "Real or staged",
      points: [
        [
          "Real",
          "Aurora PostgreSQL, RDS Proxy, the pinned connections, and the agent that reads them.",
        ],
        [
          "Staged",
          "Maya, her order and the orders around it. The lab fills the proxy in minutes; at work it may take far longer.",
        ],
      ],
    },
  ],
  friday: [
    {
      id: "new",
      name: "New to this?",
      points: [
        [
          "An update locks its row",
          "PostgreSQL holds that lock for the whole transaction, even when the statement is done.",
        ],
        ["Waiting costs almost no CPU", "A session that waits for a lock does no work at all."],
        [
          "A blocker can look idle",
          "It can hold its lock while it runs no query, so read its state and its age.",
        ],
      ],
      source: {
        name: "Explicit locking, in the PostgreSQL documentation",
        url: "https://www.postgresql.org/docs/18/explicit-locking.html",
      },
    },
    {
      id: "work",
      name: "At work",
      command: {
        about: "Ask your own database who is waiting, and for whom. This only reads.",
        text: `SELECT w.pid AS waiting, b.pid AS blocked_by,
       b.application_name, b.state,
       cardinality(pg_blocking_pids(b.pid)) > 0 AS also_waiting,
       now() - b.xact_start AS open_for
FROM pg_stat_activity AS w
JOIN pg_stat_activity AS b
  ON b.pid = ANY (pg_blocking_pids(w.pid))
ORDER BY open_for DESC;`,
        copy: "Copy query",
      },
      points: [
        ["No rows", "No session blocks another right now. Run it while the problem shows."],
        [
          "The blocker is also waiting",
          "It only stands in the queue. Follow blocked_by to a session that waits for no one, and find out whose work it is.",
        ],
      ],
    },
    {
      id: "real",
      name: "Real or staged",
      points: [
        ["Real", "Aurora PostgreSQL, the row lock, the waiting checkouts, and the agent."],
        [
          "Staged",
          "Omar, the two restaurants and the payment company. No money moves, and the lab picks the minute the job stalls.",
        ],
      ],
    },
  ],
  superbowl: [
    {
      id: "new",
      name: "New to this?",
      points: [
        [
          "A slot belongs to one reader",
          "PostgreSQL holds every change that the reader of a replication slot has not confirmed yet.",
        ],
        [
          "An update leaves an old row version",
          "Cleanup can clear it only when no open transaction could still read it.",
        ],
        [
          "Quiet CPU proves little",
          "Neither problem needs much CPU, so read each one where it shows.",
        ],
      ],
      source: {
        name: "Logical decoding concepts, in the PostgreSQL documentation",
        url: "https://www.postgresql.org/docs/18/logicaldecoding-explanation.html",
      },
    },
    {
      id: "work",
      name: "At work",
      command: {
        about: "Ask your own writer about its slots, and its oldest transactions. This only reads.",
        text: `SELECT slot_name, active,
       pg_size_pretty(pg_wal_lsn_diff(
         pg_current_wal_lsn(), confirmed_flush_lsn)) AS behind
FROM pg_replication_slots
WHERE slot_type = 'logical';

SELECT pid, application_name, state,
       now() - xact_start AS open_for,
       greatest(age(backend_xid), age(backend_xmin)) AS xmin_age
FROM pg_stat_activity
WHERE backend_xmin IS NOT NULL OR backend_xid IS NOT NULL
ORDER BY xmin_age DESC
LIMIT 5;`,
        copy: "Copy queries",
      },
      points: [
        ["Not active, and further behind each time", "Nothing reads that slot, and its log grows."],
        ["Open for hours", "Find out what still needs that transaction."],
      ],
    },
    {
      id: "real",
      name: "Real or staged",
      points: [
        ["Real", "Aurora PostgreSQL, the replication slot, the old row versions, and the agent."],
        ["Staged", "Alex, the restaurants and the traffic. The lab itself starts both problems."],
      ],
    },
  ],
};
