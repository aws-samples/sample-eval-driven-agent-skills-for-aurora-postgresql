"""Shared botocore client configuration.

Bounded timeouts and adaptive retries so a slow or throttled AWS call fails
fast and predictably rather than hanging a tool invocation. Kept tiny and
dependency-light; imported only when a boto3-backed executor is constructed.
"""

from __future__ import annotations

#: Longer than the RDS Data API's own 45-second call limit. A shorter wait gives up on a statement
#: that is still running, and botocore then sends it again: a second CREATE INDEX or VACUUM.
READ_TIMEOUT_S = 50


def boto_config():
    """Return a botocore ``Config`` with workshop-appropriate timeouts/retries.

    Imported lazily inside the function so the pure core never imports botocore.
    """
    from botocore.config import Config

    return Config(
        connect_timeout=5,
        read_timeout=READ_TIMEOUT_S,
        retries={"max_attempts": 4, "mode": "adaptive"},
        user_agent_extra="aurora-pg-guardrails-workshop",
    )
