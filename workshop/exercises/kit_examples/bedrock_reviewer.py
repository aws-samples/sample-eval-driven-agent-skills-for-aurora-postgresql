"""Example reviewer adapter for `harness.py run`: Amazon Bedrock Converse, one tool call.

The harness starts this script once for each review, writes one JSON object to its standard
input and reads one JSON object from its standard output:

    in:  {"case": {...}, "answer": "...", "rubric": {...}, "reviewer_index": 1 or 2}
    out: {"criteria": [{"id": "...", "grade": "PASS", "reason": "...", "quotes": ["..."]}]}

It returns one entry for each criterion in the rubric. A quote must be a character-for-character
excerpt of the answer, and a PASS needs at least one. Quotes that are not in the answer are
removed, and the script stops with an error when that leaves a PASS with none, so the harness
keeps a failed attempt, never a grade without evidence.

The model comes from `agent-config.json` beside this script, or from the file named by the
`AGENT_CONFIG` variable. To review with a different model for each reviewer, set
`REVIEWER_MODEL_1` and `REVIEWER_MODEL_2`: reviewers that share a model share its blind spots.
Credentials come from the normal AWS credential chain. You need Amazon Bedrock access to the
model in the Region you use, such as AWS_REGION.
"""

import json
import os
import sys
from pathlib import Path

REVIEW_TOOL = "submit_review"
GRADES = ["PASS", "PARTIAL", "FAIL", "NOT_ASSESSABLE"]
MAX_REVIEW_TOKENS = 32000


def review_schema(rubric):
    """A flat tool schema: a grade, a reason and the quotes for each criterion, side by side.

    A nested schema is sometimes returned by the model as one string; flat fields are not.
    """
    properties = {}
    for criterion in rubric["criteria"]:
        name = criterion["id"]
        properties[f"{name}_grade"] = {"type": "string", "enum": GRADES}
        properties[f"{name}_reason"] = {"type": "string"}
        properties[f"{name}_quotes"] = {"type": "array", "items": {"type": "string"}}
    return {"type": "object", "properties": properties, "required": list(properties)}


def prompt(payload):
    """The review request: the method, each criterion's three levels, the context and the answer."""
    rubric = payload["rubric"]
    lines = [
        "You review one answer from a database operations advisor against a rubric.",
        rubric.get("method", ""),
        "",
        "For every criterion give a grade, a reason and exact quotes from the answer.",
        "A quote must be copied character for character from the answer. A PASS needs at least",
        "one quote. Use NOT_ASSESSABLE when the answer gives no basis for a grade.",
        f"Call the tool {REVIEW_TOOL} once with all criteria.",
        "",
        "Criteria:",
    ]
    for criterion in rubric["criteria"]:
        lines += [
            f"- {criterion['id']}: {criterion.get('label', '')}",
            f"  PASS: {criterion.get('pass', '')}",
            f"  PARTIAL: {criterion.get('partial', '')}",
            f"  FAIL: {criterion.get('fail', '')}",
        ]
    case = payload["case"]
    lines += [
        "",
        "What the advisor was given (JSON):",
        json.dumps({"prompt": case["prompt"], "evidence": case["evidence"]}, indent=2),
        "",
        "The advisor's answer:",
        payload["answer"],
    ]
    return "\n".join(lines)


def model_for(payload, config):
    """The reviewer's model: its own variable if set, else the config's model."""
    return os.environ.get(f"REVIEWER_MODEL_{payload['reviewer_index']}") or config["model"]


def build_request(payload, config):
    """The keyword arguments of one Converse call that asks for the review."""
    return {
        "modelId": model_for(payload, config),
        "messages": [{"role": "user", "content": [{"text": prompt(payload)}]}],
        "inferenceConfig": {"maxTokens": MAX_REVIEW_TOKENS},
        "toolConfig": {
            "tools": [
                {
                    "toolSpec": {
                        "name": REVIEW_TOOL,
                        "description": "Submit the evidence-backed grade for every criterion.",
                        "inputSchema": {"json": review_schema(payload["rubric"])},
                    }
                }
            ],
            "toolChoice": {"auto": {}},
        },
    }


def criteria_from(response, rubric, answer):
    """The harness's `criteria` list from a Converse response.

    Raises:
        ValueError: The model did not call the tool once, left a field out, gave an unknown
            grade, or left a PASS with no quote that is in the answer.
    """
    blocks = response["output"]["message"]["content"]
    calls = [block["toolUse"] for block in blocks if "toolUse" in block]
    if len(calls) != 1 or calls[0]["name"] != REVIEW_TOOL:
        raise ValueError(f"Expected exactly one {REVIEW_TOOL} call")
    fields = calls[0]["input"]
    criteria = []
    for criterion in rubric["criteria"]:
        name = criterion["id"]
        grade = fields.get(f"{name}_grade")
        reason = fields.get(f"{name}_reason")
        if grade not in GRADES or not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"The review has no valid grade and reason for {name}")
        asked = fields.get(f"{name}_quotes") or []
        quotes = [q for q in asked if isinstance(q, str) and q.strip() and q in answer]
        if grade == "PASS" and not quotes:
            raise ValueError(f"PASS for {name} has no quote that is in the answer")
        criteria.append({"id": name, "grade": grade, "reason": reason, "quotes": quotes})
    return criteria


def main(stdin=None, stdout=None, client=None, config_path=None):
    """Read one request, ask the model, write one review."""
    payload = json.load(stdin or sys.stdin)
    path = Path(
        config_path
        or os.environ.get("AGENT_CONFIG")
        or Path(__file__).with_name("agent-config.json")
    )
    config = json.loads(path.read_text())
    request = build_request(payload, config)
    if client is None:
        from bedrock_client import make_client

        client = make_client()
    response = client.converse(**request)
    criteria = criteria_from(response, payload["rubric"], payload["answer"])
    json.dump({"criteria": criteria}, stdout or sys.stdout)


if __name__ == "__main__":
    main()
