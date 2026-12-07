/* What a finished row's one live region says. The words are kept once said, so reading the
 * reveal inside the row does not announce it again. */

/** What the row says it finished with. `finished` is null while the row has not finished, and ""
 * for the render where its command has ended but it has no result line yet: a result that
 * arrives after that replaces the empty words, so the announcement carries the final result. */
export function keepAnnounced(previous: string | null, finished: string | null): string | null {
  if (finished === null) return null;
  return previous === null || previous === "" ? finished : previous;
}

/** The live region's text for a row that finished with `announced`. */
export function announcementText(title: string, announced: string | null): string {
  if (announced === null) return "";
  return announced === "" ? `${title} finished.` : `${title} finished. ${announced}`;
}
