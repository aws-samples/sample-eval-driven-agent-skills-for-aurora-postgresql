import { createCsrfMiddleware, createMiddleware, createStart } from "@tanstack/react-start";

/** Server functions are same-origin RPC endpoints; keep the framework's CSRF guard. */
const csrfMiddleware = createCsrfMiddleware({
  filter: (ctx) => ctx.handlerType === "serverFn",
});

/**
 * Hosted participant gate. Every request passes through here before routing,
 * server routes, or server functions run. Locally nothing is configured and the
 * gate stays open; on the workshop host it requires the Cognito session cookie
 * and sends browsers to `/login` (see `src/lib/auth/cognito.server.ts`).
 */
const participantGate = createMiddleware({ type: "request" }).server(async ({ request, next }) => {
  const { gateRequest, readAuthGate } = await import("@/lib/auth/cognito.server");
  const denied = gateRequest(request, readAuthGate());
  if (denied) return denied;
  return next();
});

export const startInstance = createStart(() => ({
  requestMiddleware: [csrfMiddleware, participantGate],
}));
