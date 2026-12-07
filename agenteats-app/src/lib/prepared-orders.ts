import { dishById, kitchenById } from "./catalog.ts";

export type PreparedOrderLab = "midweek" | "friday" | "superbowl";

/** Menu shortcuts and navigation context only. These catalog IDs do not select a live lane,
 * database restaurant, incident or recovery receipt. Checkout remains the storefront's. */
export const PREPARED_ORDERS = {
  midweek: {
    customer: "Maya R",
    portrait: "/people/maya-r.jpg",
    area: "Lower East Side",
    dishId: "spinach-chive-dumplings",
    title: "Midweek Munch",
  },
  friday: {
    customer: "Omar F",
    portrait: "/people/omar-f.jpg",
    area: "Bed-Stuy",
    dishId: "wings-8",
    title: "Friday Frenzy",
  },
  superbowl: {
    customer: "Alex K",
    portrait: "/people/alex-k.jpg",
    area: "Chelsea",
    dishId: "burrata-pizza",
    title: "Super Bowl Sunday",
  },
} as const;

/** The storefront's standing promotion. A prepared order arrives with it applied through the
 * cart's own promo logic; the participant can still remove it. */
export const PREPARED_PROMO_CODE = "GAMEDAY40";

export function isPreparedOrderLab(value: unknown): value is PreparedOrderLab {
  return value === "midweek" || value === "friday" || value === "superbowl";
}

export function preparedOrder(lab: PreparedOrderLab) {
  const preset = PREPARED_ORDERS[lab];
  const dish = dishById(preset.dishId);
  const kitchen = dish && kitchenById(dish.kitchenId);
  if (!dish || !kitchen) throw new Error(`Prepared order is missing from the menu: ${lab}`);
  return { ...preset, dish, kitchen };
}

export interface OrderLabContext {
  lab: PreparedOrderLab;
  orderReference: string;
}

/** A navigation hint is useful only for the confirmed order it was saved with. It never
 * establishes a live incident, successful recovery or completion of a workshop step. */
export function labForOrder(context: OrderLabContext | null, orderReference: string | null) {
  return context && isPreparedOrderLab(context.lab) && context.orderReference === orderReference
    ? context.lab
    : null;
}

export function matchesPreparedOrder(
  lab: PreparedOrderLab,
  lines: readonly { dishId: string; qty: number }[],
  address: string,
  promo: string | null,
) {
  const preset = PREPARED_ORDERS[lab];
  return (
    lines.length === 1 &&
    lines[0].dishId === preset.dishId &&
    lines[0].qty === 1 &&
    address === preset.area &&
    (promo === null || promo === PREPARED_PROMO_CODE)
  );
}
