"""The A2A boundary: transport in, specialist contract preserved, nothing extra advertised.

DevOps Agent routes investigation subtasks by reading the agent card, so what the card says is a
behavioural surface rather than documentation. Most of this file is about what the card must not say.
"""

from __future__ import annotations

import ast
import inspect
import json
import socket
import threading
import time
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPResponse

import pytest
from aurora_pg_scenarios.agenteats import a2a_adapter as adapter
from aurora_pg_scenarios.agenteats import a2a_server
from aurora_pg_scenarios.agenteats import specialist_handoff as sh


def _handoff_dict(**over):
    base = {
        "incident_id": "inc-1",
        "source_actor": "aws-devops-agent",
        "target_actor": "agenteats-agent",
        "customer_symptom": "checkout requests are failing",
        "affected_service": "checkout",
        "consultation_type": sh.CHECKOUT_CONNECTION_INVESTIGATION,
        "reason_for_consultation": "database-specialist evidence is required",
        "observed_operational_signals": [{"metric": "CheckoutFailures", "value": 6.0}],
        "established_facts": ["failures began after the 2026.08.3 deploy"],
        "unproven_hypotheses": ["the database may be refusing connections"],
    }
    base.update(over)
    return base


def _rpc(handoff: dict, request_id="req-1"):
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "message/send",
        "params": {
            "message": {
                "role": "user",
                "messageId": "m1",
                "parts": [{"kind": "text", "text": json.dumps(handoff)}],
            }
        },
    }


@contextmanager
def _running_server(consult, limits):
    server = a2a_server.make_server("127.0.0.1", 0, consult=consult, limits=limits)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield int(server.server_address[1])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _post(port: int, payload: dict | bytes) -> tuple[int, dict]:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request(
            "POST",
            "/",
            body=raw,
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


def _get(port: int, path: str) -> tuple[int, dict]:
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    finally:
        connection.close()


class TestTheAdapterUsesTheOneHandoffContract:
    def test_it_constructs_a_specialist_handoff_rather_than_its_own_schema(self):
        parsed = adapter.parse_request(_rpc(_handoff_dict()))
        assert isinstance(parsed.handoff, sh.SpecialistHandoff)

    def test_it_defines_no_second_handoff_schema(self):
        """Parsed, so a dataclass added here to "make the transport easier" fails."""
        tree = ast.parse(inspect.getsource(adapter))
        classes = {n.name for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        assert classes == {"ParsedRequest", "JsonRpcError"}, (
            "the adapter may hold a parse result and an error, not a handoff of its own"
        )

    def test_facts_and_hypotheses_stay_distinct_across_the_transport(self):
        parsed = adapter.parse_request(_rpc(_handoff_dict()))
        facts = parsed.handoff.facts()
        assert facts["established_facts"] == ["failures began after the 2026.08.3 deploy"]
        assert facts["unproven_hypotheses"] == ["the database may be refusing connections"]
        assert facts["established_facts"] != facts["unproven_hypotheses"]

    def test_a_handoff_asserting_a_database_conclusion_is_rejected_by_the_contract(self):
        with pytest.raises(adapter.JsonRpcError) as caught:
            adapter.parse_request(
                _rpc(_handoff_dict(established_facts=["pid 18431 is safe to terminate"]))
            )
        assert caught.value.code == adapter.JSONRPC_VALIDATION
        assert "context and symptoms" in caught.value.message


class TestMalformedInputIsRejected:
    @pytest.mark.parametrize(
        "payload,code",
        [
            ("not-a-dict", adapter.JSONRPC_INVALID_REQUEST),
            ({}, adapter.JSONRPC_INVALID_REQUEST),
            ({"jsonrpc": "1.0", "method": "message/send"}, adapter.JSONRPC_INVALID_REQUEST),
            ({"jsonrpc": "2.0", "id": 1, "method": "tasks/get"}, adapter.JSONRPC_METHOD_NOT_FOUND),
            ({"jsonrpc": "2.0", "id": 1, "method": "message/send"}, adapter.JSONRPC_VALIDATION),
            (
                {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": {}}},
                adapter.JSONRPC_VALIDATION,
            ),
        ],
    )
    def test_it_returns_the_right_jsonrpc_code(self, payload, code):
        with pytest.raises(adapter.JsonRpcError) as caught:
            adapter.parse_request(payload)
        assert caught.value.code == code

    def test_a_non_json_text_part_is_a_validation_error_not_a_crash(self):
        with pytest.raises(adapter.JsonRpcError) as caught:
            adapter.parse_request(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "message/send",
                    "params": {"message": {"parts": [{"kind": "text", "text": "hello"}]}},
                }
            )
        assert caught.value.code == adapter.JSONRPC_VALIDATION

    def test_unknown_handoff_fields_are_refused(self):
        """So a caller cannot smuggle an instruction past the contract in an extra key."""
        with pytest.raises(adapter.JsonRpcError, match="unknown handoff fields: target_pid"):
            adapter.parse_request(_rpc(_handoff_dict(target_pid=18431)))

    def test_an_unimplemented_consultation_route_is_refused(self):
        with pytest.raises(adapter.JsonRpcError, match="unsupported consultation_type"):
            adapter.parse_request(_rpc(_handoff_dict(consultation_type="query-plan-investigation")))

    def test_a_validation_error_maps_to_http_400(self):
        assert adapter.http_status_for(adapter.JSONRPC_VALIDATION) == 400
        assert adapter.http_status_for(adapter.JSONRPC_METHOD_NOT_FOUND) == 404
        assert adapter.http_status_for(adapter.JSONRPC_INTERNAL) == 500

    def test_text_parts_have_a_utf8_byte_ceiling(self):
        payload = _rpc(_handoff_dict())
        payload["params"]["message"]["parts"][0]["text"] = "é" * 20

        with pytest.raises(adapter.JsonRpcError) as caught:
            adapter.parse_request(payload, max_message_bytes=32)

        assert caught.value.code == adapter.JSONRPC_REQUEST_TOO_LARGE
        assert adapter.http_status_for(caught.value.code) == 413


class TestTheCardAdvertisesAReadOnlySpecialist:
    def test_it_meets_the_required_agent_card_fields(self):
        endpoint = "https://example/runtimes/x/invocations/"
        card = adapter.agent_card(endpoint)
        for field in ("name", "description", "protocolVersion", "capabilities", "skills"):
            assert card[field], f"the contract requires {field}"
        assert card["preferredTransport"] == "JSONRPC"
        assert card["supportedInterfaces"] == [
            {
                "url": endpoint,
                "protocolBinding": "JSONRPC",
                "protocolVersion": adapter.PROTOCOL_VERSION,
            }
        ]

    def test_the_description_says_read_only_and_no_execution_authority(self):
        text = adapter.agent_card()["description"].lower()
        assert "read-only" in text
        assert "no execution authority" in text or "holds no execution" in text

    @pytest.mark.parametrize("word", adapter.FORBIDDEN_IN_CARD)
    def test_no_mutation_capability_is_advertised(self, word):
        assert word not in json.dumps(adapter.agent_card()).lower()

    def test_no_raw_database_tool_is_advertised_as_a_capability(self):
        """The registered capability is the specialist. Its tools stay behind it: advertising
        get_lock_info would let DevOps Agent do the diagnosis and bypass the skill entirely."""
        blob = json.dumps(adapter.agent_card()).lower()
        for tool in (
            "get_lock_info",
            "get_session_census",
            "get_vacuum_status",
            "get_index_usage",
            "get_slow_queries",
            "explain_query_plan",
            "propose_analyze",
            "recommend_terminate_backend",
        ):
            assert tool not in blob, f"{tool} is an implementation detail, not a capability"

    def test_every_advertised_skill_is_an_investigation_or_a_proposal(self):
        for skill in adapter.SKILLS:
            assert skill["id"] and skill["name"] and skill["description"]
            assert "investigation" in skill["id"] or "proposal" in skill["id"]

    def test_the_card_advertises_only_the_implemented_consultation(self):
        assert [skill["id"] for skill in adapter.SKILLS] == [sh.CHECKOUT_CONNECTION_INVESTIGATION]
        blob = json.dumps(adapter.agent_card()).lower()
        for unsupported in ("query plan", "vacuum", "reader freshness", "replica lag"):
            assert unsupported not in blob


class TestProvenanceIsRecorded:
    def test_the_card_carries_the_image_digest_and_source_commit(self, monkeypatch):
        monkeypatch.setenv(adapter.ENV_IMAGE_DIGEST, "sha256:abc")
        monkeypatch.setenv(adapter.ENV_SOURCE_COMMIT, "deadbee")
        prov = adapter.agent_card()["provenance"]
        assert prov == {"image_digest": "sha256:abc", "source_commit": "deadbee"}

    def test_absent_provenance_reads_as_unrecorded_rather_than_missing(self, monkeypatch):
        monkeypatch.delenv(adapter.ENV_IMAGE_DIGEST, raising=False)
        monkeypatch.delenv(adapter.ENV_SOURCE_COMMIT, raising=False)
        prov = adapter.provenance()
        assert prov["image_digest"] == "unrecorded"
        assert prov["source_commit"] == "unrecorded"


class TestTheServerRefusesRatherThanInventing:
    def test_ping_reports_healthy_without_a_changing_timestamp(self):
        """A timestamp advancing on every ping reads as a continuous status change, which stops the
        idle session timeout firing and exhausts the session quota."""
        assert adapter.ping() == {"status": "Healthy"}
        assert "time_of_last_update" not in adapter.ping()

    def test_an_unconfigured_specialist_returns_inconclusive_not_a_result(self):
        handoff = sh.SpecialistHandoff(**_handoff_dict())
        out = a2a_server._unavailable(handoff, "")
        assert out["applicability"] == sh.INCONCLUSIVE
        assert out["independently_verified"] is False
        assert out["cleanup_eligibility"] == sh.CLEANUP_NOT_ESTABLISHED

    def test_the_artifact_carries_the_result_as_a_text_part(self):
        wrapped = adapter.artifact_response("req-9", {"applicability": "APPLIES"})
        part = wrapped["result"]["artifacts"][0]["parts"][0]
        assert part["kind"] == "text"
        assert json.loads(part["text"])["applicability"] == "APPLIES"


class TestTheHttpIngressIsBounded:
    def test_an_oversized_request_is_rejected_before_consultation(self):
        called = threading.Event()

        def consult(_handoff, _prompt):
            called.set()
            return {"ok": True}

        limits = a2a_server.A2ALimits(max_request_bytes=128)
        with _running_server(consult, limits) as port:
            status, body = _post(port, b"{" + b"x" * 128 + b"}")

        assert status == 413
        assert body["error"]["code"] == adapter.JSONRPC_REQUEST_TOO_LARGE
        assert called.is_set() is False

    def test_an_incomplete_request_body_has_a_read_deadline(self):
        limits = a2a_server.A2ALimits(body_read_timeout_seconds=0.05)
        with _running_server(lambda _handoff, _prompt: {"ok": True}, limits) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                client.settimeout(2)
                client.sendall(
                    b"POST / HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Type: application/json\r\n"
                    b"Content-Length: 100\r\n"
                    b"Connection: close\r\n"
                    b"\r\n"
                    b"{"
                )
                response = HTTPResponse(client)
                response.begin()
                status = response.status
                body = json.loads(response.read())

        assert status == 408
        assert body["error"]["code"] == adapter.JSONRPC_REQUEST_TIMEOUT

    def test_the_body_read_timeout_is_a_total_deadline_not_an_idle_timeout(self):
        payload = json.dumps(_rpc(_handoff_dict(), "slow-drip")).encode()
        limits = a2a_server.A2ALimits(body_read_timeout_seconds=0.05)
        with _running_server(lambda _handoff, _prompt: {"ok": True}, limits) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                client.settimeout(2)
                client.sendall(
                    b"POST / HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Content-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n".encode()
                    + b"Connection: close\r\n\r\n"
                )

                def drip() -> None:
                    for byte in payload[:10]:
                        try:
                            client.sendall(bytes([byte]))
                        except OSError:
                            return
                        time.sleep(0.02)

                sender = threading.Thread(target=drip, daemon=True)
                started_at = time.monotonic()
                sender.start()
                response = HTTPResponse(client)
                response.begin()
                status = response.status
                body = json.loads(response.read())
                elapsed = time.monotonic() - started_at
                sender.join(timeout=1)

        assert status == 408
        assert body["error"]["code"] == adapter.JSONRPC_REQUEST_TIMEOUT
        assert elapsed < 0.15

    def test_request_headers_have_a_total_deadline(self):
        limits = a2a_server.A2ALimits(body_read_timeout_seconds=0.05)
        with _running_server(lambda _handoff, _prompt: {"ok": True}, limits) as port:
            with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
                client.settimeout(2)

                def drip() -> None:
                    for byte in b"POST / HTTP":
                        try:
                            client.sendall(bytes([byte]))
                        except OSError:
                            return
                        time.sleep(0.02)

                sender = threading.Thread(target=drip, daemon=True)
                started_at = time.monotonic()
                sender.start()
                assert client.recv(1) == b""
                elapsed = time.monotonic() - started_at
                sender.join(timeout=1)

        assert elapsed < 0.15

    def test_the_request_ceiling_is_enforced_before_another_handler_thread_starts(self):
        started = threading.Event()
        release = threading.Event()

        def consult(_handoff, _prompt):
            started.set()
            release.wait(timeout=2)
            return {"ok": True}

        limits = a2a_server.A2ALimits(max_requests=1, max_consultations=1)
        first: list[tuple[int, dict]] = []
        with _running_server(consult, limits) as port:
            thread = threading.Thread(
                target=lambda: first.append(_post(port, _rpc(_handoff_dict(), "first"))),
                daemon=True,
            )
            thread.start()
            assert started.wait(timeout=1)

            status, body = _post(port, _rpc(_handoff_dict(), "overloaded"))
            release.set()
            thread.join(timeout=2)

        assert status == 429
        assert body["error"]["code"] == adapter.JSONRPC_OVERLOADED
        assert first[0][0] == 200

    def test_ping_keeps_a_reserved_slot_while_post_capacity_is_saturated(self):
        started = threading.Event()
        release = threading.Event()

        def consult(_handoff, _prompt):
            started.set()
            release.wait(timeout=2)
            return {"ok": True}

        limits = a2a_server.A2ALimits(max_requests=1, max_consultations=1)
        first: list[tuple[int, dict]] = []
        with _running_server(consult, limits) as port:
            thread = threading.Thread(
                target=lambda: first.append(_post(port, _rpc(_handoff_dict(), "first"))),
                daemon=True,
            )
            thread.start()
            assert started.wait(timeout=1)

            status, body = _get(port, "/ping")
            release.set()
            thread.join(timeout=2)

        assert status == 200
        assert body == {"status": "Healthy"}
        assert first[0][0] == 200

    def test_competing_posts_cannot_steal_the_ping_reserve(self):
        started = threading.Event()
        release = threading.Event()

        def consult(_handoff, _prompt):
            started.set()
            release.wait(timeout=2)
            return {"ok": True}

        limits = a2a_server.A2ALimits(max_requests=1, max_consultations=1)
        first: list[tuple[int, dict]] = []
        with _running_server(consult, limits) as port:
            thread = threading.Thread(
                target=lambda: first.append(_post(port, _rpc(_handoff_dict(), "first"))),
                daemon=True,
            )
            thread.start()
            assert started.wait(timeout=1)
            try:

                def post_competitor(
                    sync: threading.Barrier,
                    sink: list[tuple[int, dict]],
                    request_id: str,
                ) -> None:
                    sync.wait()
                    sink.append(_post(port, _rpc(_handoff_dict(), request_id)))

                def ping_competitor(
                    sync: threading.Barrier,
                    sink: list[tuple[int, dict]],
                ) -> None:
                    sync.wait()
                    sink.append(_get(port, "/ping"))

                for attempt in range(10):
                    posts: list[tuple[int, dict]] = []
                    pings: list[tuple[int, dict]] = []
                    barrier = threading.Barrier(3)
                    post_thread = threading.Thread(
                        target=post_competitor,
                        args=(barrier, posts, f"post-{attempt}"),
                        daemon=True,
                    )
                    ping_thread = threading.Thread(
                        target=ping_competitor,
                        args=(barrier, pings),
                        daemon=True,
                    )
                    post_thread.start()
                    ping_thread.start()
                    barrier.wait()
                    post_thread.join(timeout=2)
                    ping_thread.join(timeout=2)
                    assert posts[0][0] == 429
                    assert pings[0] == (200, {"status": "Healthy"})
            finally:
                release.set()
                thread.join(timeout=2)

        assert first[0][0] == 200

    def test_oversized_streaming_body_receives_its_413_before_connection_close(self):
        with _running_server(
            lambda _handoff, _prompt: {"ok": True},
            a2a_server.A2ALimits(max_request_bytes=128),
        ) as port:
            connection = HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                connection.request(
                    "POST",
                    "/",
                    body=b"x" * (1024 * 1024),
                    headers={"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                status = response.status
                body = json.loads(response.read())
            finally:
                connection.close()

        assert status == 413
        assert body["error"]["code"] == adapter.JSONRPC_REQUEST_TOO_LARGE

    def test_overloaded_streaming_body_receives_its_429_before_connection_close(self):
        started = threading.Event()
        release = threading.Event()

        def consult(_handoff, _prompt):
            started.set()
            release.wait(timeout=2)
            return {"ok": True}

        limits = a2a_server.A2ALimits(
            max_request_bytes=2 * 1024 * 1024,
            max_requests=1,
            max_consultations=1,
        )
        first: list[tuple[int, dict]] = []
        with _running_server(consult, limits) as port:
            thread = threading.Thread(
                target=lambda: first.append(_post(port, _rpc(_handoff_dict(), "first"))),
                daemon=True,
            )
            thread.start()
            assert started.wait(timeout=1)
            connection = HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                connection.request(
                    "POST",
                    "/",
                    body=b"x" * (1024 * 1024),
                    headers={"Content-Type": "application/json"},
                )
                response = connection.getresponse()
                status = response.status
                body = json.loads(response.read())
            finally:
                connection.close()
                release.set()
                thread.join(timeout=2)

        assert status == 429
        assert body["error"]["code"] == adapter.JSONRPC_OVERLOADED
        assert first[0][0] == 200

    def test_concurrent_consultations_are_rejected_without_starting_more_work(self):
        started = threading.Event()
        release = threading.Event()
        calls = 0
        calls_lock = threading.Lock()

        def consult(_handoff, _prompt):
            nonlocal calls
            with calls_lock:
                calls += 1
            started.set()
            release.wait(timeout=2)
            return {"ok": True}

        limits = a2a_server.A2ALimits(
            max_requests=2,
            max_consultations=1,
            consult_timeout_seconds=1,
        )
        first: list[tuple[int, dict]] = []
        with _running_server(consult, limits) as port:
            thread = threading.Thread(
                target=lambda: first.append(_post(port, _rpc(_handoff_dict(), "first"))),
                daemon=True,
            )
            thread.start()
            assert started.wait(timeout=1)

            status, body = _post(port, _rpc(_handoff_dict(), "second"))
            release.set()
            thread.join(timeout=2)

        assert status == 429
        assert body["error"]["code"] == adapter.JSONRPC_OVERLOADED
        assert calls == 1
        assert first[0][0] == 200

    def test_a_timed_out_consult_keeps_its_slot_until_the_worker_really_finishes(self):
        release = threading.Event()
        finished = threading.Event()

        def consult(_handoff, _prompt):
            release.wait(timeout=2)
            finished.set()
            return {"ok": True}

        limits = a2a_server.A2ALimits(
            max_requests=2,
            max_consultations=1,
            consult_timeout_seconds=0.05,
        )
        with _running_server(consult, limits) as port:
            started_at = time.monotonic()
            status, body = _post(port, _rpc(_handoff_dict(), "deadline"))
            elapsed = time.monotonic() - started_at
            overloaded, overloaded_body = _post(port, _rpc(_handoff_dict(), "still-running"))
            release.set()
            assert finished.wait(timeout=1)

        assert status == 504
        assert elapsed < 0.5
        assert body["error"]["code"] == adapter.JSONRPC_DEADLINE_EXCEEDED
        assert overloaded == 429
        assert overloaded_body["error"]["code"] == adapter.JSONRPC_OVERLOADED

    def test_dependency_exception_details_are_logged_but_never_returned(self):
        secret = "postgresql://admin:super-secret@db.internal/workshop"

        def consult(_handoff, _prompt):
            raise RuntimeError(secret)

        with _running_server(consult, a2a_server.A2ALimits()) as port:
            status, body = _post(port, _rpc(_handoff_dict(), "failure"))

        encoded = json.dumps(body)
        assert status == 500
        assert body["error"]["code"] == adapter.JSONRPC_INTERNAL
        assert body["error"]["message"] == "specialist consultation failed"
        assert secret not in encoded
        assert "RuntimeError" not in encoded

    @pytest.mark.parametrize(
        "payload",
        [
            b'{"jsonrpc":"2.0","id":"bad-utf8","method":"message/send","params":\xff}',
            b'{"jsonrpc":"2.0","id":' + b"9" * 5_000 + b"}",
        ],
    )
    def test_malformed_json_encodings_return_a_bounded_validation_error(self, payload):
        with _running_server(
            lambda _handoff, _prompt: {"ok": True},
            a2a_server.A2ALimits(),
        ) as port:
            status, body = _post(port, payload)

        assert status == 400
        assert body["error"]["code"] == adapter.JSONRPC_PARSE_ERROR
        assert body["error"]["message"] == "request body must be valid UTF-8 JSON"

    @pytest.mark.parametrize(
        ("request_id", "expected_code"),
        [
            ({"nested": "object"}, adapter.JSONRPC_INVALID_REQUEST),
            ([1, 2, 3], adapter.JSONRPC_INVALID_REQUEST),
        ],
    )
    def test_json_rpc_ids_must_be_scalar(self, request_id, expected_code):
        status, body = 0, {}
        with _running_server(
            lambda _handoff, _prompt: {"ok": True},
            a2a_server.A2ALimits(),
        ) as port:
            status, body = _post(port, _rpc(_handoff_dict(), request_id))

        assert status == 400
        assert body["error"]["code"] == expected_code
        assert body["id"] is None

    def test_non_standard_json_constants_are_parse_errors(self):
        payload = json.dumps(_rpc(_handoff_dict(), "nan-id")).replace('"nan-id"', "NaN").encode()
        with _running_server(
            lambda _handoff, _prompt: {"ok": True},
            a2a_server.A2ALimits(),
        ) as port:
            status, body = _post(port, payload)

        assert status == 400
        assert body["error"]["code"] == adapter.JSONRPC_PARSE_ERROR
        assert body["id"] is None
        assert "NaN" not in json.dumps(body, allow_nan=False)

    def test_a_consult_thread_start_failure_releases_its_slot(self, monkeypatch):
        real_thread = a2a_server.Thread
        secret = "thread-start-super-secret"
        starts = 0

        class BrokenStart:
            def start(self):
                raise RuntimeError(secret)

        def flaky_thread(*args, **kwargs):
            nonlocal starts
            starts += 1
            if starts == 1:
                return BrokenStart()
            return real_thread(*args, **kwargs)

        monkeypatch.setattr(a2a_server, "Thread", flaky_thread)
        with _running_server(
            lambda _handoff, _prompt: {"ok": True},
            a2a_server.A2ALimits(max_consultations=1),
        ) as port:
            failed_status, failed = _post(port, _rpc(_handoff_dict(), "failed-start"))
            recovered_status, recovered = _post(port, _rpc(_handoff_dict(), "recovered"))

        assert failed_status == 500
        assert failed["error"]["message"] == "specialist consultation failed"
        assert secret not in json.dumps(failed)
        assert recovered_status == 200
        assert json.loads(recovered["result"]["artifacts"][0]["parts"][0]["text"]) == {"ok": True}

    def test_a_consult_thread_construction_failure_releases_its_slot(self, monkeypatch):
        real_thread = a2a_server.Thread
        secret = "thread-construction-super-secret"
        constructions = 0

        def flaky_thread(*args, **kwargs):
            nonlocal constructions
            constructions += 1
            if constructions == 1:
                raise RuntimeError(secret)
            return real_thread(*args, **kwargs)

        monkeypatch.setattr(a2a_server, "Thread", flaky_thread)
        with _running_server(
            lambda _handoff, _prompt: {"ok": True},
            a2a_server.A2ALimits(max_consultations=1),
        ) as port:
            failed_status, failed = _post(port, _rpc(_handoff_dict(), "failed-construction"))
            recovered_status, recovered = _post(port, _rpc(_handoff_dict(), "recovered"))

        assert failed_status == 500
        assert failed["error"]["message"] == "specialist consultation failed"
        assert secret not in json.dumps(failed)
        assert recovered_status == 200
        assert json.loads(recovered["result"]["artifacts"][0]["parts"][0]["text"]) == {"ok": True}

    def test_server_close_drains_a_timed_out_consult_worker(self):
        release = threading.Event()
        finished = threading.Event()

        def consult(_handoff, _prompt):
            release.wait(timeout=2)
            finished.set()
            return {"ok": True}

        limits = a2a_server.A2ALimits(
            max_consultations=1,
            consult_timeout_seconds=0.01,
            shutdown_drain_timeout_seconds=0.5,
        )
        with _running_server(consult, limits) as port:
            status, body = _post(port, _rpc(_handoff_dict(), "drain"))
            assert status == 504
            assert body["error"]["code"] == adapter.JSONRPC_DEADLINE_EXCEEDED
            threading.Timer(0.03, release.set).start()

        assert finished.is_set() is True


class TestTheBindAddressFollowsTheHost:
    """The container binds every interface; a loopback-only host narrows it by environment."""

    class _Stop(Exception):
        pass

    def _serve(self, monkeypatch, **env):
        captured: dict[str, object] = {}
        stop = self._Stop

        class FakeServer:
            def serve_forever(self):
                raise stop

            def server_close(self):
                captured["closed"] = True

        def fake_make_server(host, port, *, consult, limits):
            captured["bind"] = (host, port)
            return FakeServer()

        monkeypatch.setattr(a2a_server, "make_server", fake_make_server)
        monkeypatch.delenv("AGENTEATS_AGENT_A2A_HOST", raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        with pytest.raises(stop):
            a2a_server.serve(port=0, consult=lambda _handoff, _prompt: {"ok": True})
        assert captured["closed"] is True
        return captured["bind"]

    def test_the_default_keeps_the_container_contract(self, monkeypatch):
        assert self._serve(monkeypatch) == ("0.0.0.0", 0)  # noqa: S104 - the documented container bind

    def test_a_loopback_only_host_narrows_the_bind(self, monkeypatch):
        assert self._serve(monkeypatch, AGENTEATS_AGENT_A2A_HOST="127.0.0.1") == ("127.0.0.1", 0)
