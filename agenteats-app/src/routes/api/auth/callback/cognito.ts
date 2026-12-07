import { createFileRoute } from "@tanstack/react-router";
import { handleCallbackRequest } from "@/lib/auth/cognito.server";

/**
 * Cognito redirect URI. The path is fixed by the workshop's Cognito app client
 * configuration, so keep it stable.
 */
export const Route = createFileRoute("/api/auth/callback/cognito")({
  server: {
    handlers: {
      GET: ({ request }) => handleCallbackRequest(request),
    },
  },
});
