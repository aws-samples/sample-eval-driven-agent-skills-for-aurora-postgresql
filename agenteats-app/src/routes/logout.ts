import { createFileRoute } from "@tanstack/react-router";
import { handleLogoutRequest } from "@/lib/auth/cognito.server";

/**
 * Hosted participant sign-out. Clears the session cookie and ends the Cognito
 * hosted session when the user pool publishes an end-session endpoint. Returns
 * 404 when the deployment does not require sign-in (local development).
 */
export const Route = createFileRoute("/logout")({
  server: {
    handlers: {
      POST: ({ request }) => handleLogoutRequest(request),
    },
  },
});
