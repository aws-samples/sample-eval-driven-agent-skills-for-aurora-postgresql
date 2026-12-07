"""The scrub removes credentials in AWS request headers, URLs and settings, and keeps evidence.

Every secret-shaped value here is joined from pieces when the test runs, so no scanner reads a
literal in the repository as a real secret.
"""

import json
import os
import subprocess
import sys
from zipfile import ZipFile

import pytest
from test_shared_eval_loop import ROOT, prepare
from test_shared_eval_loop import loop as shared_loop_fixture

sys.path.insert(0, str(ROOT / "workshop/exercises"))
from eval_export import create_kit
from kit_scrub import REMOVED, scrub

loop = shared_loop_fixture

STS = "".join(["IQoJ", "b3JpZ2luX2Vj", "EXAMPLE" * 4, "0123"])
STS_OTHER = "".join(["Fw", "oG", "ZXIvYXdz", "EXAMPLE" * 3])
SECRET = "".join(["wJalr", "XUtnFEMI/", "K7MDENG", "/bPxRfiCY", "EXAMPLEKEY"])
HEX = "".join(["ab12cd34ef56"] * 6)
KEY_ID = "".join(["AK", "IA", "IOSFODNN7", "EXAMPLE"])
ANT_VALUE = "".join(["sk", "-ant-", "a" * 4, "B1" * 8])
SK_VALUE = "".join(["sk", "-", "A1b2C3d4" * 5])
BEARER = "".join(["abc", "123", ".def", "456", ".ghi789"])
PW = "".join(["hunter", "2pass"])
WORD = "".join(["pass", "word"])
HOSTS = ("ip-10-0-12-34.ec2.internal", "ip-172-31-5-6.us-east-1.compute.internal", "ip-10-0-0-1")
SECRET_CASES = {
    "security token header": (f"X-Amz-Security-Token: {STS}", STS),
    "security token in a url": (f"https://h/p?X-Amz-Security-Token={STS}&a=1", STS),
    "signature in a url": (f"https://h/p?X-Amz-Signature={HEX}&a=1", HEX),
    "credential in a url": (f"https://h/p?X-Amz-Credential={KEY_ID}%2F20261124%2Fus", KEY_ID),
    "sigv4 authorization": (
        f"Authorization: AWS4-HMAC-SHA256 Credential={KEY_ID}/20261124/us-east-1/s/aws4_request, "
        f"SignedHeaders=host;x-amz-date, Signature={HEX}",
        HEX,
    ),
    "sigv4 signature alone": (f"SignedHeaders=host, Signature={HEX}", HEX),
    "secret access key setting": (f"aws_secret_access_key = {SECRET}", SECRET),
    "upper case session token": (f"AWS_SESSION_TOKEN={STS_OTHER}", STS_OTHER),
    "secret access key in json": (f'{{"aws_secret_access_key": "{SECRET}"}}', SECRET),
    "secret key with a colon": (f"AWS_SECRET_ACCESS_KEY: {SECRET}", SECRET),
    "bare sts token": (f"the token was {STS} and then", STS),
    "bearer token": (f"sent Bearer {BEARER} to the host", BEARER),
    "authorization bearer": (f"Authorization: Bearer {BEARER}", BEARER),
    "api key setting": (f"api_key={ANT_VALUE}", ANT_VALUE),
    "x-api-key header": (f"x-api-key: {SK_VALUE}", SK_VALUE),
    "apikey quoted": (f"apikey='{ANT_VALUE}'", ANT_VALUE),
    "anthropic key alone": (f"using {ANT_VALUE} now", ANT_VALUE),
    "other sk key alone": (f"using {SK_VALUE} now", SK_VALUE),
    "libpq password variable": (f"PG{WORD.upper()}={PW}", PW),
    "password with a colon": (f"{WORD}: {PW}", PW),
    "prefixed password variable": (f"DB_{WORD.upper()}={PW}", PW),
    "quoted password": (f'"{WORD}": "{PW}"', PW),
    "url password": (f"{'postgres' + 'ql'}://agent:{PW}@db.example:5432/app", PW),
    "private host name": (f"connect to {HOSTS[0]} failed", HOSTS[0]),
    "regional internal name": (f"connect to {HOSTS[1]} failed", HOSTS[1]),
    "bare internal name": (f"connect to {HOSTS[2]} failed", HOSTS[2]),
}
KEPT = (
    "log sequence 0/3000148 and 16/B374D848",
    "PostgreSQL 18.6 and pgvector 0.8.1, build 1.2.3.4",
    "started 2026-11-24T12:00:00+00:00 and 20260917T133936107212Z",
    "max_tokens=32000 and inputTokens 12",
    f"{WORD} authentication failed for user app",
    "Bearer authentication is on",
    "order 3a9e6f68-e533-421f-bec0-125072008695 committed",
    "client 54.12.34.56 connected",
    "987654321098 bytes and 1,987,654,321,098 rows",
)


@pytest.mark.parametrize("name", list(SECRET_CASES))
def test_a_credential_in_a_header_url_or_setting_is_removed(name):
    text, secret = SECRET_CASES[name]
    cleaned = scrub(text)
    assert secret not in cleaned, cleaned
    assert REMOVED in cleaned


@pytest.mark.parametrize("text", KEPT)
def test_evidence_that_is_not_a_credential_is_left_alone(text):
    assert scrub(text) == text


def test_the_name_of_a_credential_stays_so_the_reader_knows_what_was_removed():
    assert scrub(f"X-Amz-Security-Token: {STS}") == f"X-Amz-Security-Token: {REMOVED}"
    assert scrub(f"{WORD}={PW}") == f"{WORD}={REMOVED}"


FAILING = (
    "import sys\n"
    f"sys.stderr.write('botocore.exceptions.ClientError: X-Amz-Security-Token: {STS} '\n"
    "                 'arn:aws:iam::210987654321:role/maya\\n')\n"
    "sys.exit(1)\n"
)


def test_a_session_token_in_a_failing_adapters_output_never_reaches_the_result_file(loop, tmp_path):
    prepare(loop)
    kit = tmp_path / "kit"
    with ZipFile(create_kit(loop)) as zipped:
        zipped.extractall(kit)
    (kit / "failing.py").write_text(FAILING)
    cases = [{"id": "one", "prompt": "Inspect", "evidence": {}, "scope": "Advice only"}]
    (kit / "agent-cases.json").write_text(json.dumps(cases))
    subprocess.run(  # noqa: S603 - the test interpreter and the kit's own harness
        [
            sys.executable,
            "-S",
            "harness.py",
            "run",
            "--agent",
            f"{sys.executable} failing.py",
            "--reviewer",
            f"{sys.executable} failing.py",
            "--output",
            "run.json",
        ],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=120,
    )
    kept = (kit / "run.json").read_text()
    assert "ClientError" in kept, "the reason stays"
    assert STS not in kept
    assert "210987654321" not in kept
    assert f"X-Amz-Security-Token: {REMOVED}" in kept
