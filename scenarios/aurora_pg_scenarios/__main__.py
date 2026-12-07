"""Enable ``python -m aurora_pg_scenarios ...`` for AgentEats tooling."""

import sys

from aurora_pg_scenarios.agenteats.cli import main

if __name__ == "__main__":
    sys.exit(main())
