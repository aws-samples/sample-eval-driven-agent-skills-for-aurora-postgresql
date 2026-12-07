import catalog from "../../../backend/workshop_backend/storefront_catalog.json" with { type: "json" };

export type CategoryId =
  "wings" | "burgers" | "pizza" | "noodles" | "dumplings" | "tacos" | "fish" | "dessert";

export type DietaryTag = "vegetarian" | "vegan";

export interface Kitchen {
  id: string;
  name: string;
  neighborhood: string;
  cuisine: string;
  blurb: string;
  image: string;
  featuredDishId: string;
}

export interface Dish {
  id: string;
  kitchenId: string;
  name: string;
  description: string;
  price: number;
  category: CategoryId;
  image: string;
  calories: number;
  protein: number;
  fat: number;
  carbs: number;
  featured?: boolean;
  dietary?: DietaryTag;
}

export const CATEGORIES = catalog.categories as { id: CategoryId; label: string }[];
export const KITCHENS = catalog.kitchens as Kitchen[];
export const DISHES = catalog.dishes as Dish[];

export function kitchenById(id: string) {
  return KITCHENS.find((kitchen) => kitchen.id === id);
}

export function dishById(id: string) {
  return DISHES.find((dish) => dish.id === id);
}

export function dishesForKitchen(kitchenId: string) {
  return DISHES.filter((dish) => dish.kitchenId === kitchenId);
}

/** Widths of the AVIF copies that `scripts/food-variants.mjs` writes beside each food photograph.
 * The JPEG itself stays the fallback. */
export const FOOD_WIDTHS = [480, 800, 1440] as const;

/** The AVIF `srcset` for a food photograph: `/food/burger.jpg` gives
 * `/food/burger-480.avif 480w, /food/burger-800.avif 800w, /food/burger-1440.avif 1440w`. */
export function foodSrcSet(image: string): string {
  const stem = image.replace(/\.jpg$/, "");
  return FOOD_WIDTHS.map((width) => `${stem}-${width}.avif ${width}w`).join(", ");
}

export function formatPrice(n: number) {
  return `$${n.toFixed(n % 1 === 0 ? 0 : 2)}`;
}

export function dietaryLabel(tag: DietaryTag) {
  return tag === "vegan" ? "Vegan" : "Vegetarian";
}
