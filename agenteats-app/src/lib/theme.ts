/* Appearance: Auto follows the operating system, Light and Dark override it.
 *
 * The choice lives in localStorage and resolves to `data-theme="light"` or `"dark"` on
 * <html>. `THEME_SCRIPT` runs inline in <head> before the first paint, so a dark page
 * never flashes light; it also follows the system while the choice is Auto. The
 * helpers below are the React side of the same contract.
 */
import { useEffect, useState } from "react";

export type ThemeChoice = "auto" | "light" | "dark";
export type Appearance = "light" | "dark";

export const THEME_STORAGE_KEY = "agenteats-theme";
/** Stage mode, for a projected laptop: "on" in storage sets `data-stage` on <html>. */
export const STAGE_STORAGE_KEY = "agenteats-stage";
export const THEME_CHOICES: readonly ThemeChoice[] = ["auto", "light", "dark"];

/* The canvas colour per appearance, for the browser's own chrome. `palette.test.ts`
   holds these to the `--color-canvas` token of each appearance. */
export const THEME_CANVAS: Record<Appearance, string> = { light: "#ffffff", dark: "#000000" };

export const THEME_SCRIPT = `(function () {
  var key = ${JSON.stringify(THEME_STORAGE_KEY)};
  var stageKey = ${JSON.stringify(STAGE_STORAGE_KEY)};
  var canvas = ${JSON.stringify(THEME_CANVAS)};
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function choice() {
    try {
      var stored = window.localStorage.getItem(key);
      return stored === "light" || stored === "dark" ? stored : "auto";
    } catch (error) {
      return "auto";
    }
  }
  function apply() {
    var current = choice();
    var appearance = current === "auto" ? (media && media.matches ? "dark" : "light") : current;
    var root = document.documentElement;
    root.setAttribute("data-theme", appearance);
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", canvas[appearance]);
    var stage = false;
    try {
      stage = window.localStorage.getItem(stageKey) === "on";
    } catch (error) {
      stage = false;
    }
    if (stage) root.setAttribute("data-stage", "");
    else root.removeAttribute("data-stage");
  }
  apply();
  if (media && media.addEventListener) media.addEventListener("change", apply);
  window.addEventListener("storage", function (event) {
    if (event.key === key || event.key === stageKey) apply();
  });
  window.__agenteatsApplyTheme = apply;
})();`;

declare global {
  interface Window {
    __agenteatsApplyTheme?: () => void;
  }
}

export function readThemeChoice(): ThemeChoice {
  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    return stored === "light" || stored === "dark" ? stored : "auto";
  } catch {
    return "auto";
  }
}

/** Records the participant's choice and applies it at once. Storage can be refused
 *  (a private window, a blocked site); the choice then lasts for this page only. */
export function setThemeChoice(choice: ThemeChoice): void {
  try {
    if (choice === "auto") window.localStorage.removeItem(THEME_STORAGE_KEY);
    else window.localStorage.setItem(THEME_STORAGE_KEY, choice);
  } catch {
    const appearance =
      choice === "auto"
        ? window.matchMedia?.("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light"
        : choice;
    document.documentElement.setAttribute("data-theme", appearance);
    return;
  }
  window.__agenteatsApplyTheme?.();
}

export function currentAppearance(): Appearance {
  if (typeof document === "undefined") return "light";
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

/** The resolved appearance, updated whenever <html data-theme> changes. */
export function useAppearance(): Appearance {
  const [appearance, setAppearance] = useState<Appearance>("light");
  useEffect(() => {
    setAppearance(currentAppearance());
    const observer = new MutationObserver(() => setAppearance(currentAppearance()));
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => observer.disconnect();
  }, []);
  return appearance;
}

/** Whether stage mode is on: larger type and fuller contrast for a projected laptop. */
export function readStage(): boolean {
  return document.documentElement.hasAttribute("data-stage");
}

/** Turns stage mode on or off at once, and remembers it when storage allows. */
export function setStage(on: boolean): void {
  try {
    if (on) window.localStorage.setItem(STAGE_STORAGE_KEY, "on");
    else window.localStorage.removeItem(STAGE_STORAGE_KEY);
  } catch {
    // Storage refused: the choice lasts for this page only.
  }
  document.documentElement.toggleAttribute("data-stage", on);
}
