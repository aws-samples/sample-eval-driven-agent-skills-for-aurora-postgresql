import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { STAGE_STORAGE_KEY, THEME_CANVAS, THEME_SCRIPT, THEME_STORAGE_KEY } from "./theme.ts";

/* Runs the head script against a stand-in document, as the browser would before
   the first paint. */
function runScript({
  stored,
  stage,
  systemDark,
  storageThrows = false,
}: {
  stored?: string | null;
  stage?: string;
  systemDark: boolean;
  storageThrows?: boolean;
}) {
  const attributes: Record<string, string> = {};
  const meta = {
    content: "#ffffff",
    setAttribute: (_: string, value: string) => (meta.content = value),
  };
  const listeners: Record<string, () => void> = {};
  const media = {
    matches: systemDark,
    addEventListener: (_: string, fn: () => void) => (listeners.media = fn),
  };
  const window = {
    matchMedia: () => media,
    localStorage: {
      getItem(key: string) {
        if (storageThrows) throw new Error("SecurityError");
        if (key === THEME_STORAGE_KEY) return stored ?? null;
        return key === STAGE_STORAGE_KEY ? (stage ?? null) : null;
      },
    },
    addEventListener: (_: string, fn: () => void) => (listeners.storage = fn),
  } as Record<string, unknown>;
  const document = {
    documentElement: {
      setAttribute: (name: string, value: string) => (attributes[name] = value),
      removeAttribute: (name: string) => delete attributes[name],
    },
    querySelector: () => meta,
  };
  new Function("window", "document", THEME_SCRIPT)(window, document);
  return { attributes, meta, media, listeners, window };
}

describe("theme head script", () => {
  it("follows the system when nothing is stored", () => {
    assert.equal(runScript({ systemDark: true }).attributes["data-theme"], "dark");
    assert.equal(runScript({ systemDark: false }).attributes["data-theme"], "light");
  });

  it("lets a stored choice override the system", () => {
    assert.equal(
      runScript({ stored: "light", systemDark: true }).attributes["data-theme"],
      "light",
    );
    assert.equal(runScript({ stored: "dark", systemDark: false }).attributes["data-theme"], "dark");
  });

  it("treats an unknown stored value, or refused storage, as Auto", () => {
    assert.equal(runScript({ stored: "sepia", systemDark: true }).attributes["data-theme"], "dark");
    const refused = runScript({ systemDark: true, storageThrows: true });
    assert.equal(refused.attributes["data-theme"], "dark");
  });

  it("paints the browser chrome with the canvas of the resolved appearance", () => {
    assert.equal(runScript({ systemDark: true }).meta.content, THEME_CANVAS.dark);
    assert.equal(runScript({ systemDark: false }).meta.content, THEME_CANVAS.light);
  });

  it("keeps following the system while the choice is Auto, and not after", () => {
    const auto = runScript({ systemDark: false });
    auto.media.matches = true;
    auto.listeners.media();
    assert.equal(auto.attributes["data-theme"], "dark");

    const pinned = runScript({ stored: "light", systemDark: false });
    pinned.media.matches = true;
    pinned.listeners.media();
    assert.equal(pinned.attributes["data-theme"], "light");
  });

  it('turns stage mode on only for a stored "on", and off again when it goes', () => {
    assert.equal(runScript({ systemDark: false, stage: "on" }).attributes["data-stage"], "");
    assert.equal("data-stage" in runScript({ systemDark: false }).attributes, false);
    assert.equal("data-stage" in runScript({ systemDark: false, stage: "yes" }).attributes, false);
    const refused = runScript({ systemDark: false, stage: "on", storageThrows: true });
    assert.equal("data-stage" in refused.attributes, false);
  });

  it("exposes one apply function for the switch to call", () => {
    assert.equal(typeof runScript({ systemDark: false }).window.__agenteatsApplyTheme, "function");
  });
});
