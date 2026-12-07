import { create } from "zustand";
import { CATEGORIES, DISHES, KITCHENS, type CategoryId, type Dish } from "./catalog.ts";

export const DROPS = [
  "Lower East Side",
  "Bed-Stuy",
  "Chelsea",
  "Long Island City",
  "Greenpoint",
  "Seaport",
  "Bushwick",
  "Gramercy",
] as const;

export type Drop = (typeof DROPS)[number];
export const DEFAULT_DELIVERY_AREA: Drop = DROPS[0];
export type MenuFilter = CategoryId | "popular" | "all" | "vegetarian";

/* Areas a sentence names with "the", as a New Yorker would. */
const WITH_THE = new Set<string>(["Lower East Side", "Seaport"]);

/** A delivery area as it reads inside a sentence: "the Lower East Side", "Chelsea". */
export function deliveryPlace(area: string): string {
  const place = area.trim() || DEFAULT_DELIVERY_AREA;
  return WITH_THE.has(place) ? `the ${place}` : place;
}

export function matchesMenuFilter(dish: Pick<Dish, "category" | "dietary">, filter: MenuFilter) {
  if (filter === "all" || filter === "popular") return true;
  if (filter === "vegetarian") {
    return dish.dietary === "vegetarian" || dish.dietary === "vegan";
  }
  return dish.category === filter;
}

/* Lower-cased words of letters and digits: "Pan-fried" is "pan" and "fried". */
const wordsOf = (text: string) =>
  text
    .toLowerCase()
    .split(/[^\p{L}\p{N}]+/u)
    .filter(Boolean);

/** Every word a search may match for a dish: its own words, its category, and its kitchen's
 *  name, neighborhood and cuisine. A vegan dish is also vegetarian. */
function searchText(dish: Dish): string[] {
  const kitchen = KITCHENS.find((k) => k.id === dish.kitchenId);
  const category = CATEGORIES.find((c) => c.id === dish.category);
  return wordsOf(
    [
      dish.name,
      dish.description,
      dish.category,
      category?.label,
      dish.dietary === "vegan" ? "vegan vegetarian" : dish.dietary,
      kitchen?.name,
      kitchen?.neighborhood,
      kitchen?.cuisine,
    ]
      .filter(Boolean)
      .join(" "),
  );
}

/** The words a search looks for. A one-letter word would match most of the menu, so it is
 *  left out, and a query of nothing else is not a search. */
export function searchWords(query: string): string[] {
  return wordsOf(query).filter((word) => word.length >= 2);
}

/** Whether the customer has typed a search, rather than nothing or a single letter. */
export function isSearch(query: string): boolean {
  return searchWords(query).length > 0;
}

/** The other whole words a search word stands for, by the regular English plurals: "burgers"
 *  is "burger", "tomatoes" "tomato", "dishes" "dish", "pies" "pie", "berries" "berry", and
 *  "berry" is "berries". "rices" is "rice" and never "ric". */
function otherForms(word: string): string[] {
  if (/[^aeiou]y$/.test(word)) return [`${word.slice(0, -1)}ies`];
  if (word.length < 4 || !word.endsWith("s")) return [];
  const forms = [word.slice(0, -1)];
  if (word.length > 4 && word.endsWith("ies")) forms.push(`${word.slice(0, -3)}y`);
  else if (/(s|x|z|ch|sh|o)es$/.test(word)) forms.push(word.slice(0, -2));
  return forms;
}

/** Whether a dish answers every word of a search. A word matches where it begins a word of the
 *  dish's text, so "ram" finds ramen, or where one of its other forms is a whole word there, so
 *  "fries" never finds "pan-fried". */
export function matchesSearch(dish: Dish, query: string): boolean {
  const words = searchWords(query);
  if (words.length === 0) return true;
  const text = searchText(dish);
  return words.every(
    (word) =>
      text.some((found) => found.startsWith(word)) ||
      otherForms(word).some((form) => text.includes(form)),
  );
}

/** The dishes the menu shows. Popular is the catalog's featured dishes until the customer
 *  searches; a search reaches the whole menu, narrowed only by a cuisine or dietary filter. */
export function menuDishes(filter: MenuFilter, query: string): Dish[] {
  if (filter === "popular" && !isSearch(query)) return DISHES.filter((dish) => dish.featured);
  return DISHES.filter((dish) => matchesMenuFilter(dish, filter) && matchesSearch(dish, query));
}

/** The results heading for a search: "1 dish for “ramen”", "3 dishes for “vegan”". */
export function resultsHeading(count: number, query: string): string {
  return `${count} ${count === 1 ? "dish" : "dishes"} for “${query.trim()}”`;
}

/** The first sentence of the empty state, which heads the empty results. */
export function nothingFor(query: string): string {
  return `Nothing for “${query.trim()}” yet.`;
}

/** What the page says when a search finds nothing. */
export function noResults(query: string): string {
  return `${nothingFor(query)} Try wings, ramen or vegan.`;
}

/** What the results status says for a search: its count, or the empty state. */
export function searchOutcome(count: number, query: string): string {
  return count ? resultsHeading(count, query) : noResults(query);
}

interface MenuState {
  query: string;
  filter: MenuFilter;
  drop: Drop | null;
  /** Whether the home page's own search is on screen, so the header keeps its search out of
   *  the way. Only the home page reads it. */
  heroSearchInView: boolean;
  /** The query the customer last submitted with **Find food** or Enter, until they type again.
   *  The results status speaks at once for it, and only after a pause while they type. */
  submitted: string | null;
  /** Search the whole menu: a search replaces any cuisine or dietary filter. */
  search: (query: string) => void;
  submit: () => void;
  /** Browse by a filter: choosing one clears the search. */
  browse: (filter: MenuFilter) => void;
  setDrop: (drop: Drop) => void;
}

export const useMenu = create<MenuState>((set) => ({
  query: "",
  filter: "popular",
  drop: DEFAULT_DELIVERY_AREA,
  heroSearchInView: true,
  submitted: null,
  search: (query) => set({ query, filter: "popular", submitted: null }),
  submit: () => set((state) => ({ submitted: state.query })),
  browse: (filter) => set({ filter, query: "", submitted: null }),
  setDrop: (drop) => set({ drop }),
}));
