"""Replace private-looking identifiers in text a kit carries, using only the standard library.

The kit's harness imports this module, and so does the code that builds ``comparison.json``, so
one list of shapes serves both. It removes what it can recognise; it cannot know a name it has
never seen, so a participant reads the file before sharing it.

What it removes:
- ARNs; CloudFront, AWS and ``on.aws`` host names; an RDS host cut short before its suffix; and
  EC2 internal host names (``ip-10-0-1-2.ec2.internal``, ``....compute.internal``);
- 12-digit AWS account IDs; EC2, VPC, subnet, security group and VPC endpoint IDs; private IPv4
  addresses (``10.``, ``172.16.`` to ``172.31.``, ``192.168.``);
- credentials: AWS access key IDs and STS session tokens; the value of ``aws_secret_access_key``,
  ``aws_session_token``, ``X-Amz-Security-Token``, ``X-Amz-Signature``, ``X-Amz-Credential``,
  ``Signature=`` and ``Credential=`` in a header, a URL or a quoted setting; an ``Authorization``
  header (SigV4, Bearer, Basic); a ``Bearer`` token; ``api_key``, ``apikey`` and ``x-api-key``
  values; ``sk-ant-`` and ``sk-`` API keys; JWTs; any ``password`` or ``passwd`` value (so
  ``PGPASSWORD=``, ``password: x``) and the password in a URL such as ``postgresql://u:pw@h``;
- an editor ``tkn=`` token, email addresses, home folders, the CloudWatch log group paths under
  ``/aws/``, and the names the workshop's own templates give an event's cluster, instances,
  proxy, Lambda functions and Runtime.

What it leaves, on purpose: the workshop's own template file names
(``eval-skills-database.yml``); a UUID, because an order, a comparison and an event all look the
same; a number of 12 digits that is part of a longer number, or is a byte count, a duration or
another measurement; log sequence numbers, versions, timestamps and counts; and a public IPv4
address. A public address cannot be told from a four-part version or build number, the workshop's
hosts have no public addresses, and removing every four-dotted number would damage evidence.
"""

import re

REMOVED = "[removed]"

#: The names ``deploy/templates`` gives an event's resources. ``WorkshopId`` is
#: ``[a-z0-9][a-z0-9-]{2,40}`` (``eval-skills-database.yml``), and a name built from it ends in
#: ``-writer``, ``-reader`` or ``-midweek``, which the same match takes in.
_ID = r"[a-z0-9][a-z0-9-]{2,40}"
TEMPLATES = ("agentcore", "code-editor", "database", "evaluations", "live-agent", "main", "vpc")
EVENT_NAMES = (
    rf"\beval-skills-(?!(?:{'|'.join(TEMPLATES)})\.yml\b){_ID}\b",
    rf"\bagenteats-{_ID}-(?:executor|diagnostics)\b",
    rf"\bae-{_ID}-eval-(?:opus|sonnet)\b",
    r"\bAgentEats_Agent_[A-Za-z0-9]+\b",
)

#: A 12-digit AWS account ID, unless it is inside a longer number (a count with separators or a
#: decimal point), the last group of a UUID, the digits of a recorded ``…T…Z`` timestamp, or a
#: measurement: bytes, kB, MB, GB, ms and the like.
ACCOUNT_ID = (
    r"(?<![0-9])(?<![0-9],)(?<![0-9]\.)"
    r"(?<![0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-)(?<![0-9]{8}T)"
    r"[0-9]{12}"
    r"(?![0-9])(?!,[0-9])(?!\.[0-9])(?!Z)(?!\s?(?:bytes?|[kKMGT]i?B|ms|s|seconds)\b)"
)

_SHAPES = (
    r"arn:aws[a-z-]*:[^\s\"'<>),;]+",
    r"[A-Za-z0-9._-]+\.[a-z]{2}(?:-[a-z]+)+-\d\.rds(?:\.amazonaws\.com)?\b",
    r"[A-Za-z0-9._-]+\.(?:cloudfront\.net|amazonaws\.com(?:\.cn)?|on\.aws)\b",
    r"\btkn=[^\s&\"'<>]+",
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
    r"/(?:Users|home)/[^\s\"'<>)]+",
    r"/aws/[a-z-]+/[^\s\"'<>),;]+",
    ACCOUNT_ID,
    r"\b(?:i|vpc|sg|subnet|vpce|igw|eni|rtb|nat|vol|ami|snap)-[0-9a-f]{8,17}\b",
    r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b",
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]*",
    r"\b(?:IQoJ|FQoG|FwoG)[A-Za-z0-9+/=_-]{20,}",
    r"\bsk-ant-[A-Za-z0-9_-]{8,}",
    r"\bsk-[A-Za-z0-9]{32,}",
    r"(?<![A-Za-z0-9])Signature=[0-9a-f]{16,}",
    r"(?<![A-Za-z0-9])Credential=[A-Z0-9]{16,}/\S+",
    r"\bBearer\s+(?=[A-Za-z0-9._~+/=-]*[0-9._~+/=-])[A-Za-z0-9._~+/=-]{8,}",
    r"[A-Za-z0-9._-]+\.(?:[a-z]{2}(?:-[a-z]+)+-\d\.)?(?:compute|ec2)\.internal\b",
    r"\bip-\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3}\b",
    r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b",
    *EVENT_NAMES,
)
_PRIVATE = re.compile("|".join(_SHAPES), re.IGNORECASE)
_NAMES = (
    r"[A-Za-z_]*(?:password|passwd)",
    r"[A-Za-z_]*(?:secret_access_key|session_token|security_token|access_key_id)",
    r"x-amz-(?:security-token|signature|credential)",
    r"api[_-]?key",
    r"x-api-key",
)
#: A credential's name, then ``=`` or ``:`` (a quote may come between), then its value: a quoted
#: string, or the run of characters up to a space, a quote or a URL or list separator.
_KEYED = re.compile(
    r"(?<![A-Za-z0-9])((?:" + "|".join(_NAMES) + r")[\"']?\s*[=:]\s*)"
    r"(\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s\"'&,;)}\]]+)",
    re.IGNORECASE,
)
#: An ``Authorization`` header's whole value, whatever scheme it uses.
_AUTHORIZATION = re.compile(
    r"(\bAuthorization[\"']?\s*[=:]\s*)(?:AWS4-HMAC-SHA256|Bearer|Basic|Token)\s+[^\r\n]+",
    re.IGNORECASE,
)
#: The password in ``scheme://user:password@host``.
_URL_PASSWORD = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^:/@\s]*:)[^@\s]+(@)", re.IGNORECASE)


def scrub(text):
    """Return ``text`` with every private-looking identifier replaced by ``[removed]``."""
    text = _AUTHORIZATION.sub(rf"\1{REMOVED}", text)
    text = _URL_PASSWORD.sub(rf"\1{REMOVED}\2", text)
    text = _KEYED.sub(rf"\1{REMOVED}", text)
    return _PRIVATE.sub(REMOVED, text)
