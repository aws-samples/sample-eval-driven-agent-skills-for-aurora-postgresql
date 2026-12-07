import { z } from "zod/v3";
import type { WeekId } from "./week";
import type { SkillFile, SkillLint, WorkspaceResult } from "./workspace-files";

/** The evidence of a lab's last loads, kept in this browser: the skill's SHA-256, when it was
 * loaded and the lint its last read returned. On arrival the page reads `SKILL.md` again and
 * takes the saved file with that read's lint (`arrivalSkill`), so Write skill follows the file
 * as saved in every browser. */

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** The browser's storage, or none when the browser refuses it. */
export function browserStorage(): Storage | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}

const sha256 = z.string().regex(/^[0-9a-f]{64}$/);
const skillEvidence = z.object({
  sha256,
  loadedAt: z.string().datetime({ offset: true }),
  lint: z
    .object({
      passed: z.boolean(),
      problems: z.array(
        z.object({
          level: z.enum(["error", "warning", "note"]),
          line: z.number().int().min(1),
          message: z.string(),
        }),
      ),
    })
    .nullable(),
});
export type SkillEvidence = { sha256: string; loadedAt: string; lint: SkillLint };

const KEYS = {
  skill: (lab: WeekId) => `agenteats-skill-evidence:${lab}`,
};
const SCHEMAS = { skill: skillEvidence };
type Kind = keyof typeof KEYS;
type Evidence<_K extends Kind> = SkillEvidence;

/** The evidence kept for `lab`, or null when there is none, it is unreadable, or the browser
 * refuses storage. */
export function readEvidence<K extends Kind>(
  store: Store | undefined,
  kind: K,
  lab: WeekId,
): Evidence<K> | null {
  try {
    const text = store?.getItem(KEYS[kind](lab));
    if (!text) return null;
    const parsed = SCHEMAS[kind].safeParse(JSON.parse(text));
    return parsed.success ? (parsed.data as Evidence<K>) : null;
  } catch {
    return null;
  }
}

/** Keeps the evidence of an explicit load; a browser that refuses storage keeps nothing. */
export function keepEvidence<K extends Kind>(
  store: Store | undefined,
  kind: K,
  lab: WeekId,
  evidence: Evidence<K>,
): void {
  try {
    store?.setItem(KEYS[kind](lab), JSON.stringify(evidence));
  } catch {
    /* The step then shows done only until the next reload. */
  }
}

/** Drops the evidence, as when the participant chooses a file instead. */
export function forgetEvidence(store: Store | undefined, kind: Kind, lab: WeekId): void {
  try {
    store?.removeItem(KEYS[kind](lab));
  } catch {
    /* Nothing was kept. */
  }
}

/** The skill evidence a restore shows and keeps: the load's hash and time, with the lint the
 * fresh read just returned. The backend is the one judge of lint, and it may lint the same bytes
 * differently after an upgrade, so a stored verdict never stands in for its answer. */
export function restoredSkill(kept: SkillEvidence, fresh: SkillFile): SkillEvidence {
  return { sha256: kept.sha256, loadedAt: kept.loadedAt, lint: fresh.lint };
}

/** The skill a page takes on arrival from a fresh read of `SKILL.md`: the saved file with the
 * lint the read returned, in every browser, so Write skill follows the file as saved whether
 * this browser loaded it before, loaded an older version (edited since in Code Editor or another
 * browser), or kept nothing. A kept load of the same file keeps its time (`restoredSkill`);
 * otherwise the load is `now`. Nothing when the file is gone or the read could not say, as for a
 * participant who is not signed in. Evaluate separately says when a comparison ran with an
 * older `SKILL.md` (30 October 2026: a browser with an older load showed Write skill unticked
 * with a note to load the file again, while a fresh browser ticked it). */
export function arrivalSkill(
  kept: SkillEvidence | null,
  fresh: WorkspaceResult<"skill">,
  now: string,
): SkillEvidence | null {
  if (fresh.state !== "ok") return null;
  if (kept && kept.sha256 === fresh.value.sha256) return restoredSkill(kept, fresh.value);
  return { sha256: fresh.value.sha256, loadedAt: now, lint: fresh.value.lint };
}
