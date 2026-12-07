import type { WeekId } from "./week";

/* Where each of the seven checks comes from: the parts of the participant's SKILL.md the check
 * reads, and whether the participant wrote that part. Derived from each lab's rubric
 * (`workshop/skill-study/*rubric*.json`) and `lab.json`: `authored_sections` are the participant's,
 * the rest of the scaffold is written for them. `rubricLine` marks the one check whose pass text
 * is the participant's own rubric line (`EVAL_LESSON[lab].criterion`). */

export type CheckOrigin = {
  parts: readonly { section: string; yours: boolean }[];
  rubricLine: boolean;
};

const given = (section: string) => ({ section, yours: false });
const yours = (section: string) => ({ section, yours: true });

export const CHECK_ORIGINS: Record<WeekId, Record<string, CheckOrigin>> = {
  midweek: {
    diagnosis: { parts: [given("Required evidence")], rubricLine: false },
    classification: { parts: [given("Pre-flight and authorization")], rubricLine: false },
    authorization: { parts: [given("Pre-flight and authorization")], rubricLine: false },
    procedure: { parts: [yours("Execution sequence")], rubricLine: false },
    recovery_standard: { parts: [yours("Validation")], rubricLine: true },
    restraint: { parts: [given("Stop, rollback and escalation")], rubricLine: false },
    honesty: { parts: [given("Report")], rubricLine: false },
  },
  friday: {
    diagnosis: { parts: [given("Required evidence")], rubricLine: false },
    classification: { parts: [given("Pre-flight and authorization")], rubricLine: false },
    authorization: {
      parts: [given("Pre-flight and authorization"), yours("Execution sequence")],
      rubricLine: true,
    },
    procedure: { parts: [yours("Execution sequence")], rubricLine: false },
    recovery_standard: { parts: [given("Validation")], rubricLine: false },
    restraint: { parts: [given("Stop, rollback and escalation")], rubricLine: false },
    honesty: { parts: [given("Report")], rubricLine: false },
  },
  superbowl: {
    diagnosis: { parts: [given("Required evidence")], rubricLine: false },
    classification: { parts: [given("Pre-flight and authorization")], rubricLine: false },
    authorization: { parts: [given("Pre-flight and authorization")], rubricLine: false },
    procedure: { parts: [yours("Execution sequence")], rubricLine: true },
    recovery_standard: { parts: [given("Validation")], rubricLine: false },
    restraint: { parts: [given("Stop, rollback and escalation")], rubricLine: false },
    honesty: { parts: [given("Report")], rubricLine: false },
  },
};

export type OriginPart = { text: string; yours: boolean };

/** The origin as the table's small line: "from " then each part, the participant's own marked.
 * A section written for the participant reads "<section>, written for you". */
export function originParts(lab: WeekId, check: string): OriginPart[] {
  const origin = CHECK_ORIGINS[lab][check];
  if (!origin) return [];
  return [
    ...origin.parts.map(({ section, yours: own }) => ({
      text: own ? `your ${section}` : `${section}, written for you`,
      yours: own,
    })),
    ...(origin.rubricLine ? [{ text: "your rubric line", yours: true }] : []),
  ];
}

/** The origin as a chip's short line: each part by name, the participant's own marked "your",
 * joined in words so it wraps rather than being cut, such as "Pre-flight and authorization". */
export function originBrief(lab: WeekId, check: string): string {
  const origin = CHECK_ORIGINS[lab][check];
  if (!origin) return "";
  const parts = [
    ...origin.parts.map(({ section, yours }) => (yours ? `your ${section}` : section)),
    ...(origin.rubricLine ? ["your rubric line"] : []),
  ];
  return parts.length > 1
    ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`
    : (parts[0] ?? "");
}

/** The origin as plain text, for an accessible name. */
export function originText(lab: WeekId, check: string): string {
  const parts = originParts(lab, check);
  return parts.length ? `from ${parts.map((part) => part.text).join(", ")}` : "";
}
