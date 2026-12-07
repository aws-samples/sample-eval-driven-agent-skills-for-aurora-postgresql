"""Every authored Python path uses OS isolation, not just a scrubbed environment."""

import importlib.util
import json
import resource
import socket
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
sys.path.insert(0, str(ROOT / "workshop/live"))
import authored as authored_runner  # noqa: E402
import gate  # noqa: E402
import gate_child  # noqa: E402
import lane  # noqa: E402
import midweek_eval  # noqa: E402
from authored import AUTHORED_ENV, AuthoredTimeout, run_authored  # noqa: E402

CLEAN = "any(name.startswith(('AWS_', 'PG')) for name in os.environ)"


@pytest.fixture(autouse=True)
def operator_credentials(monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "operator-secret")
    monkeypatch.setenv("PGPASSWORD", "operator-password")


def authored(tmp_path, name, function, body):
    path = tmp_path / name
    path.write_text(f"import os\n\ndef {function}(evidence):\n{body}\n")
    return path


def test_runner_passes_only_path(tmp_path):
    path = authored(tmp_path, "evaluator.py", "recovered", f"    return not {CLEAN}")
    assert run_authored(path, "recovered", {}, 10) == {"returned": True}
    assert AUTHORED_ENV == {"PATH": "/usr/bin:/bin"}


def test_runner_reports_raises_non_bools_and_timeouts(tmp_path):
    raising = authored(tmp_path, "raises.py", "recovered", "    raise KeyError('checkout')")
    assert run_authored(raising, "recovered", {}, 10)["raised"] == "KeyError"
    other = authored(tmp_path, "other.py", "recovered", "    return 1")
    assert run_authored(other, "recovered", {}, 10) == {"returned": None}
    looping = authored(tmp_path, "loops.py", "recovered", "    while True:\n        pass")
    with pytest.raises(AuthoredTimeout):
        run_authored(looping, "recovered", {}, 1)


def test_a_result_followed_by_a_nonzero_exit_fails_as_live_recovery_fails_it(tmp_path):
    """Valid output then a failing shutdown: practice and calibration agree with the live run."""
    path = tmp_path / "evaluator.py"
    path.write_text(
        "import atexit, os\n"
        "atexit.register(lambda: os._exit(7))\n\n"
        "def recovered(evidence):\n    return True\n"
    )
    assert run_authored(path, "recovered", {}, 10) == {"failed": "exited with status 7"}
    live = lane._run_evaluator(path, b"{}")  # the live finish's own runner
    assert live == "your recovery check exited with status 7"


def test_a_child_ended_by_a_signal_fails(tmp_path):
    path = tmp_path / "evaluator.py"
    path.write_text(
        "import atexit, os, signal\n"
        "atexit.register(lambda: os.kill(os.getpid(), signal.SIGKILL))\n\n"
        "def recovered(evidence):\n    return True\n"
    )
    assert run_authored(path, "recovered", {}, 10) == {
        "failed": "exited with status 137" if sys.platform == "linux" else "was ended by signal 9"
    }


def test_check_and_submit_run_the_recovery_check_without_credentials(tmp_path):
    folder = tmp_path / "01-midweek-munch"
    folder.mkdir()
    (folder / "SKILL.md").write_text("A skill for the test.\n")
    authored(
        folder,
        "evaluator.py",
        "recovered",
        f"    if {CLEAN}:\n        raise RuntimeError('credentials leaked')\n    return False",
    )
    _, record = gate.run_suite(ROOT, folder, "midweek", "practice", None)
    errors = [row.get("error", "") for row in record["outcomes"]]
    assert not any("leaked" in error for error in errors)
    assert all("error" not in row for row in record["outcomes"])


def test_check_refuses_an_evaluator_without_recovered(tmp_path):
    folder = tmp_path / "01-midweek-munch"
    folder.mkdir()
    (folder / "SKILL.md").write_text("A skill for the test.\n")
    (folder / "evaluator.py").write_text("def other(evidence):\n    return True\n")
    with pytest.raises(ValueError, match="Cannot load your recovery check"):
        gate.run_suite(ROOT, folder, "midweek", "practice", None)


def test_grader_runs_without_credentials(tmp_path):
    path = authored(tmp_path, "grader.py", "confirmed", f"    return not {CLEAN}")
    assert midweek_eval.run_grader(path, {}) is True


def test_finish_runs_the_recovery_check_without_credentials(tmp_path):
    path = authored(tmp_path, "evaluator.py", "recovered", f"    return not {CLEAN}")
    assert lane._run_evaluator(path, json.dumps({}).encode()) == {"returned": True}
    assert lane.EVALUATOR_ENV == AUTHORED_ENV


@pytest.mark.parametrize("function", ["recovered", "confirmed"])
@pytest.mark.parametrize("operation", ["read_secret", "write_host", "rewrite_input", "fork"])
def test_authored_code_cannot_escape_its_execution_view(tmp_path, function, operation):
    secret = tmp_path / "operator-credentials"
    secret.write_text("private-test-value")
    actions = {
        "read_secret": f"open({str(secret)!r}).read()",
        "write_host": f"open({str(secret)!r}, 'w').write('changed')",
        "rewrite_input": "open(__file__, 'w').write('changed')",
        "fork": "os.fork()",
    }
    path = authored(
        tmp_path,
        "evaluator.py",
        function,
        f"    try:\n        {actions[operation]}\n    except OSError:\n        return True\n    return False",
    )
    assert run_authored(path, function, {}, 10) == {"returned": True}
    assert secret.read_text() == "private-test-value"
    assert "def " in path.read_text()


def test_network_namespace_cannot_reach_a_host_service(tmp_path):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        path = authored(
            tmp_path,
            "evaluator.py",
            "recovered",
            f"    import socket\n    try:\n        socket.create_connection(('127.0.0.1', {port}), timeout=1)\n    except OSError:\n        return True\n    return False",
        )
        assert run_authored(path, "recovered", {}, 10) == {"returned": True}
        server.settimeout(0.05)
        with pytest.raises(TimeoutError):
            server.accept()


def test_output_flood_cannot_be_a_success_or_fill_parent_memory(tmp_path):
    path = authored(
        tmp_path, "evaluator.py", "recovered", "    while True:\n        print('x' * 65536)"
    )
    result = run_authored(path, "recovered", {}, 10)
    assert result.get("returned") is not True
    assert "failed" in result or "raised" in result


@pytest.mark.skipif(sys.platform != "linux", reason="Linux workshop memory boundary")
def test_memory_limit_is_hard_and_cannot_be_raised(tmp_path):
    path = authored(
        tmp_path,
        "evaluator.py",
        "recovered",
        "    import resource\n    try:\n        resource.setrlimit(resource.RLIMIT_AS, (2**40, 2**40))\n    except (OSError, ValueError):\n        try:\n            bytearray(2**30)\n        except MemoryError:\n            return True\n    return False",
    )
    assert run_authored(path, "recovered", {}, 10) == {"returned": True}


MIB = 1024 * 1024


def test_linux_memory_limits_fit_a_long_midweek_run_and_stay_hard():
    """Margin for a four-hour Midweek run, and 1 GiB must still fail."""
    limits = gate_child.hard_limits("linux", 30)
    assert 768 * MIB <= limits[resource.RLIMIT_DATA] < 1024 * MIB
    assert limits[resource.RLIMIT_AS] >= 1536 * MIB
    assert limits[resource.RLIMIT_NPROC] == 0
    other = gate_child.hard_limits("darwin", 30)
    assert resource.RLIMIT_DATA not in other and resource.RLIMIT_AS not in other


RUN_UNDER_A_DATA_BOUND = """
import importlib.util, json, resource, sys
resource.setrlimit(resource.RLIMIT_DATA, (int(sys.argv[3]),) * 2)
spec = importlib.util.spec_from_file_location("evaluator", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
with open(sys.argv[2]) as handle:
    evidence = json.load(handle)
sys.exit(0 if module.recovered(evidence) is True else 2)
"""


def fits_a_data_bound(evaluator: Path, evidence: Path, limit: int) -> bool:
    """Whether ``recovered`` on that evidence completes in a plain child bound to ``limit``.

    Any failure other than running out of memory fails the test, so "does not fit" cannot be a
    broken import.
    """
    run = subprocess.run(  # noqa: S603 - a fixed program on files this test wrote
        [sys.executable, "-c", RUN_UNDER_A_DATA_BOUND, str(evaluator), str(evidence), str(limit)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if run.returncode == 0:
        return True
    assert "MemoryError" in run.stderr, run.stderr[-600:]
    return False


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_DATA binds only on Linux")
def test_the_solution_passes_midweek_evidence_for_a_four_hour_run(tmp_path):
    """The lane's evidence shape at the end of a run's four hours, through the child the lane uses.

    800,000 accepted orders is a round figure above four hours at the 15 November walk's rate of
    at least 2,800 a minute. Order IDs are built as ``MidweekWorker.java`` builds them, because
    the child's memory follows their length. A plain child bound to 64 MiB must run out of memory
    on the same run, so a pass shows the plain child's data bound takes effect. In CI on 15
    November a 600,000-order run fitted the earlier 256 MiB bound; the 768 MiB bound is margin.
    """
    orders = [
        f"midweek-20261115T180501Z-3f9a2c1d-checkout-service-{number % 4}-{number}"
        for number in range(800_000)
    ]
    evidence = {
        "configuration": {
            "redundant_setting_removed": True,
            "acknowledged_services": ["menu-app-service", "checkout-service"],
            "connections_recycled": True,
            "restart_verified": True,
        },
        "checkout": {
            "accepted_order_ids": orders,
            "failed_order_ids": [],
            "committed_order_ids": orders,
        },
        "reconciliation": {"passed": True, "accepted": len(orders), "missing": []},
    }
    solution = ROOT / "labs/01-midweek-munch/reference/evaluator.py"
    path = tmp_path / "evaluator.py"
    path.write_bytes(solution.read_bytes())
    saved = tmp_path / "evidence.json"
    saved.write_text(json.dumps(evidence))
    assert not fits_a_data_bound(path, saved, 64 * MIB), "a 64 MiB bound did not bind"
    assert fits_a_data_bound(path, saved, gate_child.DATA_LIMIT_BYTES)
    assert run_authored(path, "recovered", evidence, 30) == {"returned": True}


def load_probe():
    spec = importlib.util.spec_from_file_location(
        "sandbox_probe", ROOT / "scripts/check-python-sandbox.py"
    )
    assert spec and spec.loader
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    return probe


def test_a_failed_sandbox_probe_names_its_cause(tmp_path, monkeypatch, capsys):
    """A launcher that cannot start leaves its own message and the bootstrap's marker."""
    probe = load_probe()
    message = "bwrap: Can't mount proc on /proc: Operation not permitted"

    @contextmanager
    def refusing_launcher(path, function, timeout):
        yield [sys.executable, "-c", f"import sys; sys.exit({message!r})"], tmp_path

    monkeypatch.setattr(authored_runner, "invocation", refusing_launcher)
    monkeypatch.setattr(probe, "invocation", refusing_launcher)
    assert probe.main() == 1
    printed = capsys.readouterr()
    assert "PASS" not in printed.out
    assert f"FAIL valid check and proof import: {probe.MARKER}," in printed.err
    assert "observed: {'failed': 'exited with status 1'}" in printed.err
    assert f"launcher: {message}" in printed.err


def test_a_missing_launcher_is_a_named_failure_not_a_traceback(monkeypatch, capsys):
    probe = load_probe()

    @contextmanager
    def no_launcher(path, function, timeout):
        raise ValueError("Python isolation needs bubblewrap. Ask the facilitator to repair setup.")
        yield

    monkeypatch.setattr(authored_runner, "invocation", no_launcher)
    monkeypatch.setattr(probe, "invocation", no_launcher)
    assert probe.main() == 1
    printed = capsys.readouterr().err
    assert probe.MARKER in printed
    assert printed.count("Python isolation needs bubblewrap.") == 2
