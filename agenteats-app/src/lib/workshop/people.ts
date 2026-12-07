/* The customers, as actual people.
 *
 * Customer Pulse showed two-letter monograms in grey circles, which is what a
 * dashboard does when it has no one in mind. The workshop's whole emotional
 * argument is that a database incident reaches a person waiting for dinner, so
 * these are seven named people with portraits, each anchored to a neighbourhood
 * the map actually shows.
 *
 * Portraits are locally owned assets under `public/people/`. The monogram is kept
 * as the fallback rather than deleted: an image that fails to load must not take
 * the person's name with it.
 */

export interface Person {
  id: string;
  name: string;
  initials: string;
  /** Where they are ordering to - matches a pin label on the map. */
  neighborhood: string;
  portrait: string;
}

export const PEOPLE: Person[] = [
  {
    id: "maya-r",
    name: "Maya R",
    initials: "MR",
    neighborhood: "LES",
    portrait: "/people/maya-r.jpg",
  },
  {
    id: "omar-f",
    name: "Omar F",
    initials: "OF",
    neighborhood: "Bed-Stuy",
    portrait: "/people/omar-f.jpg",
  },
  {
    id: "dan-k",
    name: "Dan K",
    initials: "DK",
    neighborhood: "SoHo",
    portrait: "/people/dan-k.jpg",
  },
  {
    id: "priya-m",
    name: "Priya M",
    initials: "PM",
    neighborhood: "Gramercy",
    portrait: "/people/priya-m.jpg",
  },
  {
    id: "alex-k",
    name: "Alex K",
    initials: "AK",
    neighborhood: "Chelsea",
    portrait: "/people/alex-k.jpg",
  },
  {
    id: "nina-l",
    name: "Nina L",
    initials: "NL",
    neighborhood: "LIC",
    portrait: "/people/nina-l.jpg",
  },
  {
    id: "sam-t",
    name: "Sam T",
    initials: "ST",
    neighborhood: "Seaport",
    portrait: "/people/sam-t.jpg",
  },
];

const BY_ID = new Map(PEOPLE.map((person) => [person.id, person]));

export function personById(id: string): Person | undefined {
  return BY_ID.get(id);
}
