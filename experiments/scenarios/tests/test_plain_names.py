"""The plain-name mapping renames identifiers and nothing else."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "workshop/exercises"))
from plain_names import plain


def test_identifiers_are_renamed_in_nested_strings_and_values_stay():
    value = {
        "dat432-v2-order-a": 3,
        "rows": [
            {"application_name": "dat432-v2-order-b", "count": 7, "ok": False},
            "proxy dat432-v2-midweek-comparison borrow timeout 120 s",
            "dat432_week_checkout_friday and dat432_v2_week.orders",
        ],
        "none": None,
    }
    assert plain(value) == {
        "dat432-v2-order-a": 3,
        "rows": [
            {"application_name": "checkout-service", "count": 7, "ok": False},
            "proxy midweek-proxy borrow timeout 120 s",
            "checkout_friday and weekend.orders",
        ],
        "none": None,
    }


def test_midweek_configuration_fields_become_version_and_other_labs_keep_theirs():
    recorded = {
        "services": [{"config_generation": 1, "redundant_set": True}],
        "window": {"generations": [0, 1]},
        "rows": [{"generation": 1}],
    }
    assert plain(recorded, "midweek") == {
        "services": [{"config_version": 1, "redundant_set": True}],
        "window": {"versions": [0, 1]},
        "rows": [{"version": 1}],
    }
    assert plain(recorded, "superbowl") == recorded
    assert plain(recorded) == recorded


def test_longer_names_win_over_their_prefixes():
    assert plain("dat432-v2-checkout-probe dat432_v2_midweek") == "checkout-probe midweek"
