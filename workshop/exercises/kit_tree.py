"""The files every testing kit carries whichever lab exported it.

Each is read from its one source in the repository when the kit is built, never kept as a
second copy: the whole incident week, the starter MCP server, and what the workshop agent ran.
"""

import ast
import json
import re

from workshop_backend.eval_package import LABS, ROOT

WEEK_PAGES = ("runbook.md", "behind-the-incident.md")


def week_files():
    """The week's overview and, for each of the three labs, its runbook and incident page."""
    files = {"week/README.md": (ROOT / "workshop/exercises/kit-week-readme.md").read_bytes()}
    for spec in LABS.values():
        folder = ROOT / "labs" / spec["folder"]
        for page in WEEK_PAGES:
            files[f"week/{spec['folder']}/{page}"] = (folder / page).read_bytes()
    return files


def week_pages():
    """Each week page's kit path and the lab title it belongs to, in lab order."""
    pages = []
    for spec in LABS.values():
        title = json.loads((ROOT / "labs" / spec["folder"] / "lab.json").read_text())["title"]
        pages.extend((f"week/{spec['folder']}/{page}", title, page) for page in WEEK_PAGES)
    return pages


#: The workshop's own scenario code sits behind these two files, so a copy outside the workshop
#: leaves them out; the server and its tests handle their absence.
MCP_LEFT_OUT = frozenset({"scenario_bridge.py", "test_scenario_bridge.py"})


MCP_CONSTRAINTS_HEADER = """\
# Exact versions of every package this starter server was tested with, on Python 3.13: the set
# the workshop event ran on. Use it as a constraints file, after installing pip itself at the
# version pinned below:
#   python -m pip install pip==<the pip version below>
#   python -m pip install -c constraints.txt -e '.[server,dev]'
# When you change a dependency in pyproject.toml, resolve and test again, then update this file.
"""


def mcp_constraints():
    """The kit's package pins: the workshop lock's pin lines under a header that names only
    files the kit holds. The lock itself stays one file, ``constraints-reinvent-2026.txt``."""
    lines = (ROOT / "constraints-reinvent-2026.txt").read_text().splitlines()
    pins = [line for line in lines if line.strip() and not line.startswith("#")]
    return MCP_CONSTRAINTS_HEADER + "\n" + "\n".join(pins) + "\n"


def lock_pin(name):
    """The version ``constraints-reinvent-2026.txt`` pins for ``name``."""
    found = re.search(
        rf"^{re.escape(name)}==(\S+)$", (ROOT / "constraints-reinvent-2026.txt").read_text(), re.M
    )
    if not found:
        raise ValueError(f"constraints-reinvent-2026.txt does not pin {name}")
    return found.group(1)


def mcp_readme():
    """The starter server's README, with the pip version it tells the participant to install
    taken from the lock, so the page and ``constraints.txt`` cannot disagree."""
    page = (ROOT / "workshop/exercises/kit-mcp-readme.md").read_text()
    return page.replace("{{pip_version}}", lock_pin("pip"))


def mcp_server_files():
    """The starter MCP server package, its tests, its pins and a README written for the kit."""
    source = ROOT / "mcp-server"
    files = {
        "mcp-server/README.md": mcp_readme().encode(),
        "mcp-server/constraints.txt": mcp_constraints().encode(),
        "mcp-server/pyproject.toml": (source / "pyproject.toml").read_bytes(),
    }
    for path in sorted([*source.glob("aurora_pg_guardrails/*.py"), *source.glob("tests/*.py")]):
        if path.name not in MCP_LEFT_OUT:
            files[f"mcp-server/{path.relative_to(source).as_posix()}"] = path.read_bytes()
    return files


RUNTIME = ROOT / "agents/agentcore-runtime/app.py"
LIVE_AGENT_TEMPLATE = ROOT / "deploy/templates/eval-skills-live-agent.yml"
TOOL_SOURCES = (
    ROOT / "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py",
    ROOT / "agents/agentcore-diagnostics/proxy_tools.py",
)
#: The limit names a kit's `agent-config.json` shows, and the Runtime's own name for each.
LIMITS = (
    ("max_tool_calls", "TOOL_CALLS"),
    ("max_refused_calls", "REFUSED_CALLS"),
    ("max_model_turns", "MODEL_TURNS"),
    ("max_model_turn_start_seconds", "MODEL_TURN_SECONDS"),
    ("max_invocation_seconds", "INVOCATION_SECONDS"),
    ("max_tokens", "AGENT_MAX_TOKENS"),
)
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")


def _runtime_constants(path=None):
    """The Runtime's integer constants, read without importing it (it needs the whole agent
    stack). A constant built from earlier ones, such as ``MODEL_TURNS``, is evaluated from them."""
    path = path or RUNTIME
    found = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                code = compile(ast.Expression(node.value), str(path), "eval")
                value = eval(code, {"__builtins__": {}}, dict(found))  # noqa: S307
                found[node.targets[0].id] = value
            except (NameError, TypeError):
                continue
    return found


def runtime_limits(path=None):
    """The limits in ``LIMITS``, each read from its named constant.

    Raises:
        ValueError: A constant is missing or is not a whole number.
    """
    constants = _runtime_constants(path)
    limits = {}
    for name, source in LIMITS:
        value = constants.get(source)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{path or RUNTIME} has no whole-number constant {source}")
        limits[name] = value
    return limits


def runtime_model(path=None):
    """The model ID the Runtime's template sets as ``APG_MODEL_ID``.

    Raises:
        ValueError: There is not exactly one setting, or it is not a literal ID (a ``!Ref`` or
            another reference means the kit cannot say which model ran).
    """
    path = path or LIVE_AGENT_TEMPLATE
    found = re.findall(r"^\s*APG_MODEL_ID:[ \t]*(.*?)[ \t]*$", path.read_text(), re.M)
    if len(found) != 1 or not MODEL_ID.fullmatch(found[0]):
        raise ValueError(
            f"{path} must set APG_MODEL_ID once, to a literal model ID; found {found or 'none'}"
        )
    return found[0]


def agent_tool_names():
    """The nine tools the model can call, in the order of the plain-label file."""
    return list(json.loads((ROOT / "workshop/labs/tool-labels.json").read_text())["tools"])


def agent_config():
    """The model, tools and limits the workshop agent ran with, each read from where it is set.

    The model is the Runtime's ``APG_MODEL_ID`` in the live-agent template; the limits are the
    Runtime's own named constants; the tools are the plain-label file, which a test holds to the
    Gateway's tool catalog.
    """
    return {"model": runtime_model(), "tools": agent_tool_names(), "limits": runtime_limits()}


def _summary(name):
    """The first line of a tool's description, which the model reads."""
    for source in TOOL_SOURCES:
        for node in ast.walk(ast.parse(source.read_text())):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                first = node.body[0]
                if isinstance(first, ast.Expr):
                    leaf = first.value
                    while isinstance(leaf, ast.BinOp):
                        leaf = leaf.left
                    if isinstance(leaf, ast.Constant) and isinstance(leaf.value, str):
                        line = leaf.value.strip().splitlines()[0].rstrip(".")
                        return line.replace("Performance Insights", "Database Insights")
    raise ValueError(f"No description found for the tool {name}")


def agent_tools_page():
    """`agent/tools.md`: the agent's model, limits and nine tools, and what kept it read-only."""
    config = agent_config()
    labels = json.loads((ROOT / "workshop/labs/tool-labels.json").read_text())["tools"]
    limits = config["limits"]
    rows = "\n".join(
        f"| {labels[name]} | `{name}` | {_summary(name)} |" for name in config["tools"]
    )
    page = (ROOT / "workshop/exercises/kit-agent-tools.md").read_text()
    values = {
        "model": config["model"],
        "tool_calls": limits["max_tool_calls"],
        "refused_calls": limits["max_refused_calls"],
        "model_turns": limits["max_model_turns"],
        "turn_seconds": limits["max_model_turn_start_seconds"],
        "seconds": limits["max_invocation_seconds"],
        "leftover": limits["max_invocation_seconds"] - limits["max_model_turn_start_seconds"],
        "max_tokens": limits["max_tokens"],
        "tool_rows": rows,
    }
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", str(value))
    return page


def agent_files():
    """The agent's tools page and the Gateway's diagnostics code, which is reference here."""
    files = {
        "agent/tools.md": agent_tools_page().encode(),
        "agent/gateway-tools/README.md": (
            ROOT / "workshop/exercises/kit-gateway-tools.md"
        ).read_bytes(),
    }
    for path in sorted((ROOT / "agents/agentcore-diagnostics").glob("*.py")):
        files[f"agent/gateway-tools/{path.name}"] = path.read_bytes()
    return files


def examples_files():
    """The Amazon Bedrock example adapters and the config they run with.

    The config is the agent's own with no tools: the example agent has none, and the harness
    requires the configuration an adapter returns to equal the one it was sent.
    """
    config = agent_config()
    example = {
        "model": config["model"],
        "tools": [],
        "limits": {"max_tokens": config["limits"]["max_tokens"]},
    }
    files = {"examples/agent-config.json": (json.dumps(example, indent=2) + "\n").encode()}
    for name in ("bedrock_agent.py", "bedrock_reviewer.py", "bedrock_client.py"):
        files[f"examples/{name}"] = (ROOT / "workshop/exercises/kit_examples" / name).read_bytes()
    return files
