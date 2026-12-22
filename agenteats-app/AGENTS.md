# AgentEats app

The canonical AgentEats storefront and Incident Lab: a TanStack Start app that
participants open at `http://127.0.0.1:3000/` (storefront) and
`http://127.0.0.1:3000/lab` (Incident Lab). It is the participant product for
the DAT432 workshop, not a sandbox app-builder project. The repository's
`README.md`, `docs/workshop-setup.md`, and `docs/workshop-exercises.md` are the
source of truth for what the app must do; this file is the contract for
working inside this directory. The default Incident Lab presents the guided
week, participant-owned live agent comparisons and explicitly published recovery receipts. Participants see one scenario
set with no version labels; `?legacy=true` bookmarks resolve to that same set.
Earlier replay components remain internal compatibility code. The canonical scenario reference
is `docs/scenarios.md`. The receipt surface
does not establish that every live mechanism or participant control is deployed.
See `docs/incident-lab.md` for that evidence boundary.

## Application boundaries

- Workshop sign-in is implemented only by `src/lib/auth/cognito.server.ts`.
  Local isolated deployments use the relay's opaque per-browser cookie.
  The retired app-builder OAuth, connector client, iframe bridge and embedded
  preview database are not part of this app.
- `public/pwa/`, `server/middleware/pwa.ts`, and `scripts/pwa-*.mjs`
  provide AgentEats install instructions, the manifest and page metadata in
  both development and production. Keep those paths and the Cognito static
  asset allowlist aligned. Share images come from the app's own assets:
  `node scripts/brand/render.mjs` redraws `public/og.jpg` from
  `scripts/brand/og.html` and `public/pwa/icon-180.png` from the A in
  `public/favicon.svg`. `node scripts/food-variants.mjs` writes the AVIF
  copies of each `public/food/` photograph that `srcset` serves, and the
  manifest `catalog.test.ts` checks them against; rerun it after adding or
  replacing a photograph.
- `vite.config.ts` preserves both port contracts (the dev server binds
  `127.0.0.1:8080` by default; `npm run dev` overrides it to `127.0.0.1:3000`)
  and the build-gated Nitro plugin. Hosted builds set `NITRO_PRESET=node-server`.

## Run, test, and build

```bash
npm ci
npm run dev            # http://127.0.0.1:3000, backend relay at http://127.0.0.1:8000
npm run typecheck
npm run lint           # eslint only; eslint-config-prettier just turns rules off
npm test               # test:app + test:workshop, the gates CI enforces
npm run test:platform  # scripts/**/*.test.mjs, also enforced in CI
npm run audit:prod     # high or critical production advisories fail, except ACCEPTED ones
npm run build          # Vercel preset locally; the hosted build sets NITRO_PRESET=node-server
```

`scripts/run-agenteats.sh` at the repository root is the supported launcher:
it exports `WORKSHOP_BACKEND_URL` and starts `npm run dev`. `node` is often a
shell alias that drops inline `VAR=x node` assignments, so export variables or
use the npm scripts.

## Dependencies

Stable releases only, installed from the lockfile with `npm ci`. A pre-release gets in only when
a stable parent pins it, or as a named exception in `scripts/stable-versions.test.mjs`, with its
exact version, reason and exit; that test fails on anything else. The one named exception is
`nitro` at `3.0.260610-beta`: Nitro 3 has no usable stable release, and every test event ran
this build. Move it only to a stable 3.x, proven on a test event.

## Environment

- Server-only: `WORKSHOP_BACKEND_URL`, `WORKSHOP_API_KEY`,
  `WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT`, `WORKSHOP_CODE_EDITOR_URL`, and the hosted sign-in set
  (`WORKSHOP_AUTH_REQUIRED`, `COGNITO_ISSUER`, `COGNITO_CLIENT_ID`,
  `COGNITO_CLIENT_SECRET`, `AGENTEATS_PUBLIC_URL`, `AGENTEATS_AUTH_SECRET`).
  Never give any of them a `VITE_` prefix; only `VITE_*` reaches the browser.
- The root `.env.example` documents every name. Do not commit `.env`,
  `.env.local`, or any file carrying a real value; they are ignored.
- Locally nothing is configured and the sign-in gate stays open. On the
  Workshop Studio host every sign-in value is set together; a partial set makes
  the app refuse to serve rather than fall open.

## Hosted sign-in

`src/lib/auth/cognito.server.ts` implements the participant gate as a request
middleware registered in `src/start.ts`: `/login` starts an OpenID Connect
authorization-code flow with PKCE, `/api/auth/callback/cognito` verifies the
ID token's signature against the pool's published keys plus issuer, audience,
expiry, and nonce, and issues a signed twelve-hour `__Host-` cookie; `/logout`
clears it and ends the Cognito hosted session. When `WORKSHOP_AGENTCORE_RUNTIME_ARN`
is configured, the gate also validates the access token and stores OAuth credentials
AES-GCM encrypted in `AGENTEATS_SESSION_DIR` (private local storage). The signed
cookie contains only an opaque session ID. Server-only code refreshes access tokens;
logout removes stored credentials and requests Cognito revocation. Static assets under
`public/` and a single top-level file are the only paths open without a
session. Changes here need tests in `src/lib/auth/cognito.test.ts` for both
the admitted and the refused case.

## Relay

`src/lib/workshop/relay.server.ts` is the only path from the browser to the
workshop backend. It forwards a fresh header set with the server-held API key
and the verified session subject; it never forwards cookies, authorization
headers, or a client-supplied identity. Only the live comparison start route adds
server-verified Cognito access and refresh credentials to its trusted backend
request. Those credentials must never appear in browser responses, reports or logs. `src/lib/workshop/relay-contract.ts`
is the closed route table; add a route there before calling it.

## Copy rules

- No em dashes or en dashes anywhere under `src/`;
  `scripts/no-long-dashes.test.mjs` fails on the first one. Use a hyphen
  or a new sentence. The Incident Lab's on-screen text takes no middle dot
  either; `src/lib/design-contract.test.ts` fails on one.
- Scenario names, lab names, dataset figures, and evaluation wording come from
  the workshop documents and have regression coverage in
  `scripts/workshop-release-contract.test.mjs` and `src/lib/workshop/*.test.ts`.
  Change the document first, then the copy, then the test.
- The Incident Lab shows observed, empty, not-run, or unavailable states only.
  Never present a fixture, fallback, or static narrative as live evidence.
