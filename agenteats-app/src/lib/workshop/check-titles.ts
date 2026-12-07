import file from "../../../../workshop/labs/check-titles.json" with { type: "json" };
import type { WeekId } from "./week";

/* One short title for each of the seven checks. `workshop/labs/check-titles.json` holds them:
 * `titles` is shared by every lab, and `by_lab` retitles a check whose incident a lab words
 * differently (Midweek's check 2 tells connection-path causes apart, so it is "Which cause", not
 * "Who owns it"). Each lab's rubric words the check as a long sentence that differs by lab; that
 * sentence is what the reviewers grade, so the app keeps it beside the title and never replaces
 * it. */

const TITLES: Readonly<Record<string, string>> = file.titles;
const BY_LAB: Readonly<Partial<Record<WeekId, Readonly<Record<string, string>>>>> = file.by_lab;

/** The short title for a check ID in a lab (the shared title when the lab has none of its own,
 * or when no lab is given), or the ID itself when the check has no title. */
export function checkTitle(id: string, lab?: WeekId): string {
  const own = lab ? BY_LAB[lab] : undefined;
  if (own && Object.hasOwn(own, id)) return own[id];
  return Object.hasOwn(TITLES, id) ? TITLES[id] : id;
}
