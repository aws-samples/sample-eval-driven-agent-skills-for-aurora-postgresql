/** The route the Incident Lab lives at; `/ops` and `/incident-lab` stay as aliases for published links. */
export const LAB_PATH = "/lab";

export function legacyLabRedirect(pathname: string, search: string): string {
  const tail = pathname.replace(/^\/(ops|incident-lab)(?=\/|$)/, "").replace(/^\/+/, "");
  return `${LAB_PATH}${tail ? `/${tail}` : ""}${search}`;
}

/** A lab page's document title: the page, then the Incident Lab. The hub is the Incident Lab
 * of AgentEats. */
export function labTitle(page?: string): string {
  return page ? `${page}, Incident Lab` : "Incident Lab, AgentEats";
}
