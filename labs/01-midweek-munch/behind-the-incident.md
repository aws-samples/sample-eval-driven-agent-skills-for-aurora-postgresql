# Behind the incident: Midweek Munch

This note traces the lab's incident to its implementation, so you can inspect the mechanism and
reuse it in your own test environment. Every excerpt is quoted from the file named above it, and
`experiments/scenarios/tests/test_behind_the_incident.py` fails if the code moves. The animations
in the guide are illustrations; this note is the code.

## 1. What Start incident runs

The app's **Start incident** button runs `live midweek inject` through
`backend/workshop_backend/lab_actions.py` (the `live-inject` action). The command is
`LiveRun.inject` in `workshop/live/midweek_runtime.py`. It first measures 60 seconds of healthy
traffic from two Java services, taken from the checkouts they have already logged after their
first 15 seconds (once more, fresh, if that minute fails), then rolls one of them onto the "bad release", then waits for the
evidence.

The two services are `MidweekWorker` processes. The menu app service (`menu-app-service`) has a pool of 450
connections and the checkout service (`checkout-service`) has 40:

Source: `workshop/live/midweek_runtime.py` lines 400-400

```python
                "poolSize": 450 if name == "a" else 40,
```

Both reach Aurora through the lab's own Amazon RDS Proxy. Its source-owned CloudFormation
template, `deploy/templates/eval-skills-database.yml`, is copied into Studio's `assets/` at repin.
It sets `MaxConnectionsPercent: 80`, `ConnectionBorrowTimeout: 10`,
`IdleClientTimeout: 16200` and `InitQuery: SET statement_timeout = '5s'`. With the cluster's
`max_connections` pinned to 500, 80 percent gives a nominal ceiling of 400 database connections
shared by both services. The observed `MaxDatabaseConnectionsAllowed` can be lower because the
Proxy reserves connections. The 450-client menu pool can exhaust that allowance; it cannot pin
450 backends when fewer are available. The percentage does not guarantee 100 free direct
connections: other sessions and database reservations also consume capacity. The Proxy's
initialization query already gives every database connection a 5 second statement timeout.
The release attempts the redundant `SET` across the menu pool. Sessions that obtain a backend
pin it, while others wait. Neither service sends a keepalive, so most pinned connections sit
quiet. The Proxy disconnects a
client connection idle for longer than `IdleClientTimeout`, which ends its pin; 16,200 seconds
(4.5 hours) outlasts the live run's 4 hours, where the default 30 minutes could ease the incident
before the repair.

The release is a restart of the menu app service with two properties changed, a version number and a
redundant-setting flag:

Source: `workshop/live/midweek_runtime.py` lines 502-513

```python
        self.control("b", "good", 1)
        self.stop_worker("a")
        path = self.folder / "worker-a.properties"
        text = path.read_text()
        text = re.sub(r"^initialVersion=.*$", "initialVersion=1", text, flags=re.MULTILINE)
        text = re.sub(
            r"^initialRedundantSet=.*$", "initialRedundantSet=true", text, flags=re.MULTILINE
        )
        path.write_text(text + "appendEvents=true\n")
        self.state["injection_started_at"] = now()
        self.persist()
        self.launch("a")
```

With the flag set, the service issues the same setting the Proxy already applies, as a session
`SET`:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 179-183

```java
    private static void applySessionSet(Connection connection) throws SQLException {
        try (Statement statement = connection.createStatement()) {
            statement.execute("SET statement_timeout = '5s'");
        }
    }
```

It runs that statement on every checkout and, at startup, once on every pooled connection:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 248-250

```java
            if (selected.redundantSet()) {
                applySessionSet(c);
            }
```

A client-issued `SET` changes session state the Proxy cannot hand to another client, so the Proxy
pins the client session to one database connection for as long as the session lives. Amazon's
page "Avoiding pinning an RDS Proxy" lists `SET` among the pinning conditions
(https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html). The menu app service's
long-lived pooled sessions each hold a connection, the Proxy's allowance fills, and the checkout service
waits to borrow one. The checkout service's Hikari pool gives up after its 2,000 ms acquisition timeout (the
Proxy itself would wait up to 10 seconds), so checkouts fail while Aurora is nearly idle.

## 2. What each owner does

There are no separate owner processes in Midweek. Each Java service owns its own pool and answers
`/status` and `/control` on loopback ports 18081 and 18082. A control is `bad` or `good` with a
version number that must increase, or `evict`, which soft-evicts the pool:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 109-109

```java
                            pool.getHikariPoolMXBean().softEvictConnections();
```

Your repair controls are local to your own services, not Gateway or Policy calls. **Fix both
services** is `live midweek configure`, which sends version 2 without the setting to each service
and prints each acknowledgement. **Recycle connections** is `recycle`, which refuses until both
acknowledged:

Source: `workshop/live/midweek_runtime.py` lines 582-587

```python
        if not all(
            s["config_version"] == VERSION and s["redundant_set"] is False for s in statuses
        ):
            raise ValueError(
                "Refused: both services must acknowledge the saved correction before recycling."
            )
```

**Restart the menu app service** stops and relaunches the menu app service from its saved file, to show the
fix survives a restart. The agent in your comparison never runs these; it can only read, and it
sees the Proxy through the Gateway's `describe_db_proxy` and `extract_proxy_metric`.

## 3. How the run proves the incident is real

`inject` records three stages (`healthy`, `release`, `symptoms`) in the run's start record
(`workshop/live/start_progress.py`; the names are pinned in
`experiments/scenarios/tests/start-progress-shapes.json`). The `symptoms` stage polls every 15
seconds for at most 240 seconds and decides four conditions:

Source: `workshop/live/midweek_runtime.py` lines 218-232

```python
    return {
        "duration": (seconds >= INCIDENT_MINIMUM_SECONDS, {"seconds": int(seconds)}),
        "pinning": (
            bool(positive) if samples else None,
            {"samples": len(samples), "pinned": max(numeric, default=None)},
        ),
        "failures": (
            requests_failed(blocked) if blocked else None,
            {"checkouts": len(blocked), "failed": failed},
        ),
        "test_order": (
            probe_failed_uncommitted(incident, incident["run_id"], begin),
            {"outcome": probe["outcome"]},
        ),
    }
```

In words: the release has run for 60 seconds, CloudWatch reports pinned Proxy connections, at
least 30 of the checkout service's checkouts since the release failed at a 95 percent rate, and your own
test order failed with no committed row. A condition with no reading yet is `None`, never a
failure. If the 240 seconds pass first, the incident is "not established" and the run stops.

The pinning reading comes from CloudWatch, not from the database:

Source: `workshop/live/midweek_runtime.py` lines 331-343

```python
        result = self.cloudwatch.get_metric_statistics(
            Namespace="AWS/RDS",
            MetricName="DatabaseConnectionsCurrentlySessionPinned",
            Dimensions=[
                {"Name": "ProxyName", "Value": self.proxy_name},
                {"Name": "TargetGroup", "Value": "default"},
                {"Name": "TargetRole", "Value": "READWRITE"},
            ],
            StartTime=instant(start),
            EndTime=instant(end),
            Period=60,
            Statistics=["Sum"],
        )
```

You can look at the database side yourself with `live midweek inspect` or
`psql -X -v run_id="$MIDWEEK_RUN" -f labs/01-midweek-munch/inspect.sql`. The second query is:

Source: `labs/01-midweek-munch/inspect.sql` lines 13-18

```sql
SELECT application_name, state, wait_event_type, wait_event, count(*) AS sessions
FROM pg_stat_activity
WHERE application_name IN ('menu-app-service', 'checkout-service', 'checkout-probe')
  AND usename = current_user
GROUP BY application_name, state, wait_event_type, wait_event
ORDER BY application_name, state;
```

`application_name` is the service and `usename = current_user` keeps only the sessions your own
login opened, because the Sunday checkout worker also connects as `checkout-service`. `state` is
`active` or `idle`, and the two wait columns say
what a backend is waiting for; `sessions` counts backends in that combination. `pg_stat_activity`
shows the Proxy-to-Aurora side only, so a pinned, idle connection looks like an idle backend, not
like a starved client. The last query in the file counts committed orders per `service`,
`version` and `redundant_set`, which is how you see the two services diverge.

## 4. How the repair works

The release left one wrong value in two places: in the menu app service's running configuration,
where every order's connection gets the redundant `SET`, and in its saved file, which a restart
reads. The three buttons fix both, in an order that never lets a new connection pick the setting
up again.

**Fix both services** (`live midweek configure --services both`) sends `good 2` to each service that
is not already at version 2 without the setting. The service writes the corrected values to its
saved file first, then switches its running configuration and records the acknowledgement;
`configure` then prints each service's acknowledged version:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 99-104

```java
                        case "bad", "good" -> {
                            if (version <= config.version()) throw new IllegalArgumentException("Version must increase");
                            persistConfig(command[0].equals("bad"), version);
                            config = new Config(command[0].equals("bad"), version);
                            event(Map.of("type", "config_ack", "service", service, "version", version,
                                "redundant_set", config.redundantSet(), "timestamp", Instant.now().toString()));
```

Both services move to version 2, although only the menu app service sends the setting: the
release moved both to version 1, and `recycle` asks each for the same corrected version.
Nothing is recycled yet, and the pinned connections stay pinned. They never age out by themselves,
because each pool keeps its connections with no idle timeout and no maximum lifetime:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 64-65

```java
        h.setIdleTimeout(0);
        h.setMaxLifetime(0);
```

**Recycle connections** (`recycle`) refuses until both services acknowledged (the check quoted in
section 2), then asks each pool to soft-evict: HikariCP closes its idle connections at once and
each in-use one when it comes back, and opens new ones in their place. The service refuses an
eviction by itself too, so it can never run ahead of the correction:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 106-109

```java
                        case "evict" -> {
                            if (version != config.version() || config.redundantSet())
                                throw new IllegalArgumentException("Acknowledge corrected configuration before eviction");
                            pool.getHikariPoolMXBean().softEvictConnections();
```

A new connection gets the `SET` only if the configuration chosen for that order still asks for it,
and the order reads the configuration after it borrows the connection, so an order that waited
through the correction does not send the old setting:

Source: `experiments/scenarios/live-midweek/MidweekWorker.java` lines 242-250

```java
            // A queued borrow can cross a config update and pool eviction.
            // Select the config after acquisition so a replacement connection
            // cannot receive a stale SET from before the acknowledgement.
            selected = config;
            row.put("version", selected.version());
            row.put("redundant_set", selected.redundantSet());
            if (selected.redundantSet()) {
                applySessionSet(c);
            }
```

Recycling before both acknowledgements would hand out new connections that still receive the `SET`
and pin again, which is why the two steps are separate and `recycle` checks first.

**Restart the menu app service** (`restart`) proves the fix is saved, not just running. It refuses
before a recycle, stops the menu app service, starts a new process from the same saved file, records whether
that file changed, and places a checkout at version 2:

Source: `workshop/live/midweek_runtime.py` lines 597-611

```python
    def restart(self):
        if not self.state.get("recycled_at"):
            raise ValueError("Recycle after both acknowledgements before testing a restart")
        previous = self.worker("a")
        path = self.folder / "worker-a.properties"
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        self.stop_worker("a")
        current = self.launch("a")
        self.state["restart"] = {
            "old_process_id": previous["process_id"],
            "new_process_id": current["process_id"],
            "saved_config_unchanged": hashlib.sha256(path.read_bytes()).hexdigest() == before,
        }
        self.persist()
        self.probe("restart", VERSION)
```

A new process reads its version and the setting from the saved file when it starts
(`MidweekWorker.java` lines 50-51), so a correction that lived only in memory would come back
pinned. `restart_persistence` and `restart_checkout` in section 5 read what this command recorded.

## 5. How Finish and reconcile proves recovery

`live midweek finish` measures a fresh 60-second window, drains both services, reads Aurora again
over a separate connection, and passes everything to `assess` in
`workshop/live/midweek_evidence.py`. The receipt has 15 checks, the 14 of `assess` plus
`evaluator_matches_freeze`. In plain words:

- `isolated_run`: every event row belongs to this run and these two services.
- `both_services_acknowledged` and `saved_configuration`: both services saved and run version 2
  without the redundant setting.
- `acknowledged_before_recycling`: both pools were recycled, none before the last acknowledgement.
- `restart_persistence`: the menu app service was replaced by a new process that came up at version 2 with
  its saved file unchanged.
- `all_processes_drained` and `fresh_database_read`: every process stopped cleanly, and the ledger
  was read after that.
- `recovery_window` and `healthy_before_release`: at least 60 seconds, each service committing at
  least 1,000 requests at 99 percent, after the recycle and restart; the same bar held before the
  release.
- `incident_observed`: the start record shows the incident as in section 3.
- `restart_checkout`, `ledger_scope`, `complete_request_outcomes`: a fresh checkout committed after
  the restart, every Aurora row belongs to this run, every request ended COMMITTED or ERROR.
- `independent_reconciliation`: each accepted order is exactly one committed row.
- `evaluator_matches_freeze`: your recovery check is the one `submit` froze.

## 6. Tips for staging a fault like this yourself

- Use a separate Proxy and a dedicated schema. The lab writes only run-tagged test orders into
  `midweek.checkout_orders` and deletes nothing.
- Measure the healthy state first. `inject` refuses to start the release unless both services
  committed at least 1,000 checkouts at 99 percent in a minute.
- Keep the fault reversible and bounded. The workers stop 4 hours after `start`, and no command
  changes a database parameter. The repair is a change to your own client configuration.
- Make the repair controls fail closed. `recycle` refuses a partial fix; a recycle before both
  acknowledgements would hide the very ordering mistake the lab teaches.
- Never stage this on a production Proxy. A pinned Proxy starves every client of that target
  group, including services you did not mean to test.
- Watch these CloudWatch metrics in the `AWS/RDS` namespace: `DatabaseConnectionsCurrentlySessionPinned`
  (dimensions `ProxyName`, `TargetGroup`, `TargetRole`), plus the writer's `DatabaseConnections` and
  `CPUUtilization`. In Database Insights watch `db.load.avg` stay low while checkouts fail. A flat
  writer with failing clients points at the Proxy, not at Aurora.
- Compare before and after the fix with the same measures: pinned connections, failed checkouts,
  and committed rows per service.
