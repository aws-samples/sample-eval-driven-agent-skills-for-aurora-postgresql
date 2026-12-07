"""The app's deadline is each lane's own need, and the worker lifetime is shared.

``workspace_files.DEADLINES`` names, per lab, the last verb that needs part of the worker
lifetime and what it asks of ``require_lifetime`` at its longest. Anything less and the app
would show a time after which that verb already refuses.
"""

import sys
from pathlib import Path

from workshop_backend import lab_actions, live_comparison
from workshop_backend.workspace_files import DEADLINES

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import friday_runtime  # noqa: E402
import lane  # noqa: E402
import midweek_runtime  # noqa: E402
import superbowl_runtime  # noqa: E402


def test_the_backend_and_the_lanes_share_one_worker_lifetime():
    assert live_comparison.LANE_WORKER_LIFETIME_SECONDS == lane.WORKER_LIFETIME_SECONDS


def test_each_deadline_is_that_lanes_longest_need():
    assert DEADLINES == {
        "midweek": (
            "finish",
            midweek_runtime.SETTLE_SECONDS
            + midweek_runtime.WINDOW_SECONDS
            + midweek_runtime.FINISH_MARGIN_SECONDS,
        ),
        "friday": (
            "finish",
            friday_runtime.SETTLE_SECONDS
            + friday_runtime.WINDOW_SECONDS
            + friday_runtime.FINISH_MARGIN_SECONDS,
        ),
        "superbowl": (
            "checkout",
            superbowl_runtime.TICKET_WAIT_SECONDS + superbowl_runtime.PROBE_RESERVED_SECONDS,
        ),
    }


def test_sundays_checkout_binds_before_its_finish():
    """``checkout`` must come before ``finish`` and needs more of the lifetime."""
    checkout = superbowl_runtime.TICKET_WAIT_SECONDS + superbowl_runtime.PROBE_RESERVED_SECONDS
    assert checkout > superbowl_runtime.FINISH_SECONDS


def test_an_app_started_sunday_checkout_ends_before_the_backend_gives_up():
    limit = lab_actions.REGISTRY["superbowl"]["live-checkout"].timeout
    margin = limit - superbowl_runtime.APP_TICKET_WAIT_SECONDS
    assert margin >= 60, "the order itself and the probe's reads need time too"
