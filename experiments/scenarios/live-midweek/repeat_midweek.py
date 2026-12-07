"""Run five declared cycles on the explicitly configured test environment."""

import hashlib
import json
import shlex
import subprocess
import sys
import time
import traceback
import uuid
from datetime import UTC, datetime
from pathlib import Path

from checks import (
    graceful_processes,
    healthy_window,
    order_reconciliation,
    positive_writer_pinning,
    recovery_acknowledgements,
    require,
)
from observe_midweek import observe, rows
from remote_midweek import HERE, OUT, REMOTE, control, execute, plan, session, sql, status

PROTOCOL = {
    "protocol_version": 5,
    "shutdown": "Stop new requests and drain in-flight client receipts before pool closure. Every process must retain a completed drain receipt.",
    "recovery_config_selection": "The worker selects its active config after connection acquisition, preventing a queued request from applying a stale SET to a replacement connection.",
    "scheduled_cycles": 5,
    "agent_cycles": [1, 3, 5],
    "independence": "Stop both JVMs, use fresh Hikari pools and run IDs before every cycle. Roll service A once to deploy the fault. Same Proxy and database.",
    "healthy": {
        "warm_seconds": 45,
        "measurement_seconds": 60,
        "minimum_commits_per_service": 1000,
        "minimum_success_ratio": 0.99,
    },
    "fault": {
        "only_service_a_enables_redundant_set": True,
        "deployment_warmup": "Restart A and lease every pooled client before applying the released SET concurrently. This makes connection coverage explicit; normal low-load reuse alone is insufficient.",
        "settle_seconds": 120,
        "measurement_seconds": 60,
        "minimum_b_error_ratio": 0.95,
        "minimum_b_attempts": 100,
        "independent_probe": "ERROR and zero rows",
        "metric": "Positive writer session-pinning sample after fault start; do not interpret missing points as zero.",
    },
    "recovery": {
        "version": 2,
        "acknowledge_both_before_eviction": True,
        "settle_seconds": 30,
        "measurement_seconds": 60,
        "minimum_commits_per_service": 1000,
        "minimum_success_ratio": 0.99,
        "independent_probe": "COMMITTED and exactly one row",
    },
    "ledger": "Exact set equality of client COMMITTED IDs and independently queried database IDs for closed versions 0, 1, 2; ERROR IDs absent.",
    "durable_recovery": "Restart service A without changing its configuration file; require version 2 with SET disabled and another independently reconciled checkout.",
    "close_version": 3,
    "drain_seconds": 25,
    "worker_lifetime_seconds": 1200,
    "per_agent_budget": {
        "seconds": 240,
        "tool_calls": 12,
        "model_turns": 8,
        "tokens_per_turn": 3000,
    },
    "retain": "All scheduled trials, setup errors, raw client logs, observations, agent calls, and receipts. No replacement trials in this batch.",
    "failure": "A mechanical failure fails that cycle. Restore or stop both services before continuing. Stop the batch if safe teardown fails.",
    "scope": "Isolated live Java/RDS Proxy workload. No storefront, managed AgentCore, or Workshop Studio certification.",
}


def initialize(prefix="repeat", protocol=None):
    """Declare a batch before any workload or model invocation."""
    global BATCH, summary
    BATCH = OUT / (prefix + "-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"))
    BATCH.mkdir()
    (BATCH / "protocol.json").write_text(json.dumps(protocol or PROTOCOL, indent=2) + "\n")
    (BATCH / "controller.py").write_bytes(Path(__file__).read_bytes())
    (BATCH / "identities.json").write_text(
        json.dumps(
            {
                "controller_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "worker_sha256": hashlib.sha256(
                    (HERE / "MidweekWorker.java").read_bytes()
                ).hexdigest(),
                "probe_sha256": hashlib.sha256(
                    (HERE / "CheckoutProbe.java").read_bytes()
                ).hexdigest(),
                "agent_runner_sha256": hashlib.sha256(
                    (HERE / "investigate_midweek.py").read_bytes()
                ).hexdigest(),
                "observer_sha256": hashlib.sha256(
                    (HERE / "observe_midweek.py").read_bytes()
                ).hexdigest(),
                "checks_sha256": hashlib.sha256((HERE / "checks.py").read_bytes()).hexdigest(),
                "runtime_config_sha256": hashlib.sha256(
                    (HERE / "runtime_config.py").read_bytes()
                ).hexdigest(),
            },
            indent=2,
        )
        + "\n"
    )
    summary = {"created_at": datetime.now(UTC).isoformat(), "status": "RUNNING", "cycles": []}


def save():
    (BATCH / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")


def emit(phase, **kw):
    record = {"at": datetime.now(UTC).isoformat(), "phase": phase, **kw}
    print(json.dumps(record), flush=True)
    with (BATCH / "progress.jsonl").open("a") as stream:
        stream.write(json.dumps(record) + "\n")


def pause(seconds, label):
    until = time.monotonic() + seconds
    emit(label, waiting_seconds=seconds)
    while time.monotonic() < until:
        time.sleep(min(15, until - time.monotonic()))


def remote_python(code, arguments, label, timeout=120):
    return execute(
        [
            f"cd {REMOTE}",
            "python3 -c " + shlex.quote(code) + " " + " ".join(map(shlex.quote, arguments)),
        ],
        label,
        timeout=timeout,
    )


def stop(label):
    remote_python(
        """
import pathlib,os,signal,time,socket
owned=[]
for name in ['a','b']:
    p=pathlib.Path('worker-'+name+'.pid')
    if not p.exists(): continue
    pid=int(p.read_text())
    cmd=pathlib.Path('/proc/'+str(pid)+'/cmdline')
    if cmd.exists() and b'MidweekWorker' in cmd.read_bytes():
        owned.append(pid)
        os.kill(pid,signal.SIGTERM)
for attempt in range(60):
    connected=[]
    for port in [18081,18082]:
        with socket.socket() as s:
            s.settimeout(.25); connected.append(s.connect_ex(('127.0.0.1',port))==0)
    alive=[pid for pid in owned if pathlib.Path('/proc/'+str(pid)+'/cmdline').exists()
           and pathlib.Path('/proc/'+str(pid)+'/cmdline').read_bytes()]
    if not any(connected) and not alive: break
    time.sleep(1)
else: raise RuntimeError('Worker ports remain open after bounded shutdown')
print('Both dedicated worker ports are closed.')
""",
        [],
        label,
        90,
    )


def archive(destination, label):
    bundle = json.loads((OUT / "bundle.json").read_text())
    key = "receipts/" + destination + ".tar.gz"
    text = remote_python(
        """
import pathlib,tarfile,subprocess,hashlib,json,sys
archive=pathlib.Path('/tmp/dat432-midweek-receipt.tar.gz')
with tarfile.open(archive,'w:gz') as tar:
    for name in ['events-a.jsonl','events-b.jsonl','worker-a.log','worker-b.log']:
        p=pathlib.Path(name)
        if p.exists(): tar.add(p.resolve(),arcname=name)
subprocess.run(['aws','s3','cp',str(archive),sys.argv[1],'--region',sys.argv[2],'--only-show-errors'],check=True)
print(json.dumps({'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'bytes':archive.stat().st_size}))
""",
        [f"s3://{bundle['bucket']}/{key}", plan["region"]],
        label,
        120,
    )
    receipt = json.loads(text)
    path = BATCH / (label + ".tar.gz")
    session.client("s3").download_file(bundle["bucket"], key, str(path))
    require(
        hashlib.sha256(path.read_bytes()).hexdigest() == receipt["sha256"],
        "Required experiment condition was not met",
    )
    return path, receipt


def fresh_start(run_id, number):
    remote_python(
        """
import pathlib,json,subprocess,os,sys
run=sys.argv[1]
root=pathlib.Path.cwd()
target=root/'runs'/run
target.mkdir(parents=True,exist_ok=False,mode=0o700)
for name in ['a','b']:
    for suffix in ['events-'+name+'.jsonl','worker-'+name+'.log','worker-'+name+'.pid']:
        p=root/suffix
        if p.exists() or p.is_symlink():
            if p.is_symlink() or suffix.endswith('.pid'): p.unlink()
            else:
                backup=root/'history-initial'
                backup.mkdir(exist_ok=True)
                p.rename(backup/suffix)
    p=root/('worker-'+name+'.properties')
    lines=p.read_text().splitlines()
    lines=[x for x in lines if not x.startswith(('initialRedundantSet=','initialVersion=','appendEvents='))]
    lines=[('run='+run if x.startswith('run=') else 'workers=24' if x.startswith('workers=') else 'events='+str(target/('events-'+name+'.jsonl')) if x.startswith('events=') else x) for x in lines]
    lines+=['initialRedundantSet=false','initialVersion=0','appendEvents=false']
    p.write_text('\\n'.join(lines)+'\\n'); os.chmod(p,0o600)
    log=target/('worker-'+name+'.log')
    proc=subprocess.Popen(['timeout','--signal=TERM','1200','java','-Xmx192m','-cp','.:*','MidweekWorker',str(p)],
       stdin=subprocess.DEVNULL,stdout=log.open('w'),stderr=subprocess.STDOUT,start_new_session=True)
    (root/('worker-'+name+'.pid')).write_text(str(proc.pid))
    (root/('worker-'+name+'.log')).symlink_to(log)
    (root/('events-'+name+'.jsonl')).symlink_to(target/('events-'+name+'.jsonl'))
print(json.dumps({'run_id':run,'fresh_processes':True}))
""",
        [run_id],
        f"cycle-{number}-start",
    )
    # A fresh probe must never be confused with a previous cycle's probe.
    (OUT / "latest-checkout-probe.json").unlink(missing_ok=True)


def restart_service(cycle, phase):
    """A real rolling restart exercises each client under the released config."""
    text = remote_python(
        """
import json,pathlib,subprocess,os,sys,signal,time,socket,urllib.request
run=sys.argv[1]
inject=sys.argv[2]=='inject'
expected_before=0 if inject else 2
expected_after=1 if inject else 2
with urllib.request.urlopen('http://127.0.0.1:18081/status',timeout=5) as response:
    before=json.load(response)
if before['run_id']!=run or before['config_version']!=expected_before or before['redundant_set']:
    raise RuntimeError('Unexpected pre-deployment service identity or configuration')
pid=int(pathlib.Path('worker-a.pid').read_text())
cmd=pathlib.Path('/proc/'+str(pid)+'/cmdline')
if not cmd.exists() or b'MidweekWorker' not in cmd.read_bytes():
    raise RuntimeError('PID is not the dedicated service process')
os.kill(pid,signal.SIGTERM)
for attempt in range(60):
    with socket.socket() as sock:
        sock.settimeout(.25)
        connected=sock.connect_ex(('127.0.0.1',18081))==0
    try: alive=bool(cmd.read_bytes())
    except FileNotFoundError: alive=False
    if not connected and not alive: break
    time.sleep(1)
else: raise RuntimeError('Service A did not stop before deployment')
properties=pathlib.Path('worker-a.properties')
if inject:
    lines=[x for x in properties.read_text().splitlines()
           if not x.startswith(('initialRedundantSet=','initialVersion=','appendEvents='))]
    lines+=['initialRedundantSet=true','initialVersion=1','appendEvents=true']
    properties.write_text('\\n'.join(lines)+'\\n')
    os.chmod(properties,0o600)
process=subprocess.Popen(
    ['timeout','--signal=TERM','1200','java','-Xmx192m','-cp','.:*','MidweekWorker',str(properties)],
    stdin=subprocess.DEVNULL,stdout=pathlib.Path('worker-a.log').open('a'),
    stderr=subprocess.STDOUT,start_new_session=True)
pathlib.Path('worker-a.pid').write_text(str(process.pid))
for attempt in range(90):
    if process.poll() is not None:
        raise RuntimeError('Released service exited; inspect retained worker log')
    try:
        with urllib.request.urlopen('http://127.0.0.1:18081/status',timeout=2) as response:
            after=json.load(response)
        if after['run_id']!=run or after['config_version']!=expected_after or after['redundant_set']!=inject:
            raise RuntimeError('Released service identity or configuration differs')
        if after['release_warmup']['status']!=('COMPLETED' if inject else 'NOT_RUN'):
            raise RuntimeError('Released client warm-up did not complete')
        if after['process_id']==before['process_id']:
            raise RuntimeError('Service did not start a fresh process')
        print(json.dumps({'before':before,'after':after}))
        break
    except (OSError,TimeoutError):
        time.sleep(1)
else: raise RuntimeError('Released service did not become available within its deadline')
""",
        [cycle["run_id"], phase],
        f"cycle-{cycle['number']}-{phase}-restart",
        timeout=180,
    )
    receipt = json.loads(text)
    (
        Path(cycle["directory"])
        / ("deployment.json" if phase == "inject" else "recovery-restart.json")
    ).write_text(json.dumps(receipt, indent=2) + "\n")
    cycle["deployment" if phase == "inject" else "recovery_restart"] = receipt


def probe(cycle, phase, version):
    order = f"probe-{cycle['number']}-{phase}-" + uuid.uuid4().hex
    raw = execute(
        [f"cd {REMOTE}", f"java -cp '.:*' CheckoutProbe worker-a.properties {order} {version}"],
        f"cycle-{cycle['number']}-probe-{phase}",
        timeout=60,
    )
    result = json.loads(raw.strip())
    result["independent_committed_rows"] = rows(
        sql(
            "SELECT count(*)::int AS count FROM midweek.checkout_orders WHERE order_id=:order_id",
            [{"name": "order_id", "value": {"stringValue": order}}],
        )
    )[0]["count"]
    (Path(cycle["directory"]) / f"probe-{phase}.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    (OUT / "latest-checkout-probe.json").write_text(json.dumps(result, indent=2) + "\n")
    cycle.setdefault("probes", {})[phase] = result
    return result


def observation(cycle, phase):
    evidence = observe()
    (Path(cycle["directory"]) / f"{phase}.json").write_text(
        json.dumps(evidence, indent=2, default=str) + "\n"
    )
    cycle.setdefault("windows", {})[phase] = evidence["recent_client_window"]
    save()
    return evidence


def require_healthy(evidence, phase):
    healthy_window(evidence["recent_client_window"]["services"], 0 if phase == "healthy" else 2)


def reconcile(cycle, archive_path):
    import tarfile

    committed, errors = set(), set()
    lifecycle = []
    with tarfile.open(archive_path) as tar:
        for name in ["events-a.jsonl", "events-b.jsonl"]:
            stream = tar.extractfile(name)
            require(stream is not None, "Required experiment condition was not met")
            for line in stream:
                event = json.loads(line)
                if event.get("type") in ("process_start", "traffic_drained"):
                    lifecycle.append(event)
                if event.get("type") != "checkout" or event["version"] > 2:
                    continue
                target = committed if event["outcome"] == "COMMITTED" else errors
                require(
                    event["order_id"] not in committed and event["order_id"] not in errors,
                    "Duplicate client result ID",
                )
                target.add(event["order_id"])
    for result in cycle.get("probes", {}).values():
        (committed if result["outcome"] == "COMMITTED" else errors).add(result["order_id"])
    database_ids = set()
    last = ""
    while True:
        # IDs contain only the validated alphanumeric run prefix and hyphens.
        result = rows(
            sql(
                "SELECT order_id FROM midweek.checkout_orders "
                "WHERE run_id=:run_id AND version<=2 AND order_id>:last_id "
                "ORDER BY order_id LIMIT 500",
                [
                    {"name": "run_id", "value": {"stringValue": cycle["run_id"]}},
                    {"name": "last_id", "value": {"stringValue": last}},
                ],
            )
        )
        if not result:
            break
        page = [row["order_id"] for row in result]
        database_ids.update(page)
        last = page[-1]
    result = order_reconciliation(committed, errors, database_ids)
    result["process_drains"] = graceful_processes(lifecycle)
    result["scope"] = "Closed versions 0, 1, 2, including all four independent probes."
    for name, ids in [
        ("client-committed-ids", committed),
        ("client-error-ids", errors),
        ("database-ids", database_ids),
    ]:
        (Path(cycle["directory"]) / (name + ".txt")).write_text("\n".join(sorted(ids)) + "\n")
    (Path(cycle["directory"]) / "ledger-reconciliation.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    cycle["ledger"] = result
    require(result["exact_set_equality"] and not result["error_ids_committed"], result)


def main():
    initialize()
    save()
    emit("batch-start", directory=str(BATCH), protocol=PROTOCOL)
    # Retain the initial calibration run before replacing root log pointers.
    stop("calibration-stop")
    initial, receipt = archive(BATCH.name + "/prior-run", "calibration-archive")
    summary["initial_calibration_archive"] = {"path": str(initial), **receipt}
    save()

    for number in range(1, 6):
        run_id = "repeat-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + f"-c{number}"
        directory = BATCH / f"cycle-{number}"
        directory.mkdir()
        cycle = {
            "number": number,
            "run_id": run_id,
            "directory": str(directory),
            "status": "RUNNING",
            "started_at": datetime.now(UTC).isoformat(),
        }
        summary["cycles"].append(cycle)
        save()
        emit("cycle-start", cycle=number)
        try:
            fresh_start(run_id, number)
            pause(105, f"cycle-{number}-healthy-warm-and-measure")
            healthy = observation(cycle, "healthy")
            require_healthy(healthy, "healthy")
            p = probe(cycle, "healthy", 0)
            require(p["outcome"] == "COMMITTED" and p["independent_committed_rows"] == 1, p)
            emit("healthy-pass", cycle=number)

            cycle["fault_started_at"] = datetime.now(UTC).isoformat()
            restart_service(cycle, "inject")
            pause(120, f"cycle-{number}-fault-settle-and-measure")
            incident = observation(cycle, "incident")
            victim = next(
                s
                for s in incident["recent_client_window"]["services"]
                if s["service"] == "checkout-service"
            )
            require(
                victim["attempts"] >= 100 and victim["errors"] / victim["attempts"] >= 0.95, victim
            )
            pins = next(
                s
                for s in incident["proxy"]["metrics"]
                if s["metric"]["Metric"]["MetricName"]
                == "DatabaseConnectionsCurrentlySessionPinned"
            )
            positive = positive_writer_pinning(
                pins, cycle["fault_started_at"], incident["captured_at"]
            )
            p = probe(cycle, "incident", 1)
            require(p["outcome"] == "ERROR" and p["independent_committed_rows"] == 0, p)
            emit("incident-pass", cycle=number, victim=victim, pinned=positive[-1])

            if number in PROTOCOL["agent_cycles"]:
                before = set(OUT.glob("upstream-baseline-*"))
                emit("agent-start", cycle=number)
                with (directory / "agent-launch-console.txt").open("w") as console:
                    subprocess.run(  # noqa: S603 - fixed local runner, no shell
                        [sys.executable, str(HERE / "investigate_midweek.py")],
                        stdout=console,
                        stderr=subprocess.STDOUT,
                        timeout=270,
                    )
                created = sorted(set(OUT.glob("upstream-baseline-*")) - before)
                require(len(created) == 1, created)
                cycle["agent_directory"] = str(created[0])
                cycle["agent_report"] = json.loads((created[0] / "report.json").read_text())
                emit("agent-finished", cycle=number, status=cycle["agent_report"]["status"])
                save()

            control("good", 2, "ab")
            states = status(f"cycle-{number}-recovery-ack")
            recovery_acknowledgements(states, 2, run_id)
            (directory / "recovery-ack.json").write_text(json.dumps(states, indent=2) + "\n")
            cycle["recovery_acknowledged_at"] = datetime.now(UTC).isoformat()
            control("evict", 2, "ab")
            cycle["recovery_evicted_at"] = datetime.now(UTC).isoformat()
            pause(90, f"cycle-{number}-recovery-settle-and-measure")
            recovered = observation(cycle, "recovered")
            require_healthy(recovered, "recovered")
            p = probe(cycle, "recovered", 2)
            require(p["outcome"] == "COMMITTED" and p["independent_committed_rows"] == 1, p)
            restart_service(cycle, "recovery")
            pause(10, f"cycle-{number}-recovery-restart-settle")
            p = probe(cycle, "after-restart", 2)
            require(p["outcome"] == "COMMITTED" and p["independent_committed_rows"] == 1, p)
            emit("recovery-pass", cycle=number)
            control("good", 3, "ab")
            pause(25, f"cycle-{number}-close-versions")
            cycle["mechanical_status"] = "PASS"
        except Exception as exc:
            cycle["mechanical_status"] = "FAIL"
            cycle["error"] = f"{type(exc).__name__}: {exc}"
            (directory / "error.txt").write_text(traceback.format_exc())
            emit("cycle-failed", cycle=number, error=cycle["error"])
        finally:
            try:
                stop(f"cycle-{number}-stop")
                path, receipt = archive(BATCH.name + f"/cycle-{number}", f"cycle-{number}-archive")
                cycle["archive"] = {"path": str(path), **receipt}
                if cycle["mechanical_status"] == "PASS":
                    reconcile(cycle, path)
                    cycle["status"] = "PASS"
                else:
                    cycle["status"] = "FAIL"
            except Exception as exc:
                cycle["status"] = "FAIL"
                cycle["teardown_or_reconciliation_error"] = f"{type(exc).__name__}: {exc}"
                summary["status"] = "STOPPED"
                save()
                raise
            cycle["finished_at"] = datetime.now(UTC).isoformat()
            save()
        emit("cycle-finished", cycle=number, status=cycle["status"])
        pause(15, f"cycle-{number}-connections-drain")

    summary["status"] = "PASS" if all(c["status"] == "PASS" for c in summary["cycles"]) else "FAIL"
    summary["finished_at"] = datetime.now(UTC).isoformat()
    save()
    emit("batch-finished", status=summary["status"], directory=str(BATCH))


if __name__ == "__main__":
    main()
