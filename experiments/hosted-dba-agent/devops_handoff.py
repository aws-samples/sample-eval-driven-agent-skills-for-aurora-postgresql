#!/usr/bin/env python3
"""Connect the hosted DBA agent to an AWS DevOps Agent space, ask it one question, remove it.

    devops_handoff.py register --card-url URL --role-arn ARN   print service and association ids
    devops_handoff.py ask --question TEXT --out FILE            keep the streamed reply
    devops_handoff.py teardown --service-id ID --association-id ID

Environment: AWS_REGION, AGENTSPACE_ID. The remote agent is signed with SigV4 for the
bedrock-agentcore service using the agent-space invoke role.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import boto3

AGENT_NAME = "agenteats_dba_agent"
DESCRIPTION = (
    "AgentEats DBA Agent: read-only Aurora PostgreSQL investigation with the DAT432 "
    "connection, settlement and kitchen-delivery skills. It proposes; it never executes."
)


def register(client: Any, space: str, card_url: str, role_arn: str, region: str) -> dict:
    """Register the SigV4 remote agent at account level, then associate it with the space."""
    details = {
        "name": AGENT_NAME,
        "endpoint": card_url,
        "description": DESCRIPTION,
        "authorizationConfig": {
            "region": region,
            "service": "bedrock-agentcore",
            "roleArn": role_arn,
        },
    }
    service = client.register_service(
        service="remoteagentsigv4",
        serviceDetails={"remoteagentsigv4": details},
        name=AGENT_NAME,
    )
    association = client.associate_service(
        agentSpaceId=space,
        serviceId=service["serviceId"],
        configuration={"remoteagentsigv4": {}},
    )
    return {
        "service_id": service["serviceId"],
        "association_id": association.get("association", {}).get("associationId")
        or association.get("associationId"),
    }


def collect(events: Any) -> dict:
    """Keep every streamed event type and the assembled text in arrival order."""
    kinds: list[str] = []
    text: list[str] = []
    failures: list[dict] = []
    for event in events:
        for kind, body in event.items():
            kinds.append(kind)
            if kind == "contentBlockDelta":
                delta = body.get("delta", {})
                text.append(delta.get("text", "") if isinstance(delta, dict) else str(delta))
            elif kind == "responseFailed":
                failures.append(body)
    return {"event_kinds": kinds, "answer": "".join(text), "failures": failures}


def ask(client: Any, space: str, question: str) -> dict:
    chat = client.create_chat(agentSpaceId=space)
    started = datetime.now(UTC).isoformat()
    response = client.send_message(
        agentSpaceId=space, executionId=chat["executionId"], content=question
    )
    return {
        "execution_id": chat["executionId"],
        "started_at": started,
        "finished_at": datetime.now(UTC).isoformat(),
        "question": question,
        **collect(response["events"]),
    }


def teardown(client: Any, space: str, service_id: str, association_id: str) -> None:
    client.disassociate_service(agentSpaceId=space, associationId=association_id)
    client.deregister_service(serviceId=service_id)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("register", "ask", "teardown"))
    parser.add_argument("--card-url")
    parser.add_argument("--role-arn")
    parser.add_argument("--question")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--service-id")
    parser.add_argument("--association-id")
    args = parser.parse_args()
    region = os.environ["AWS_REGION"]
    space = os.environ["AGENTSPACE_ID"]
    client = boto3.client("devops-agent", region_name=region)
    if args.command == "register":
        print(json.dumps(register(client, space, args.card_url, args.role_arn, region)))
    elif args.command == "ask":
        result = ask(client, space, args.question)
        args.out.write_text(json.dumps(result, indent=2, default=str) + "\n")
        print(f"{len(result['answer'])} characters; failures: {len(result['failures'])}")
    else:
        teardown(client, space, args.service_id, args.association_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
