import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { SESSION_COOKIE, signPayload, type AuthGate } from "../auth/cognito.server.ts";
import { handleCodeEditorRequest, readCodeEditorUrl } from "./code-editor.server.ts";

const gate: AuthGate = {
  mode: "cognito",
  config: {
    issuer: "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_TESTPOOL",
    clientId: "test-client",
    clientSecret: "test-secret",
    publicOrigin: "https://workshop.example",
    secret: "test-session-signing-key-".repeat(3),
  },
};
const destination = "https://editor.example/?tkn=test-editor-token";

describe("private Code Editor handoff", () => {
  it("accepts only an HTTPS destination from server-only configuration", () => {
    assert.equal(readCodeEditorUrl({ WORKSHOP_CODE_EDITOR_URL: destination }), destination);
    for (const value of [
      "",
      "not a url",
      "javascript:alert(1)",
      "http://editor.example",
      "https://user:password@editor.example",
    ])
      assert.equal(readCodeEditorUrl({ WORKSHOP_CODE_EDITOR_URL: value }), null);
    assert.equal(readCodeEditorUrl({ VITE_CODE_EDITOR_URL: destination }), null);
  });

  it("never discloses the destination without a verified hosted session", async () => {
    for (const configuration of [gate, { mode: "open" } as AuthGate]) {
      const response = handleCodeEditorRequest(
        new Request("https://workshop.example/code-editor"),
        configuration,
        destination,
      );
      assert.ok([401, 503].includes(response.status));
      assert.equal(response.headers.get("location"), null);
      assert.doesNotMatch(await response.text(), /test-editor-token/);
    }
    const forged = handleCodeEditorRequest(
      new Request("https://workshop.example/code-editor", {
        headers: { cookie: `${SESSION_COOKIE}=forged` },
      }),
      gate,
      destination,
    );
    assert.equal(forged.status, 401);
  });

  it("redirects a verified participant without caching or reflecting a caller URL", async () => {
    assert.equal(gate.mode, "cognito");
    if (gate.mode !== "cognito") throw new Error("test configuration");
    const cookie = signPayload(
      { sub: "participant", u: "Participant", exp: Math.floor(Date.now() / 1000) + 60 },
      gate.config.secret,
    );
    const request = new Request(
      "https://workshop.example/code-editor?url=https://unrelated.example",
      { headers: { cookie: `${SESSION_COOKIE}=${cookie}` } },
    );
    const response = handleCodeEditorRequest(request, gate, destination);
    assert.equal(response.status, 302);
    assert.equal(response.headers.get("location"), destination);
    assert.equal(response.headers.get("cache-control"), "private, no-store");
    assert.equal(response.headers.get("referrer-policy"), "no-referrer");
    assert.equal(await response.text(), "");
    assert.equal(handleCodeEditorRequest(request, gate, null).status, 503);
  });
});

describe("the client's code editor URL", () => {
  it("never reads the destination from the browser, only from the loader's gate", () => {
    const module = readFileSync(new URL("./code-editor.ts", import.meta.url), "utf8");
    assert.match(module, /gate\.codeEditor \? "\/code-editor" : null/);
    assert.doesNotMatch(module, /import\.meta\.env|process\.env|WORKSHOP_CODE_EDITOR_URL/);
  });
});
