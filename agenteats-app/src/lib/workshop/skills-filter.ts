import type { WeekId } from "./week";

/** What the Skills page's text filter searches in one lab. */
export type SkillsSearchable = {
  id: WeekId;
  sections: string[];
  files: string[];
  controls: string[];
};

/** One lab's sections, files and control tags that match the filter. */
export type SkillsMatch = { sections: string[]; files: string[]; controls: string[] };

/** The labs with at least one match. A lab without one is absent. */
export type SkillsMatches = Partial<Record<WeekId, SkillsMatch>>;

/** A query shorter than this filters nothing, as on the storefront. */
export const SKILLS_FILTER_MIN = 2;

/** The query as the filter reads it: trimmed, lower-cased, and without a surrounding pair of
 * square brackets, so `[recycle]` finds the control tag `recycle`. Null when too short. */
export function skillsQuery(text: string): string | null {
  const query = text
    .trim()
    .toLowerCase()
    .replace(/^\[(.*)\]$/, "$1");
  return query.length >= SKILLS_FILTER_MIN ? query : null;
}

/** Each lab's matching sections, files and control tags, or null while the filter is off. */
export function skillsMatches(labs: SkillsSearchable[], text: string): SkillsMatches | null {
  const query = skillsQuery(text);
  if (!query) return null;
  const hit = (value: string) => value.toLowerCase().includes(query);
  const matches: SkillsMatches = {};
  for (const lab of labs) {
    const match = {
      sections: lab.sections.filter(hit),
      files: lab.files.filter(hit),
      controls: lab.controls.filter(hit),
    };
    if (match.sections.length + match.files.length + match.controls.length > 0)
      matches[lab.id] = match;
  }
  return matches;
}

/** What the filter's status line says: the count of matches and labs, or, with none, what to
 * try instead, in the lab's own words. */
export function skillsFilterSummary(
  matches: SkillsMatches,
  text: string,
  example: { section: string; file: string; control: string },
): string {
  const labs = Object.values(matches);
  const count = labs.reduce(
    (sum, match) => sum + match.sections.length + match.files.length + match.controls.length,
    0,
  );
  if (count === 0)
    return `Nothing matches "${text.trim()}". Try a section such as ${example.section}, a file such as ${example.file} or a control such as [${example.control}].`;
  const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "es"}`;
  return `${plural(count, "match")} in ${labs.length} ${labs.length === 1 ? "lab" : "labs"}`;
}
