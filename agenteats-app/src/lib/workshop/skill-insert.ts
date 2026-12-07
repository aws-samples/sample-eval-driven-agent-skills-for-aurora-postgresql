/** A request to replace one section of the participant's SKILL.md draft in Write skill's editor.
 * The editor applies it to its unsaved draft; nothing is written until the participant saves. */
export const SKILL_INSERT_EVENT = "workshop:skill-insert";

/** `section` is the heading without `## `; `text` is the section's body, every line after the
 * heading up to the next `## ` heading. */
export type SkillInsert = { lab: string; section: string; text: string };

export function requestSkillInsert(insert: SkillInsert): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new CustomEvent<SkillInsert>(SKILL_INSERT_EVENT, { detail: insert }));
}
