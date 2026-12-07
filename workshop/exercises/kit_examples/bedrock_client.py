"""The Amazon Bedrock client both example adapters use, with its timeouts in one place.

A review of a long answer can take more than a minute, and botocore's default read timeout is 60
seconds, so a slow but healthy call would fail. The values match the workshop's own live comparison
(300 seconds to read, 10 to connect). Retries are bounded: four attempts in all, then the error
reaches the harness, which keeps it.
"""

CONNECT_TIMEOUT_SECONDS = 10
READ_TIMEOUT_SECONDS = 300
MAX_ATTEMPTS = 4
RETRY_MODE = "standard"


def make_client():
    """A ``bedrock-runtime`` client from the normal AWS credential chain and Region settings."""
    import boto3
    from botocore.config import Config

    config = Config(
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        read_timeout=READ_TIMEOUT_SECONDS,
        retries={"total_max_attempts": MAX_ATTEMPTS, "mode": RETRY_MODE},
    )
    return boto3.client("bedrock-runtime", config=config)
