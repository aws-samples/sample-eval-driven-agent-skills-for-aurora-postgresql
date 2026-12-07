import { createFileRoute } from "@tanstack/react-router";
import { getCookie, setCookie } from "@tanstack/react-start/server";

import { agentAccessToken, agentRefreshToken, participantSubject, readAuthGate } from "@/lib/auth/cognito.server";
import {
  allowAnonymousWorkshopParticipant,
  createOpaqueSessionId,
  readPublicOrigin,
  readWorkshopBackendConfig,
  relayWorkshopRequest,
} from "@/lib/workshop/relay.server";

/**
 * Hosted participants use the verified Cognito session. An explicitly isolated
 * local deployment uses the relay's opaque per-browser participant cookie.
 */
async function authenticatedSubject(request: Request): Promise<string | null> {
  return participantSubject(request, readAuthGate());
}

function handler(request: Request, splat: string | undefined): Promise<Response> {
  return relayWorkshopRequest(request, splat ?? "", {
    backend: readWorkshopBackendConfig(),
    fetchImpl: fetch,
    allowAnonymousParticipant: allowAnonymousWorkshopParticipant(),
    publicOrigin: readPublicOrigin(),
    authenticatedSubject: () => authenticatedSubject(request),
    agentAccessToken: () => agentAccessToken(request),
    agentRefreshToken: () => agentRefreshToken(request),
    getCookie,
    setCookie: (name, value, options) => setCookie(name, value, options),
    createOpaqueId: createOpaqueSessionId,
  });
}

export const Route = createFileRoute("/api/workshop/$")({
  server: {
    handlers: {
      GET: ({ request, params }) => handler(request, params._splat),
      POST: ({ request, params }) => handler(request, params._splat),
    },
  },
});
