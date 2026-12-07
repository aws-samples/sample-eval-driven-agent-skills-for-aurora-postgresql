"""The workshop's plain database names, applied where recorded cases reach a participant.

The recorded cases under ``workshop/skill-study`` keep the course-coded identifiers they were
captured with, because comparisons and locks pin their bytes. Anything copied from them into a
participant's record or take-home kit passes through :func:`plain` first. Only identifiers change.
"""

from __future__ import annotations

import re

PLAIN_NAMES = {
    "dat432-v2-midweek-comparison": "midweek-proxy",
    "dat432-v2-checkout-probe": "checkout-probe",
    "dat432-v2-order-a": "menu-app-service",
    "dat432-v2-order-b": "checkout-service",
    "dat432-week-checkout": "checkout-service",
    "dat432-sunday-checkout": "checkout-service",
    "dat432-orders-consumer": "orders-cdc-consumer",
    "dat432_week_checkout_friday": "checkout_friday",
    "dat432_week_checkout_superbowl": "checkout_sunday",
    "dat432_v2_midweek": "midweek",
    "dat432_v2_week": "weekend",
}

#: Midweek's configuration version was recorded as ``generation``; a live run now reports
#: ``version``, so the recorded field names follow when a Midweek case reaches a participant.
MIDWEEK_FIELDS = {
    "config_generation": "config_version",
    "generations": "versions",
    "generation": "version",
}

_PATTERN = re.compile(
    "|".join(re.escape(name) for name in sorted(PLAIN_NAMES, key=len, reverse=True))
)


def plain(value, lab=None):
    """Return ``value`` with every course-coded identifier in its strings renamed.

    Args:
        value: Any JSON value. Numbers, booleans and structure are left as they are.
        lab: The lab the value was recorded for. For ``midweek`` the recorded configuration
            ``generation`` field names become ``version``; every other key stays as it is.

    Returns:
        A new value of the same shape.
    """
    if isinstance(value, str):
        return _PATTERN.sub(lambda found: PLAIN_NAMES[found.group()], value)
    if isinstance(value, list):
        return [plain(item, lab) for item in value]
    if isinstance(value, dict):
        fields = MIDWEEK_FIELDS if lab == "midweek" else {}
        return {fields.get(key, key): plain(item, lab) for key, item in value.items()}
    return value
