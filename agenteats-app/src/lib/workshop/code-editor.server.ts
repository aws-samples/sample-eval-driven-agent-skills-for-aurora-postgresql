import { participantSubject, readAuthGate, type AuthGate } from "../auth/cognito.server";

/** Server-only configuration may contain the editor's shell access token. */
export function readCodeEditorUrl(env: NodeJS.ProcessEnv = process.env): string | null {
  const raw = env.WORKSHOP_CODE_EDITOR_URL?.trim();
  if (!raw) return null;
  try {
    const url = new URL(raw);
    if (url.protocol !== "https:" || url.username || url.password) return null;
    return url.toString();
  } catch {
    return null;
  }
}

export function handleCodeEditorRequest(
  request: Request,
  gate: AuthGate = readAuthGate(),
  destination: string | null = readCodeEditorUrl(),
): Response {
  const headers = {
    "cache-control": "private, no-store",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
  };
  if (gate.mode !== "cognito" || !destination) {
    return new Response(
      "Code Editor is unavailable. Open CodeEditorURL from Workshop Studio Event outputs.",
      {
        status: 503,
        headers,
      },
    );
  }
  // The global participant gate also protects this route. Verify here as well
  // so a future middleware change cannot turn it into a public token endpoint.
  if (!participantSubject(request, gate)) {
    return new Response("Sign in to open Code Editor.", { status: 401, headers });
  }
  return new Response(null, { status: 302, headers: { ...headers, location: destination } });
}
