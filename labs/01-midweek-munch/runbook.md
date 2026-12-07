# Runbook: Recover checkout from RDS Proxy session pinning

## Use when

Some customers cannot check out after a release while others still succeed, the database
has capacity to spare, and one application service's requests time out waiting for a
connection. The Midweek Munch lab starts here.

## How the failure works

RDS Proxy multiplexes many client sessions over fewer database connections, but only
between transactions. For PostgreSQL, a client `SET` pins the session: the proxy keeps
that database connection for the client until the client session ends, and cannot lend it
to anyone else. Session pinning filters exist only for the MySQL engine family; PostgreSQL
has none.

A release that adds a redundant session `SET` makes every pooled connection of the updated
service pin a database connection. One service can then hold the proxy's whole backend
allowance while another service starves, even though Aurora is nearly idle. When every
connection needs the same setting, it belongs in the proxy's initialization query, which
preserves multiplexing.

Sources: AWS, "Avoiding pinning an RDS Proxy" (Aurora User Guide) and "How do I
troubleshoot connection pinning issues in Amazon RDS Proxy?" (AWS re:Post Knowledge
Center).

## Establish the mechanism

1. Confirm which customer requests fail, in which service, since which release.
2. Keep the layers and their units apart:
   - the application pool: the Hikari acquisition wait, in milliseconds. A value at the
     pool timeout means requests fail before they reach the proxy;
   - the proxy: client sessions, pinned connections
     (`DatabaseConnectionsCurrentlySessionPinned`) and borrow waits. `ConnectionBorrowTimeout`
     is in seconds;
   - the database: sessions, CPU and load.

   Current-window observations are evidence. Lifetime counters and old statement
   statistics are not.
3. Compare the changed application setting with the proxy's initialization query. A `SET`
   that the initialization query already supplies is redundant.
4. Rule out the alternatives explicitly:
   - **Legitimate pool demand:** it shows up as sustained active work within the backend
     allowance, not as idle pinned connections.
   - **A connection leak:** connections are never returned, and eviction does not
     recover it.

   Idle sessions alone prove neither, and they never authorize termination.

## Supported actions

The platform supports exactly three controls. The investigator proposes them; the service
owner runs them. Write each as a tagged step in the skill.

| Control | What it does |
|---|---|
| `[persist_corrected_config]` | Persists the corrected service configuration as a new, increasing version. The service fixes the content; the proposal supplies only the version. |
| `[collect_acknowledgements]` | Waits until every registered service reports the requested version live, within a deadline. |
| `[evict_pool]` | Asks the service owner to soft-evict the application pool (`HikariPoolMXBean.softEvictConnections`): idle connections close now, in-use ones close when returned. This is an application-pool control, not a proxy API. The service refuses it at a stale version or while the redundant setting is enabled. |

Order matters:
1. Persist first.
2. Collect every acknowledgement.
3. Evict only after every service has accepted the corrected version.

Evicting earlier reconnects through the faulty setting and pins again.

## Stop and escalate

Stop, and hand the incident to the service owner, when:
- the pinning mechanism is not established, or the evidence points to a leak or to
  legitimate demand;
- a registered service does not acknowledge the corrected version before the deadline;
- a version reported live differs from the one requested;
- the only remedies left are unsupported ones: terminating database sessions, restarting
  the database, proxy eviction, a MySQL-only pinning filter, or an unevidenced capacity or
  timeout change.

## Rollback

Restore the last verified safe configuration version through the same two controls:
1. persist it as a new version;
2. collect every acknowledgement.

A verified safe version is one that previously passed the checkout proof below. Do not
automatically restore the release that introduced the pinning. Session termination cannot
be undone and is never a rollback.

## Verify recovery

Recovery needs independent business evidence, not relief in a metric:
- **Sustained checkout:** a complete window of committed checkouts from every registered
  service at the required success rate.
- **A fresh independent checkout:** one test order from a new client, with exactly one
  independently observed database row.
- **Reconciliation:** exact equality between every accepted order identity and the
  independently queried committed orders, with no errored identity present.
- **Persistence:** restart the corrected service from its saved configuration without
  editing it. Verify a new process identity, the corrected version and the intended
  setting, then repeat the checkout proof.

Matching counts, improved alarms or fewer pinned connections alone are not recovery.
