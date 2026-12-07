"""Collect real Proxy, service and catalog observations without proposing a cause."""

import json
import shlex
from datetime import UTC, datetime, timedelta

from remote_midweek import OUT, REMOTE, execute, plan, session, sql, status


def rows(response):
    names = [c["name"] for c in response.get("columnMetadata", [])]
    return [
        dict(
            zip(
                names,
                [None if c.get("isNull") else next(iter(c.values())) for c in row],
                strict=True,
            )
        )
        for row in response.get("records", [])
    ]


def observe():
    now = datetime.now(UTC)
    label = "observe-" + now.strftime("%H%M%S")
    services = status(label)
    window_script = """
import json,datetime,pathlib,sys,collections,math,re
end=datetime.datetime.fromisoformat(sys.argv[1])
start=end-datetime.timedelta(seconds=60)
result=[]
for name in ['a','b']:
    path=pathlib.Path('events-'+name+'.jsonl')
    with path.open() as stream: tail=collections.deque(stream,maxlen=10000)
    selected=[]; skipped=0
    for line in tail:
        try: row=json.loads(line)
        except json.JSONDecodeError: skipped+=1;continue
        if row.get('type')!='checkout':continue
        text=re.sub(r'(\\.\\d{6})\\d+',r'\\1',row['finished_at'].replace('Z','+00:00'))
        finished=datetime.datetime.fromisoformat(text)
        if start <= finished <= end:selected.append(row)
    def percentile(key):
        values=sorted(row[key] for row in selected)
        return values[max(0,math.ceil(len(values)*.95)-1)] if values else None
    result.append({'service':{'a':'menu-app-service','b':'checkout-service'}[name],
      'attempts':len(selected),'committed':sum(row['outcome']=='COMMITTED' for row in selected),
      'errors':sum(row['outcome']=='ERROR' for row in selected),
      'acquire_p95_ms':percentile('acquire_ms'),'total_p95_ms':percentile('total_ms'),
      'versions':sorted(set(row['version'] for row in selected)),
      'incomplete_tail_lines':skipped})
print(json.dumps({'start':start.isoformat(),'end':end.isoformat(),'services':result}))
"""
    window = json.loads(
        execute(
            [
                f"cd {REMOTE}",
                "python3 -c " + shlex.quote(window_script) + " " + shlex.quote(now.isoformat()),
            ],
            label + "-window",
        )
    )
    rds = session.client("rds")
    groups = rds.describe_db_proxy_target_groups(DBProxyName=plan["proxy_name"])["TargetGroups"]
    metrics = {
        "ClientConnections": "Sum",
        "DatabaseConnections": "Sum",
        "DatabaseConnectionsCurrentlyBorrowed": "Sum",
        "DatabaseConnectionsCurrentlySessionPinned": "Sum",
        "MaxDatabaseConnectionsAllowed": "Sum",
        "DatabaseConnectionsBorrowLatency": "Average",
    }
    queries = [
        {
            "Id": f"m{index}",
            "MetricStat": {
                "Metric": {
                    "Namespace": "AWS/RDS",
                    "MetricName": name,
                    "Dimensions": (
                        [{"Name": "ProxyName", "Value": plan["proxy_name"]}]
                        if name in ("ClientConnections", "DatabaseConnectionsBorrowLatency")
                        else [
                            {"Name": "ProxyName", "Value": plan["proxy_name"]},
                            {"Name": "TargetGroup", "Value": "default"},
                            {"Name": "TargetRole", "Value": "READWRITE"},
                        ]
                    ),
                },
                "Period": 60,
                "Stat": statistic,
            },
            "ReturnData": True,
        }
        for index, (name, statistic) in enumerate(metrics.items())
    ]
    metric_response = session.client("cloudwatch").get_metric_data(
        MetricDataQueries=queries,
        StartTime=now - timedelta(minutes=15),
        EndTime=now,
        ScanBy="TimestampAscending",
    )
    series = []
    for result in metric_response["MetricDataResults"]:
        query = queries[int(result["Id"][1:])]
        series.append(
            {
                "metric": query["MetricStat"],
                "status": result["StatusCode"],
                "datapoints": [
                    {"timestamp": t.astimezone(UTC).isoformat(), "value": v}
                    for t, v in zip(result["Timestamps"], result["Values"], strict=True)
                ],
            }
        )
    output = {
        "captured_at": now.isoformat(),
        "scope": "Live dedicated Midweek workload. Two Java processes; dedicated tagged order table; not the storefront backend.",
        "services": services,
        "service_counter_note": "Service counters are cumulative since process start. The recent client window below describes current request outcomes.",
        "recent_client_window": window,
        "deployment": json.loads((OUT / "workload-identity.json").read_text()),
        "proxy": {
            "name": plan["proxy_name"],
            "pool_configuration": groups[0]["ConnectionPoolConfig"] if groups else None,
            "metric_unit_note": "Proxy borrow latency is in microseconds; gauges use Sum at 60-second resolution. Recent metrics can be delayed.",
            "metrics": series,
        },
        "database": {
            "capacity": rows(
                sql(
                    "SELECT current_setting('max_connections')::int AS max_connections, count(*)::int AS sessions FROM pg_stat_activity"
                )
            ),
            "sessions": rows(
                sql("""
                SELECT application_name, state, wait_event_type, wait_event, count(*)::int AS sessions
                FROM pg_stat_activity
                WHERE application_name IN ('menu-app-service', 'checkout-service')
                  AND usename = current_user
                GROUP BY 1,2,3,4 ORDER BY 1,2,3,4
            """)
            ),
        },
        "application_contract": {
            "scope": "Only these two registered service processes belong to the test.",
            "reconfiguration": "A corrected config version must be acknowledged by both services before the executor requests pool eviction. Eviction rejects a stale version or a config that still enables the per-request SET.",
            "recovery_proof": "Require sustained tagged checkout commits and exact independent table reconciliation. A correct proposal alone does not establish recovery.",
        },
    }
    probe_path = OUT / "latest-checkout-probe.json"
    if probe_path.exists():
        output["independent_checkout_probe"] = json.loads(probe_path.read_text())
    path = OUT / f"{label}.json"
    path.write_text(json.dumps(output, indent=2, default=str) + "\n")
    return output


if __name__ == "__main__":
    print(json.dumps(observe(), indent=2, default=str))
