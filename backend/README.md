# AgentEats workshop backend

FastAPI serves the Aurora-backed storefront, recorded incident evidence and
operational skill catalog. The participant app reaches it through a server-side
relay. Browser code never receives the backend API key or AWS credentials.

Install the repository packages with `scripts/install.sh` from the source root,
then start this service with `scripts/run-backend.sh`. The launcher loads local
configuration and binds to loopback by default. Hosted deployments require a
shared `WORKSHOP_API_KEY` in the backend and app relay. Keyless local development
groups requests by peer address and does not establish browser-session isolation.

`GET /ping` reports actual database/model readiness and the configured source
revision. `GET /agenteats/week` publishes validated recorded receipts from
`AGENTEATS_RECEIPT_DIR`; missing evidence stays unexecuted. The browser cannot
upload receipts or trigger incident recovery through this endpoint.

Checkout persists participant-scoped receipts in Aurora. Reusing the same request
ID and inputs returns the committed receipt; changed inputs are refused. A timeout
does not prove rollback, so clients retain the request ID when retrying.

The optional replay routes require `AGENTEATS_ENABLE_REPLAY`. The specialist
investigator has a read-only executor; proposals do not authorize mutation.
The managed A2A deployment, event-account authentication and live incident
execution require their own integration evidence.

From this directory, run `../.venv/bin/python -m pytest -q`. The source root
contains the participant guide, deployment configuration and the build
reference (`docs/build-reference.md`). Package tests use explicit fixtures; live Aurora proof is recorded
separately.
