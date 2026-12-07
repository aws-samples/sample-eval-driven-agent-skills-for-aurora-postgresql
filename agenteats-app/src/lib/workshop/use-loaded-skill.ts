import { useCallback, useEffect, useRef, useState } from "react";
import type { WeekId } from "./week";
import {
  arrivalSkill,
  browserStorage,
  forgetEvidence,
  keepEvidence,
  readEvidence,
} from "./load-evidence";
import {
  loadWorkspaceFile,
  takeSkill,
  type LoaderMessage,
  type SkillFile,
  type SkillLint,
} from "./workspace-files";

/** The `SKILL.md` the comparison will run: from the workspace loader, with the hash it read,
 * its saved time and the backend's lint of it, or from a file the participant chose. */
export type LoadedSkill = {
  text: string;
  /** When this page took the skill, as an ISO time. */
  loadedAt: string;
  source:
    | { kind: "workspace"; sha256: string; savedAt: string; lint: SkillLint }
    | { kind: "file"; name: string };
};

const savedTime = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** One lab's loaded skill, shared by Write skill, which checks it, and Evaluate, which runs
 * it. Only a skill loaded from the workspace carries lint; a chosen file does not.
 *
 * Each workspace load is kept as evidence in this browser. With `readOnArrival` (a deployment
 * that offers the loaders), the page reads `SKILL.md` on arrival and takes the saved file with
 * the lint that read returned (`arrivalSkill`), whatever this browser kept; a participant who is
 * not signed in gets nothing back. A choice made meanwhile is never replaced. `settled` says that
 * read is over. */
export function useLoadedSkill(lab: WeekId, readOnArrival = false, savedHash?: string | null) {
  const [skill, setSkill] = useState<LoadedSkill | null>(null);
  const [settled, setSettled] = useState(!readOnArrival);
  const chosen = useRef(false);
  useEffect(() => {
    setSkill(null);
    chosen.current = false;
    if (!readOnArrival) {
      setSettled(true);
      return;
    }
    const kept = readEvidence(browserStorage(), "skill", lab);
    setSettled(false);
    let active = true;
    void loadWorkspaceFile(lab, "skill").then((fresh) => {
      if (!active) return;
      const taken = arrivalSkill(kept, fresh, new Date().toISOString());
      if (!chosen.current && taken && fresh.state === "ok") {
        keepEvidence(browserStorage(), "skill", lab, taken);
        setSkill({
          text: fresh.value.text,
          loadedAt: taken.loadedAt,
          source: {
            kind: "workspace",
            sha256: taken.sha256,
            savedAt: fresh.value.modified_at,
            lint: taken.lint,
          },
        });
      }
      setSettled(true);
    });
    return () => {
      active = false;
    };
  }, [lab, readOnArrival]);
  const loadFromWorkspace = useCallback(
    (file: SkillFile): LoaderMessage =>
      takeSkill(file, savedTime, (text, loaded) => {
        chosen.current = true;
        const loadedAt = new Date().toISOString();
        setSkill({
          text,
          loadedAt,
          source: {
            kind: "workspace",
            sha256: loaded.sha256,
            savedAt: loaded.modified_at,
            lint: loaded.lint,
          },
        });
        keepEvidence(browserStorage(), "skill", lab, {
          sha256: loaded.sha256,
          loadedAt,
          lint: loaded.lint,
        });
      }),
    [lab],
  );
  const revision = skill?.source.kind === "workspace" ? skill.source.sha256 : null;
  useEffect(() => {
    if (!readOnArrival || !savedHash || !revision || savedHash === revision) return;
    // Code Editor and uploads can change the saved file after a successful check.
    // Accept a fresh lint only for the hash the workspace actually reported.
    let active = true;
    void loadWorkspaceFile(lab, "skill").then((fresh) => {
      if (active && fresh.state === "ok" && fresh.value.sha256 === savedHash) {
        loadFromWorkspace(fresh.value);
      }
    });
    return () => {
      active = false;
    };
  }, [lab, loadFromWorkspace, readOnArrival, revision, savedHash]);
  const chooseFile = useCallback(
    (name: string, text: string) => {
      chosen.current = true;
      forgetEvidence(browserStorage(), "skill", lab);
      setSkill({ text, loadedAt: new Date().toISOString(), source: { kind: "file", name } });
    },
    [lab],
  );
  /** Whether the loaded skill passes lint: null until a workspace skill with lint is loaded. */
  const lintPassed =
    skill?.source.kind === "workspace" &&
    (savedHash === undefined || savedHash === skill.source.sha256)
      ? (skill.source.lint?.passed ?? null)
      : null;
  return { skill, loadFromWorkspace, chooseFile, lintPassed, settled };
}

export type SkillState = ReturnType<typeof useLoadedSkill>;
