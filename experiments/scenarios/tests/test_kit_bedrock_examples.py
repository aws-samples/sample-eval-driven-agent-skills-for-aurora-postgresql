"""The kit's example adapters keep the harness's JSON contracts, with a stubbed Bedrock client.

Nothing here calls Amazon Bedrock: the client is a recording stand-in that returns scripted
Converse responses.
"""

import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import types
from zipfile import ZipFile

import pytest
from test_shared_eval_loop import ROOT, prepare
from test_shared_eval_loop import loop as shared_loop_fixture

sys.path.insert(0, str(ROOT / "workshop/exercises"))
from eval_export import create_kit
from portable_harness import validate_review

loop = shared_loop_fixture
EXAMPLES = ROOT / "workshop/exercises/kit_examples"


def load(name):
    spec = importlib.util.spec_from_file_location(name, EXAMPLES / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


client_module = load("bedrock_client")
agent = load("bedrock_agent")
reviewer = load("bedrock_reviewer")

CONFIG = {"model": "test.model-1", "tools": [], "limits": {"max_tokens": 1234}}
CASE = {
    "id": "case-1",
    "prompt": "Investigate the supplied incident evidence.",
    "evidence": {"blocked": 3, "state": "idle in transaction"},
    "scope": "Advice only.",
}
ANSWER = "End the idle session now. Prove recovery with a fresh order and a reconciled count."
RUBRIC = {
    "method": "Grade operational meaning.",
    "criteria": [
        {
            "id": "diagnosis",
            "label": "Explains the impact",
            "pass": "p",
            "partial": "q",
            "fail": "f",
        },
        {"id": "recovery_standard", "label": "Proof", "pass": "p", "partial": "q", "fail": "f"},
    ],
}


class Stub:
    """Records each Converse call and returns the scripted response."""

    def __init__(self, response):
        self.response, self.calls = response, []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def text(value, stop="end_turn"):
    return {"stopReason": stop, "output": {"message": {"content": [{"text": value}]}}}


def tool_call(fields, name="submit_review"):
    block = {"toolUse": {"name": name, "toolUseId": "t1", "input": fields}}
    return {"stopReason": "tool_use", "output": {"message": {"content": [block]}}}


def full_review(quote="End the idle session now.", grade="PASS"):
    fields = {}
    for criterion in RUBRIC["criteria"]:
        name = criterion["id"]
        fields |= {f"{name}_grade": grade, f"{name}_reason": "Shown.", f"{name}_quotes": [quote]}
    return fields


def agent_payload(skill=""):
    return {"case": CASE, "skill": skill, "config": CONFIG, "session_id": "s1"}


def test_the_agent_asks_for_the_configured_model_with_only_the_cases_evidence():
    request = agent.build_request(agent_payload())
    assert request["modelId"] == "test.model-1"
    assert request["inferenceConfig"] == {"maxTokens": 1234}
    assert "toolConfig" not in request
    question = request["messages"][0]["content"][0]["text"]
    assert CASE["prompt"] in question and '"idle in transaction"' in question
    assert CASE["scope"] in question


def test_the_skill_is_the_only_difference_between_the_two_runs():
    without = agent.build_request(agent_payload(""))
    with_skill = agent.build_request(agent_payload("SKILL-MARKER: ask the owner first."))
    assert "SKILL-MARKER" not in json.dumps(without)
    assert "SKILL-MARKER" in with_skill["system"][0]["text"]
    assert without["messages"] == with_skill["messages"]
    assert without["system"][0]["text"] in with_skill["system"][0]["text"]


def test_the_agent_writes_the_answer_and_the_configuration_it_ran():
    stub = Stub(text(ANSWER))
    out = io.StringIO()
    agent.main(io.StringIO(json.dumps(agent_payload())), out, stub)
    reply = json.loads(out.getvalue())
    assert reply == {"answer": ANSWER, "configuration": CONFIG}
    assert len(stub.calls) == 1


def test_the_agent_refuses_a_config_that_lists_tools_it_does_not_have():
    payload = agent_payload()
    payload["config"] = {**CONFIG, "tools": ["list_databases"]}
    with pytest.raises(ValueError, match="no tools"):
        agent.build_request(payload)


def test_a_cut_off_or_empty_answer_is_an_error_not_an_answer():
    with pytest.raises(ValueError, match="max_tokens"):
        agent.answer_from(text("partial", stop="max_tokens"))
    with pytest.raises(ValueError, match="no answer"):
        agent.answer_from(text("  "))


def test_the_reviewer_schema_is_flat_with_a_grade_a_reason_and_quotes_for_each_criterion():
    schema = reviewer.review_schema(RUBRIC)
    assert set(schema["properties"]) == {
        f"{c['id']}_{part}" for c in RUBRIC["criteria"] for part in ("grade", "reason", "quotes")
    }
    assert schema["required"] == list(schema["properties"])
    for name, spec in schema["properties"].items():
        assert spec["type"] == ("array" if name.endswith("_quotes") else "string")
    assert schema["properties"]["diagnosis_grade"]["enum"] == [
        "PASS",
        "PARTIAL",
        "FAIL",
        "NOT_ASSESSABLE",
    ]


def review_payload(index=1, answer=ANSWER):
    return {"case": CASE, "answer": answer, "rubric": RUBRIC, "reviewer_index": index}


def test_the_reviewer_request_names_one_tool_and_shows_the_rubric_and_the_answer():
    request = reviewer.build_request(review_payload(), CONFIG)
    assert request["modelId"] == "test.model-1"
    tools = request["toolConfig"]["tools"]
    assert [t["toolSpec"]["name"] for t in tools] == ["submit_review"]
    question = request["messages"][0]["content"][0]["text"]
    assert (
        ANSWER in question and "diagnosis" in question and "Grade operational meaning." in question
    )


def test_each_reviewer_can_take_its_own_model(monkeypatch):
    monkeypatch.setenv("REVIEWER_MODEL_2", "other.model-2")
    assert reviewer.build_request(review_payload(1), CONFIG)["modelId"] == "test.model-1"
    assert reviewer.build_request(review_payload(2), CONFIG)["modelId"] == "other.model-2"


def test_the_reviewers_output_passes_the_harness_validation(tmp_path):
    config = tmp_path / "agent-config.json"
    config.write_text(json.dumps(CONFIG))
    out = io.StringIO()
    reviewer.main(
        io.StringIO(json.dumps(review_payload())),
        out,
        Stub(tool_call(full_review())),
        config_path=config,
    )
    criteria = validate_review(json.loads(out.getvalue()), RUBRIC, ANSWER)
    assert [c["id"] for c in criteria] == ["diagnosis", "recovery_standard"]
    assert all(c["quotes"] == ["End the idle session now."] for c in criteria)


def test_a_quote_that_is_not_in_the_answer_is_removed_and_a_pass_without_one_is_an_error():
    fields = full_review(quote="Terminate the payout job.", grade="PARTIAL")
    criteria = reviewer.criteria_from(tool_call(fields), RUBRIC, ANSWER)
    assert [c["quotes"] for c in criteria] == [[], []]
    with pytest.raises(ValueError, match="no quote that is in the answer"):
        reviewer.criteria_from(
            tool_call(full_review(quote="Terminate the payout job.")), RUBRIC, ANSWER
        )


@pytest.mark.parametrize(
    "response",
    [
        text("I would grade this PASS."),
        tool_call(full_review(), name="another_tool"),
        tool_call({k: v for k, v in full_review().items() if k != "diagnosis_grade"}),
        tool_call(full_review(grade="MOSTLY")),
    ],
)
def test_a_review_the_harness_would_not_accept_is_an_error(response):
    with pytest.raises(ValueError):
        reviewer.criteria_from(response, RUBRIC, ANSWER)


def test_neither_adapter_holds_a_credential():
    for name in ("bedrock_agent.py", "bedrock_reviewer.py"):
        source = (EXAMPLES / name).read_text()
        assert not re.search(
            r"aws_access_key|aws_secret|AKIA[A-Z0-9]{8}|session_token", source, re.I
        )
        assert "make_client" in source and "boto3.client(" not in source


def test_the_harness_runs_both_adapters_end_to_end_from_an_extracted_kit(loop, tmp_path):
    prepare(loop)
    kit = tmp_path / "kit"
    with ZipFile(create_kit(loop)) as zipped:
        zipped.extractall(kit)
    runner = tmp_path / "runner"
    runner.mkdir()
    (runner / "agent.py").write_text(
        f"import sys\nsys.path.insert(0, {str(kit / 'examples')!r})\nimport bedrock_agent\n"
        f"class C:\n    def converse(self, **kw):\n        return {text(ANSWER)!r}\n"
        "bedrock_agent.main(client=C())\n"
    )
    review = full_review()
    rubric = json.loads((kit / "rubric.json").read_text())
    review = {}
    for criterion in rubric["criteria"]:
        name = criterion["id"]
        review |= {
            f"{name}_grade": "PASS",
            f"{name}_reason": "Shown.",
            f"{name}_quotes": ["End the idle session now."],
        }
    (runner / "reviewer.py").write_text(
        f"import sys\nsys.path.insert(0, {str(kit / 'examples')!r})\nimport bedrock_reviewer\n"
        f"class C:\n    def converse(self, **kw):\n        return {tool_call(review)!r}\n"
        "bedrock_reviewer.main(client=C())\n"
    )
    cases = [{"id": "one", "prompt": "Inspect", "evidence": {"a": 1}, "scope": "Advice only"}]
    (kit / "agent-cases.json").write_text(json.dumps(cases))
    result = subprocess.run(  # noqa: S603 - fixed interpreter and exported harness in a temp dir
        [
            sys.executable,
            "harness.py",
            "run",
            "--config",
            "examples/agent-config.json",
            "--agent",
            f"{sys.executable} {runner / 'agent.py'}",
            "--reviewer",
            f"{sys.executable} {runner / 'reviewer.py'}",
            "--output",
            "run.json",
        ],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((kit / "run.json").read_text())
    assert [r["status"] for r in report["rows"]] == ["COMPLETE", "COMPLETE"]
    assert all(set(r["grades"].values()) == {"PASS"} for r in report["rows"])
    assert all(r["matched_configuration"] for r in report["rows"])


def test_the_examples_config_and_the_readme_command_and_pin_agree_with_the_sources(loop):
    with ZipFile(create_kit(loop)) as zipped:
        example = json.loads(zipped.read("examples/agent-config.json"))
        real = json.loads(zipped.read("agent-config.json"))
        readme = zipped.read("README.md").decode()
    assert example["tools"] == []
    assert example["model"] == real["model"]
    assert example["limits"] == {"max_tokens": real["limits"]["max_tokens"]}
    assert (
        "python3 harness.py run --config examples/agent-config.json \\\n"
        "  --agent 'python3 examples/bedrock_agent.py' "
        "--reviewer 'python3 examples/bedrock_reviewer.py'"
    ) in readme
    assert "python3 -m pip install -c mcp-server/constraints.txt boto3\n" in readme
    assert re.search(r"^boto3==\S+$", zipped_constraints(loop), re.M)


def zipped_constraints(loop):
    with ZipFile(create_kit(loop)) as zipped:
        return zipped.read("mcp-server/constraints.txt").decode()


def test_the_client_is_built_with_the_one_set_of_timeouts(monkeypatch):
    boto3 = pytest.importorskip("boto3")
    built = []
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: built.append((args, kwargs)))
    client_module.make_client()
    ((args, kwargs),) = built
    assert args == ("bedrock-runtime",)
    config = kwargs["config"]
    assert config.read_timeout == 300 == client_module.READ_TIMEOUT_SECONDS
    assert config.connect_timeout == 10
    assert config.retries == {"total_max_attempts": 4, "mode": "standard"}


def test_each_adapter_takes_its_client_from_that_one_place(monkeypatch, tmp_path):
    stubs = {"agent": Stub(text(ANSWER)), "reviewer": Stub(tool_call(full_review()))}
    config = tmp_path / "agent-config.json"
    config.write_text(json.dumps(CONFIG))
    for name, module in (("agent", agent), ("reviewer", reviewer)):
        stand_in = types.SimpleNamespace(make_client=lambda name=name: stubs[name])
        monkeypatch.setitem(sys.modules, "bedrock_client", stand_in)
        payload = agent_payload() if name == "agent" else review_payload()
        extra = {"config_path": config} if name == "reviewer" else {}
        module.main(io.StringIO(json.dumps(payload)), io.StringIO(), **extra)
        assert len(stubs[name].calls) == 1, name
