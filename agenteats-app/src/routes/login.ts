import { createFileRoute } from "@tanstack/react-router";
import { handleLoginRequest } from "@/lib/auth/cognito.server";

/**
 * Hosted participant sign-in. Sends the browser to the workshop's Cognito user
 * pool and comes back through `/api/auth/callback/cognito`. Returns 404 when the
 * deployment does not require sign-in (local development).
 */
export const Route = createFileRoute("/login")({
  server: {
    handlers: {
      GET: ({ request }) => handleLoginRequest(request),
    },
  },
});
