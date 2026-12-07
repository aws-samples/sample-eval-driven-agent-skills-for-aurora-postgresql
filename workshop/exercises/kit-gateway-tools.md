# Gateway diagnostics tools (reference)

These files ran behind Amazon Bedrock AgentCore Gateway at the workshop, as the Lambda that served
the agent's read-only tools. They are reference here: they import the workshop's vendored
investigation module and AWS services you do not have, so they do not run from this folder.

| File | What it holds |
|---|---|
| `handler.py` | The Lambda: builds the tools, applies the SQL allow list and the event pins, limits result size. |
| `proxy_tools.py` | `describe_db_proxy` and `extract_proxy_metric`. |
| `target_tools.py` | `describe_target`, which the Runtime reads for the system prompt; the model is not offered it. |

`agent/tools.md` says what each tool reads and what kept the agent read-only.
