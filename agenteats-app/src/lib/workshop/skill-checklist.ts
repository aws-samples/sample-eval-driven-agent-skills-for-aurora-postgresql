import type { SkillLint } from "./workspace-files";

/** A section the participant writes, as the loaded skill's lint finds it: written, or still to
 * do with the first error lint reports there. */
export type SectionCheck = { section: string; state: "written" | "todo"; problem?: string };
/** Each written section's state when every error names or sits in one of them; otherwise one
 * summary of the errors. Null when no lint is known, so nothing is inferred. */
export type SkillChecklist =
  { kind: "sections"; rows: SectionCheck[] } | { kind: "summary"; errors: number } | null;

/** The `## ` section in effect at each line of a skill, outside code fences; 1-based. */
function sectionsByLine(text: string): (string | null)[] {
  let fenced = false;
  let current: string | null = null;
  return text.split("\n").map((line) => {
    if (line.trimStart().startsWith("```")) fenced = !fenced;
    const heading = fenced ? null : line.match(/^## (.+)$/);
    if (heading) current = heading[1].trim();
    return current;
  });
}

/** The first sentence of a section's prompt: what good looks like, in the scaffold's words. */
export function goodLooksLike(prompt: string): string {
  const end = prompt.search(/[.?!](\s|$)/);
  return end === -1 ? prompt : prompt.slice(0, end + 1);
}

/** Places each lint error in the section it names or the section its line falls in, and turns
 * the result into a checklist of the sections the participant writes. */
export function skillChecklist(
  text: string,
  lint: SkillLint | null,
  authored: readonly string[],
): SkillChecklist {
  if (!lint) return null;
  const byLine = sectionsByLine(text);
  const errors = lint.problems.filter((problem) => problem.level === "error");
  const placed = errors.map((problem) => ({
    problem,
    section: problem.message.match(/## (.+)$/)?.[1].trim() ?? byLine[problem.line - 1] ?? null,
  }));
  if (placed.some(({ section }) => section === null || !authored.includes(section)))
    return { kind: "summary", errors: errors.length };
  return {
    kind: "sections",
    rows: authored.map((section) => {
      const first = placed.find((item) => item.section === section)?.problem;
      return first
        ? { section, state: "todo", problem: first.message }
        : { section, state: "written" };
    }),
  };
}
