import { Link } from "@tanstack/react-router";
import { dietaryLabel, formatPrice, kitchenById, type Dish } from "@/lib/catalog";
import { useCart } from "@/lib/cart";
import { discountFor, FEATURED_PROMO } from "@/lib/promos";
import { BagControl } from "./bag-control";
import { FoodPicture } from "./food-picture";

/* The grid's slot: four across on a laptop, two across on a phone. */
const CARD_SIZES = "(min-width: 1024px) 25vw, 50vw";

/** One dish, one link: the picture and the name open the dish, and the bag control sits
 *  beside the price. Two fit across a phone, so the price and the control wrap when narrow.
 *  Under the name is the kitchen and, as the comp has it, the dish's diet where it has one and
 *  otherwise the kitchen's neighborhood. */
export function DishCard({ dish, sizes = CARD_SIZES }: { dish: Dish; sizes?: string }) {
  const promo = useCart((s) => s.promo);
  const kitchen = kitchenById(dish.kitchenId);
  const off = discountFor([{ dishId: dish.id, qty: 1 }], promo);
  const salePrice = Math.round((dish.price - off) * 100) / 100;

  return (
    <article className="group flex min-w-0 flex-col rounded-lg bg-tile">
      <Link to="/dish/$id" params={{ id: dish.id }} className="block rounded-t-lg">
        <div className="overflow-hidden rounded-t-lg">
          <FoodPicture
            src={dish.image}
            alt=""
            sizes={sizes}
            className="aspect-photo w-full object-cover transition-transform duration-500 ease-out motion-safe:group-hover:scale-103"
          />
        </div>
        <h3 className="px-3 pt-3 text-base font-semibold text-ink sm:px-4 sm:pt-3.5">
          {dish.name}
        </h3>
      </Link>
      {kitchen ? (
        <p className="mt-0.5 px-3 text-xs text-ink-3 sm:px-4">
          {kitchen.name} · {dish.dietary ? dietaryLabel(dish.dietary) : kitchen.neighborhood}
        </p>
      ) : null}
      <div className="mt-auto flex flex-wrap items-center justify-between gap-2 px-3 pb-3 pt-3 sm:px-4 sm:pb-4">
        <p className="text-base tabular">
          {off > 0 ? (
            <>
              <span className="mr-1.5 text-sm text-ink-3 line-through">
                {formatPrice(dish.price)}
              </span>
              <span className="font-semibold text-ink">{formatPrice(salePrice)}</span>
              <span className="block text-xs text-ink-3">{FEATURED_PROMO.code} applied</span>
            </>
          ) : (
            <span className="font-semibold text-ink">{formatPrice(dish.price)}</span>
          )}
        </p>
        <BagControl dish={dish} look="card" />
      </div>
    </article>
  );
}
