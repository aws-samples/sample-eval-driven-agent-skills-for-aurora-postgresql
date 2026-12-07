"""The private startup payload: ``lane.properties`` writes it, owners read it as Java does.

``WeekCheckoutWorker`` reads its login, password and control key from stdin with Java's
``Properties.load``. Sunday's owner processes read their control key and database password
from the same kind of payload with ``week_host.read_private_properties``, so both handoffs
parse the whole payload by one grammar and strip nothing. With a
JDK in ``JAVA_HOME``, the Python reader is checked against ``Properties.load`` itself.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import lane  # noqa: E402
import week_host  # noqa: E402

AWKWARD = [
    "plain-secret",
    " leading and trailing spaces ",
    "\ttab-first\tand-last\t",
    "form\ffeed",
    "two\nlines\r\nand a carriage\rreturn",
    "sep=ar:at ors",
    "back\\slash\\",
    "#comment-like",
    "!bang-like",
    "unicode \u00e9\u2028line-separator",
    "",
]


@pytest.mark.parametrize("value", AWKWARD, ids=range(len(AWKWARD)))
def test_every_value_survives_the_round_trip_unchanged(value):
    payload = lane.properties({"controlKey": "k" * 40, "password": value})
    parsed = week_host.read_private_properties(payload, ("controlKey", "password"))
    assert parsed == {"controlKey": "k" * 40, "password": value}


def test_the_payload_is_read_whole_and_in_any_order():
    payload = lane.properties({"password": "second line", "controlKey": "k" * 40})
    assert week_host.read_private_properties(payload, ("controlKey", "password")) == {
        "password": "second line",
        "controlKey": "k" * 40,
    }


@pytest.mark.parametrize(
    "payload",
    ["", "controlKey=" + "k" * 40 + "\n", "k" * 40 + "\nsecret\n"],
    ids=["empty", "no-password", "the-old-two-lines"],
)
def test_a_payload_missing_a_name_is_refused(payload):
    with pytest.raises(ValueError, match="lacks"):
        week_host.read_private_properties(payload, ("controlKey", "password"))


def test_java_grammar_beyond_what_lane_properties_writes():
    """Continuations, comments, ``:`` and whitespace separators and unicode escapes."""
    payload = (
        "# a comment\n! another\n   controlKey : abc\\\n      def\npassword \\u0041\\t\\\\z\n\n"
    )
    assert week_host.read_private_properties(payload, ("controlKey", "password")) == {
        "controlKey": "abcdef",
        "password": "A\t\\z",
    }


JAVA_HOME = Path(os.environ.get("JAVA_HOME", ""))
JAVA_SOURCE = """
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class LoadPrivate {
    public static void main(String[] args) throws Exception {
        Properties p = new Properties();
        p.load(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        StringBuilder out = new StringBuilder("{");
        for (String name : new TreeSet<>(p.stringPropertyNames())) {
            if (out.length() > 1) out.append(",");
            out.append(codes(name)).append(":").append(codes(p.getProperty(name)));
        }
        System.out.print(out.append("}"));
    }

    static String codes(String text) {
        StringBuilder out = new StringBuilder("\\"");
        text.codePoints().forEach(c -> out.append(String.format("\\\\u%04x", c)));
        return out.append("\\"").toString();
    }
}
"""


@pytest.mark.skipif(not (JAVA_HOME / "bin/javac").is_file(), reason="needs a JDK 21 in JAVA_HOME")
def test_the_python_reader_agrees_with_javas_properties_load(tmp_path):
    (tmp_path / "LoadPrivate.java").write_text(JAVA_SOURCE)
    subprocess.run(  # noqa: S603 - test-owned JDK and source
        [str(JAVA_HOME / "bin/javac"), "-d", str(tmp_path), str(tmp_path / "LoadPrivate.java")],
        check=True,
    )
    payloads = [lane.properties({"controlKey": "k" * 40, "password": v}) for v in AWKWARD]
    payloads.append("# c\n   controlKey : abc\\\n      def\npassword \\u0041\\t\\\\z\n")
    for payload in payloads:
        java = subprocess.run(  # noqa: S603 - test-owned JDK and class
            [str(JAVA_HOME / "bin/java"), "-cp", str(tmp_path), "LoadPrivate"],
            input=payload.encode(),
            capture_output=True,
            check=True,
        )
        expected = json.loads(java.stdout.decode())
        assert week_host.read_private_properties(payload, ()) == expected, repr(payload)
