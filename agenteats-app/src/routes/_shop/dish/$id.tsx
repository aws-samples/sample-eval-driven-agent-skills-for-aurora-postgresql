import { createFileRoute, Link } from "@tanstack/react-router";
import { ChevronLeft, ChevronRight, Leaf } from "lucide-react";
import { BagControl } from "@/components/site/bag-control";
import { DishCard } from "@/components/site/dish-card";
import { FoodPicture } from "@/components/site/food-picture";
import { useCart } from "@/lib/cart";
import { DISHES, dietaryLabel, dishById, formatPrice, kitchenById, type Dish } from "@/lib/catalog";
import { discountFor, FEATURED_PROMO } from "@/lib/promos";
import { cn } from "@/lib/utils";
import { PAGE } from "@/components/site/page";

export const Route = createFileRoute("/_shop/dish/$id")({
  head: ({ params }) => ({
    meta: [{ title: `${dishById(params.id)?.name ?? "Dish not found"} · AgentEats` }],
  }),
  component: DishPage,
});

function DishPage() {
  const { id } = Route.useParams();
  const dish = dishById(id);
  const promo = useCart((s) => s.promo);
  const applyPromo = useCart((s) => s.applyPromo);

  if (!dish) {
    return (
      <>
        <div className={cn(PAGE, "pb-16 pt-12")}>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">
            This dish isn’t on the menu
          </h1>
          <Link
            to="/"
            className="mt-4 inline-flex min-h-11 items-center gap-0.5 text-sm font-medium text-ink-2 hover:text-ink"
          >
            <ChevronLeft className="size-4" aria-hidden />
            Back to the menu
          </Link>
        </div>
      </>
    );
  }

  const kitchen = kitchenById(dish.kitchenId);
  const off = discountFor([{ dishId: dish.id, qty: 1 }], promo);

  return (
    <>
      <div
        className={cn(
          PAGE,
          "grid gap-8 pt-6 lg:grid-cols-[minmax(0,7fr)_minmax(0,5fr)] lg:items-start lg:gap-14 lg:pt-10",
        )}
      >
        <FoodPicture
          src={dish.image}
          alt={dish.name}
          sizes="(min-width: 1024px) 58vw, 100vw"
          eager
          className="aspect-photo w-full rounded-xl object-cover"
        />
        <div className="lg:pt-2">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">{dish.name}</h1>
          {kitchen ? (
            <Link
              to="/kitchens/$id"
              params={{ id: kitchen.id }}
              className="mt-1 inline-flex min-h-11 items-center gap-0.5 text-base font-medium text-ink-2 hover:text-ink"
            >
              {kitchen.name} · {kitchen.neighborhood}
              <ChevronRight className="size-4" aria-hidden />
            </Link>
          ) : null}
          <p className="mt-3 text-xl text-ink-2">{dish.description}</p>
          {dish.dietary ? (
            <p className="mt-4 inline-flex items-center gap-1.5 text-sm font-medium text-ink">
              <Leaf className="size-4" aria-hidden />
              {dietaryLabel(dish.dietary)}
            </p>
          ) : null}
          <p className="mt-6 text-2xl font-semibold tabular">
            {off > 0 ? (
              <>
                <span className="mr-2 text-xl font-normal text-ink-2 line-through">
                  {formatPrice(dish.price)}
                </span>
                <span className="text-ink">
                  {formatPrice(Math.round((dish.price - off) * 100) / 100)}
                </span>
              </>
            ) : (
              formatPrice(dish.price)
            )}
          </p>
          {FEATURED_PROMO.appliesTo(dish) ? (
            off > 0 ? (
              <p className="mt-1 text-sm text-ink-2">{FEATURED_PROMO.code} applied · 40% off</p>
            ) : (
              <button
                type="button"
                onClick={() => applyPromo(FEATURED_PROMO.code)}
                className="mt-1 inline-flex min-h-11 items-center text-sm font-medium text-accent-ink hover:underline"
              >
                Apply {FEATURED_PROMO.code} for 40% off
              </button>
            )
          ) : null}
          <div className="mt-6">
            <BagControl dish={dish} look="page" />
          </div>
          <Nutrition dish={dish} />
        </div>
      </div>
      <Related dish={dish} />
    </>
  );
}

/** The kitchen's other dishes, then the same dish type from other kitchens. */
function Related({ dish }: { dish: Dish }) {
  const related = DISHES.filter((d) => d.id !== dish.id && d.kitchenId === dish.kitchenId)
    .concat(
      DISHES.filter(
        (d) => d.id !== dish.id && d.category === dish.category && d.kitchenId !== dish.kitchenId,
      ),
    )
    .slice(0, 4);
  if (related.length === 0) return null;
  return (
    <section aria-labelledby="related-heading" className={cn(PAGE, "pt-16 lg:pt-24")}>
      <h2 id="related-heading" className="text-2xl font-semibold tracking-tight sm:text-4xl">
        You might also like
      </h2>
      <div className="mt-6 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        {related.map((d) => (
          <DishCard key={d.id} dish={d} />
        ))}
      </div>
    </section>
  );
}

function Nutrition({ dish }: { dish: Dish }) {
  const nutrition = [
    { name: "Calories", value: `${dish.calories}` },
    { name: "Protein", value: `${dish.protein} g` },
    { name: "Fat", value: `${dish.fat} g` },
    { name: "Carbs", value: `${dish.carbs} g` },
  ];
  return (
    <dl className="mt-10 grid grid-cols-4 divide-x divide-line rounded-card bg-tile py-4 text-center">
      {nutrition.map((item) => (
        <div key={item.name} className="px-2">
          <dt className="text-xs text-ink-2">{item.name}</dt>
          <dd className="mt-1 text-base font-semibold tabular text-ink">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
