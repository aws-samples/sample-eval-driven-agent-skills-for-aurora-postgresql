"""Install and operate persistent Hikari services without continuous synthetic traffic."""

import argparse
import json
import shlex
from datetime import UTC, datetime

from checks import require
from remote_midweek import OUT, REMOTE, execute, status
from runtime_config import config, plan, session

UNITS = ["dat432-midweek@a.service", "dat432-midweek@b.service"]


def pause():
    """Prevent automatic restarts from competing with the experiment controller."""
    execute(["systemctl stop " + " ".join(UNITS)], "persistent-pause", timeout=60)


def install():
    require(config.get("lifecycle") == "persistent", "Explicit persistent lifecycle is required.")
    preparation = """
import pathlib,os,uuid
import sys
name=sys.argv[1]
if name not in ('a','b'): raise ValueError('Unknown service')
root=pathlib.Path('/opt/dat432-v2-midweek')
run=(root/'standby-run').read_text().strip()
target=root/'runs'/(run+'-'+name+'-'+uuid.uuid4().hex)
target.mkdir(parents=True,mode=0o700)
p=root/('worker-'+name+'.properties')
lines=[x for x in p.read_text().splitlines()
       if not x.startswith(('initialRedundantSet=','initialVersion=','appendEvents='))]
lines=[('run='+run if x.startswith('run=') else 'workers=0' if x.startswith('workers=')
        else 'events='+str(target/('events-'+name+'.jsonl')) if x.startswith('events=') else x)
       for x in lines]
lines+=['initialRedundantSet=false','initialVersion=0','appendEvents=false']
p.write_text('\\n'.join(lines)+'\\n');os.chmod(p,0o600)
for namepart,dest in [('events-'+name+'.jsonl',target/('events-'+name+'.jsonl')),
                      ('worker-'+name+'.log',target/('worker-'+name+'.log'))]:
    pointer=root/namepart
    if pointer.is_symlink(): pointer.unlink()
    elif pointer.exists(): pointer.rename(target/('prior-'+namepart))
    pointer.symlink_to(dest)
"""
    unit = f"""[Unit]
Description=DAT432 persistent Hikari pool %i
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=120
StartLimitBurst=5

[Service]
Type=simple
WorkingDirectory={REMOTE}
ExecStartPre=/usr/bin/python3 {REMOTE}/prepare-standby.py %i
ExecStart=/usr/bin/java -Xmx192m -cp .:* MidweekWorker {REMOTE}/worker-%i.properties
ExecStartPost=/bin/sh -c 'echo $MAINPID > {REMOTE}/worker-%i.pid'
Restart=on-failure
RestartSec=5
TimeoutStopSec=45
UMask=0077
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""
    writer = """
import pathlib,sys,os
p=pathlib.Path(sys.argv[1]);p.write_text(sys.argv[2]);os.chmod(p,int(sys.argv[3],8))
"""
    commands = [
        "python3 -c "
        + shlex.quote(writer)
        + " "
        + shlex.quote(path)
        + " "
        + shlex.quote(body)
        + " "
        + mode
        for path, body, mode in [
            (REMOTE + "/prepare-standby.py", preparation, "700"),
            ("/etc/systemd/system/dat432-midweek@.service", unit, "644"),
        ]
    ]
    execute(
        [*commands, "systemctl daemon-reload", "systemctl enable " + " ".join(UNITS)],
        "persistent-install",
    )
    cf = session.client("cloudformation")
    cf.update_termination_protection(EnableTerminationProtection=True, StackName=plan["stack_name"])
    stack = cf.describe_stacks(StackName=plan["stack_name"])["Stacks"][0]
    tags = {t["Key"]: t["Value"] for t in stack["Tags"]}
    tags.update(Lifecycle="Persistent", Purpose="RepeatableMidweekExperiments")
    cf.update_stack(
        StackName=plan["stack_name"],
        UsePreviousTemplate=True,
        Capabilities=["CAPABILITY_IAM"],
        Tags=[{"Key": k, "Value": v} for k, v in tags.items()],
    )
    bucket = json.loads((OUT / "bundle.json").read_text())["bucket"]
    session.client("s3").put_bucket_tagging(
        Bucket=bucket,
        Tagging={
            "TagSet": [
                {"Key": "Project", "Value": "DAT432-V2-Spike"},
                {"Key": "Lifecycle", "Value": "Persistent"},
            ]
        },
    )
    (OUT / "persistent-install.json").write_text(
        json.dumps(
            {
                "installed_at": datetime.now(UTC).isoformat(),
                "units": UNITS,
                "stack_termination_protection": True,
                "lifecycle": "persistent",
            },
            indent=2,
        )
        + "\n"
    )


def standby():
    """Create healthy idle pools; preserve all experiment histories."""
    require(config.get("lifecycle") == "persistent", "Explicit persistent lifecycle is required.")
    pause()
    from repeat_midweek import stop

    stop("persistent-stop-prior-workers")
    run = "standby-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    execute(
        [
            "printf '%s\\n' " + shlex.quote(run) + " > " + REMOTE + "/standby-run",
            "systemctl start " + " ".join(UNITS),
        ],
        "persistent-start",
        timeout=90,
    )
    wait = """
import time,urllib.request
for attempt in range(45):
    try:
        for port in [18081,18082]:
            with urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/status',timeout=2) as r:
                r.read()
        break
    except OSError: time.sleep(1)
else: raise RuntimeError('Persistent Hikari services did not become ready')
"""
    execute(["python3 -c " + shlex.quote(wait)], "persistent-wait", timeout=60)
    states = status("persistent-ready")
    require(
        len(states) == 2 and all(s["run_id"] == run and not s["redundant_set"] for s in states),
        "Standby services did not acknowledge the healthy configuration.",
    )
    (OUT / "persistent-ready.json").write_text(
        json.dumps(
            {
                "checked_at": datetime.now(UTC).isoformat(),
                "status": "READY",
                "synthetic_traffic_workers": 0,
                "services": states,
            },
            indent=2,
        )
        + "\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["install", "standby", "pause", "status"])
    args = parser.parse_args()
    if args.action == "install":
        install()
    elif args.action == "standby":
        standby()
    elif args.action == "pause":
        pause()
    else:
        status("persistent-status")


if __name__ == "__main__":
    main()
