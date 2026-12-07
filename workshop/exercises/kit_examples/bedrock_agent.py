"""Example agent adapter for `harness.py run`: Amazon Bedrock Converse, no tools.

The harness starts this script once for each answer, writes one JSON object to its standard
input and reads one JSON object from its standard output:

    in:  {"case": {"id", "prompt", "evidence", "scope"}, "skill": "...", "config": {...},
          "session_id": "..."}
    out: {"answer": "...", "configuration": {"model": "...", "tools": [...], "limits": {...}}}

The agent answers only from the evidence in the case. It has no tools and runs nothing, so it
cannot reach a database. `skill` is empty for the run Without skill, and becomes part of the
system prompt for the run With skill. Nothing else differs between the two runs. Every call is a
new single-turn conversation, so no state carries from one answer to the next.

The model and limits come from the config the harness sends, which is the file you pass with
`--config`. The configuration must describe what actually ran, so this adapter stops when the
config lists tools, which it does not have. Credentials come from the normal AWS credential chain;
none is read from arguments or files. You need Amazon Bedrock access to the model in the Region
you use, such as AWS_REGION.
"""

import json
import sys

SYSTEM = (
    "You are a database operations advisor for Amazon Aurora PostgreSQL. You are given the "
    "evidence from one incident. Answer only from that evidence. You cannot run anything and "
    "have no tools, so never say that you ran or checked something. Say what the evidence shows, "
    "what it does not show, what you recommend in order, and what independent evidence would "
    "prove recovery."
)


def build_request(payload):
    """The keyword arguments of one Converse call for this case, skill and config."""
    config = payload["config"]
    if config.get("tools"):
        raise ValueError(
            "This example adapter has no tools, but the config lists some. "
            "Pass --config examples/agent-config.json."
        )
    case = payload["case"]
    system = SYSTEM
    if payload["skill"].strip():
        system += "\n\nYour operating skill, which you follow:\n\n" + payload["skill"]
    question = (
        f"{case['prompt']}\n\nEvidence (JSON):\n{json.dumps(case['evidence'], indent=2)}"
        f"\n\nScope: {case['scope']}"
    )
    return {
        "modelId": config["model"],
        "system": [{"text": system}],
        "messages": [{"role": "user", "content": [{"text": question}]}],
        "inferenceConfig": {"maxTokens": config["limits"]["max_tokens"]},
    }


def answer_from(response):
    """The answer text of a Converse response.

    Raises:
        ValueError: The model stopped at its token limit, or wrote no text.
    """
    if response.get("stopReason") == "max_tokens":
        raise ValueError("The answer stopped at max_tokens; raise limits.max_tokens in the config")
    blocks = response["output"]["message"]["content"]
    text = "".join(block["text"] for block in blocks if "text" in block).strip()
    if not text:
        raise ValueError("The model wrote no answer text")
    return text


def main(stdin=None, stdout=None, client=None):
    """Read one request, ask the model, write one reply."""
    payload = json.load(stdin or sys.stdin)
    request = build_request(payload)
    if client is None:
        from bedrock_client import make_client

        client = make_client()
    answer = answer_from(client.converse(**request))
    json.dump({"answer": answer, "configuration": payload["config"]}, stdout or sys.stdout)


if __name__ == "__main__":
    main()
