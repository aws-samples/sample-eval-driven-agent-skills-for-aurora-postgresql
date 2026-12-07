/* Whether this deployment signs participants in through the Cognito gate.
 *
 * The gate itself is server-only (`cognito.server.ts` reads the environment), so the
 * client cannot tell whether a Sign out link would do anything: with the gate off,
 * `/logout` answers 404 by design. This one server function carries that fact, and two
 * availability flags derived from it, to the root route's loader once per page load, so
 * each control appears only where it works. Nothing else about the gate crosses to the
 * browser.
 */

import { createServerFn } from "@tanstack/react-start";

export interface GateMode {
  /** True when `/logout` ends a real session: the Cognito gate is configured and required. */
  signOut: boolean;
  /** Availability only; the credential-bearing destination remains server-only. */
  codeEditor: boolean;
  /** Whether the workspace loaders may be offered: a signed-in participant of an isolated
   * participant deployment whose server holds the Cognito access token the relay forwards
   * (only with AgentCore configured). The backend still verifies every request itself. */
  workspaceFiles: boolean;
}

/** `npm run dev:lab` offers the workspace routes to a local, unsigned browser, where a fake host
 * answers them. Never in a production build. */
function localLabServer(): boolean {
  return process.env.WORKSHOP_DEV_LAB === "1" && process.env.NODE_ENV !== "production";
}

export const getGateMode = createServerFn({ method: "GET" }).handler(
  async (): Promise<GateMode> => {
    const { readAuthGate } = await import("./cognito.server");
    const { readCodeEditorUrl } = await import("../workshop/code-editor.server");
    const { allowAnonymousWorkshopParticipant } = await import("../workshop/relay.server");
    const gate = readAuthGate();
    const hosted = gate.mode === "cognito";
    return {
      signOut: hosted,
      codeEditor: hosted && readCodeEditorUrl() !== null,
      workspaceFiles:
        (hosted && Boolean(gate.config.agentCore) && allowAnonymousWorkshopParticipant()) ||
        localLabServer(),
    };
  },
);
