"""Control only the dedicated temporary Midweek worker, retaining SSM receipts."""

import argparse
import hashlib
import json
import shlex
import time
from datetime import UTC, datetime

from runtime_config import HERE, OUT, REMOTE, env, plan, session

ssm = session.client("ssm")
data_api = session.client("rds-data")


def execute(commands, label, timeout=120):
    command = ssm.send_command(
        InstanceIds=[plan["runner_id"]],
        DocumentName="AWS-RunShellScript",
        Parameters={"commands": ["set -eu", *commands], "executionTimeout": [str(timeout)]},
        TimeoutSeconds=timeout,
        Comment="DAT432 isolated Midweek " + label,
    )["Command"]["CommandId"]
    print(json.dumps({"phase": label, "command": command}), flush=True)
    until = time.monotonic() + timeout + 15
    while time.monotonic() < until:
        try:
            result = ssm.get_command_invocation(CommandId=command, InstanceId=plan["runner_id"])
        except ssm.exceptions.InvocationDoesNotExist:
            time.sleep(1)
            continue
        if result["Status"] not in ("Pending", "InProgress", "Delayed"):
            (OUT / f"ssm-{label}-{command}.json").write_text(
                json.dumps(result, indent=2, default=str)
            )
            print(result["StandardOutputContent"], flush=True)
            if result["Status"] != "Success":
                print(result["StandardErrorContent"], flush=True)
                raise RuntimeError(f"SSM {label}: {result['Status']}")
            return result["StandardOutputContent"]
        time.sleep(2)
    raise TimeoutError(label)


def setup():
    proxy = session.client("rds").describe_db_proxies(DBProxyName=plan["proxy_name"])["DBProxies"][
        0
    ]
    runtime = {
        "endpoint": proxy["Endpoint"],
        "database": env["AURORA_DATABASE"],
        "secret": env["AURORA_SECRET_ARN"],
        "region": env["AWS_REGION"],
        "run": "midweek-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
    }
    (OUT / "runtime.json").write_text(json.dumps(runtime, indent=2) + "\n")
    source = (HERE / "MidweekWorker.java").read_bytes()
    bundle = json.loads((OUT / "bundle.json").read_text())
    commands = [
        f"install -d -m 700 {REMOTE}",
        f"cd {REMOTE}",
        f"aws s3 cp s3://{bundle['bucket']}/{bundle['key']} workload.tar.gz --region {env['AWS_REGION']} --only-show-errors",
        f"printf '%s\\n' {shlex.quote(bundle['sha256'] + '  workload.tar.gz')} | sha256sum -c -",
        "tar -xzf workload.tar.gz",
    ]
    commands += [
        "javac -cp '*' MidweekWorker.java CheckoutProbe.java TrafficDrainCheck.java",
        "java -cp '.:*' TrafficDrainCheck",
        "command -v aws",
    ]
    execute(commands, "compile", timeout=180)
    code = """
import json, subprocess, pathlib, os, sys
data=json.loads(sys.argv[1])
secret=json.loads(json.loads(subprocess.check_output([
    'aws','secretsmanager','get-secret-value','--secret-id',data['secret'],
    '--region',data['region'],'--output','json']))['SecretString'])
def escape(value):
    return str(value).replace('\\\\','\\\\\\\\').replace('\\n','\\\\n').replace('\\r','\\\\r').replace('=','\\\\=').replace(':','\\\\:').replace(' ','\\\\ ')
for name,port,pool,workers in [('a',18081,24,24),('b',18082,8,24)]:
    values={'url':'jdbc:postgresql://'+data['endpoint']+':5432/'+data['database'],
      'user':secret['username'],'password':secret['password'],
      'service':{'a':'menu-app-service','b':'checkout-service'}[name],'run':data['run'],'port':port,
      'poolSize':pool,'workers':workers,'events':'events-'+name+'.jsonl','rootCert':'rds-ca.pem'}
    path=pathlib.Path('worker-'+name+'.properties')
    path.write_text(''.join(k+'='+escape(v)+'\\n' for k,v in values.items()))
    os.chmod(path,0o600)
print('Wrote private runtime properties; secret values omitted.')
"""
    command = "python3 -c " + shlex.quote(code) + " " + shlex.quote(json.dumps(runtime))
    execute([f"cd {REMOTE}", command], "configure")
    (OUT / "workload-identity.json").write_text(
        json.dumps(
            {
                "java_source_sha256": hashlib.sha256(source).hexdigest(),
                "dependency_manifest_sha256": hashlib.sha256(
                    (OUT / "dependencies.json").read_bytes()
                ).hexdigest(),
                "hikari_connection_timeout_ms": 2000,
                "proxy_borrow_timeout_seconds": 10,
                "redundant_set": "SET statement_timeout = '5s'",
                "scope": "Two independent Java service processes on one workshop runner; test-only tagged order table.",
            },
            indent=2,
        )
        + "\n"
    )


def sql(statement, parameters=None):
    return data_api.execute_statement(
        resourceArn=env["AURORA_CLUSTER_ARN"],
        secretArn=env["AURORA_SECRET_ARN"],
        database=env["AURORA_DATABASE"],
        sql=statement,
        includeResultMetadata=True,
        parameters=parameters or [],
    )


def start():
    # The schema is an experiment-owned namespace, never an existing event table.
    sql("CREATE SCHEMA midweek")
    sql("""CREATE TABLE midweek.checkout_orders (
        order_id text PRIMARY KEY, run_id text NOT NULL, service text NOT NULL,
        version int NOT NULL, redundant_set boolean NOT NULL,
        committed_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
    execute(
        [
            f"cd {REMOTE}",
            "test ! -e worker-a.pid && test ! -e worker-b.pid",
            "nohup timeout --signal=TERM 1800 java -Xmx192m -cp '.:*' MidweekWorker worker-a.properties > worker-a.log 2>&1 < /dev/null &",
            "echo $! > worker-a.pid",
            "nohup timeout --signal=TERM 1800 java -Xmx192m -cp '.:*' MidweekWorker worker-b.properties > worker-b.log 2>&1 < /dev/null &",
            "echo $! > worker-b.pid",
        ],
        "start",
    )


def status(label):
    text = execute(
        [
            "curl --fail --silent --show-error http://127.0.0.1:18081/status",
            "printf '\\n'",
            "curl --fail --silent --show-error http://127.0.0.1:18082/status",
            "printf '\\n'",
        ],
        label,
    )
    results = [json.loads(line) for line in text.splitlines() if line]
    (OUT / f"status-{label}.json").write_text(json.dumps(results, indent=2) + "\n")
    return results


def control(action, version, services):
    commands = []
    for name in services:
        port = 18081 if name == "a" else 18082
        commands += [
            f"curl --fail --silent --show-error -X POST --data {shlex.quote(action + ' ' + str(version))} http://127.0.0.1:{port}/control",
            "printf '\\n'",
        ]
    return execute(commands, f"{action}-{version}-{services}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["setup", "start", "status", "bad", "good", "evict"])
    p.add_argument("--version", type=int, default=1)
    p.add_argument("--services", choices=["a", "b", "ab"], default="ab")
    p.add_argument("--label", default=datetime.now(UTC).strftime("%H%M%S"))
    a = p.parse_args()
    if a.action == "setup":
        setup()
    elif a.action == "start":
        start()
    elif a.action == "status":
        status(a.label)
    else:
        control(a.action, a.version, a.services)


if __name__ == "__main__":
    main()
