"""__main__ shim so ``python -m environment`` runs the agent."""

from __future__ import annotations

from environment.apg_investigation_agent import main

if __name__ == "__main__":
    main()
