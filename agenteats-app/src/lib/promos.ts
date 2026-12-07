import { dishById, type Dish } from "./catalog.ts";

export interface PromoLine {
  dishId: string;
  qty: number;
}

export interface Promo {
  code: string;
  name: string;
  headline: string;
  detail: string;
  discount: (lines: PromoLine[]) => number;
  appliesTo: (dish: Dish) => boolean;
}

function money(n: number) {
  return Math.round(n * 100) / 100;
}

function subtotal(lines: PromoLine[], pred?: (dish: Dish) => boolean) {
  return lines.reduce((sum, line) => {
    const dish = dishById(line.dishId);
    if (!dish) return sum;
    if (pred && !pred(dish)) return sum;
    return sum + dish.price * line.qty;
  }, 0);
}

/* One standing promotion, not one per event.
 *
 * `GAMEDAY40` is the thread through the whole workshop. It is the code a customer
 * types, and `GAMEDAY1` is the row it decrements in `promo_counters` - the row
 * Super Bowl contends on, and the promoted SKU whose abandoned cart lines are
 * what Midweek's rush loads. See `aurora_pg_scenarios.agenteats.journey`, which
 * asserts the two stay in step.
 *
 * So it must not be renamed per event. A code that changed on Wednesday would
 * break the one thing that makes the before/after land: the same customer
 * repeating the same action. What varies across the week is the *pressure* on
 * that one promotion, which is a better story than three unrelated coupons -
 * the same row simply gets hotter.
 *
 * The copy is occasion-neutral for that reason. "Until the final whistle" and a
 * 6-8 PM window read wrong at a Wednesday lunch, and Midweek Munch is a
 * Wednesday lunch. "Game Day 40" stays as the promotion's brand, because a brand
 * is not a schedule.
 */
export const PROMOS: Promo[] = [
  {
    code: "GAMEDAY40",
    name: "Game Day 40",
    headline: "40% off your order, all week long",
    detail: "Every day · busiest on game day · Manhattan, Brooklyn & Queens",
    discount: (lines) => money(subtotal(lines) * 0.4),
    appliesTo: () => true,
  },
];

export const FEATURED_PROMO = PROMOS[0];

export function promoByCode(raw: string) {
  const code = raw.trim().toUpperCase();
  return PROMOS.find((p) => p.code === code);
}

export function discountFor(lines: PromoLine[], code: string | null) {
  if (!code) return 0;
  const promo = promoByCode(code);
  if (!promo) return 0;
  return promo.discount(lines);
}
