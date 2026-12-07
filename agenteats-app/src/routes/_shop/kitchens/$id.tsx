import { createFileRoute, Link } from "@tanstack/react-router";
import { ChevronLeft } from "lucide-react";
import { DishCard } from "@/components/site/dish-card";
import { FoodPicture } from "@/components/site/food-picture";
import { dishesForKitchen, kitchenById } from "@/lib/catalog";
import { cn } from "@/lib/utils";
import { PAGE } from "@/components/site/page";

export const Route = createFileRoute("/_shop/kitchens/$id")({
  head: ({ params }) => ({
    meta: [{ title: `${kitchenById(params.id)?.name ?? "Kitchen not found"} · AgentEats` }],
  }),
  component: KitchenPage,
});

const BACK =
  "inline-flex min-h-11 items-center gap-0.5 text-sm font-medium text-ink-2 hover:text-ink";

function KitchenPage() {
  const { id } = Route.useParams();
  const kitchen = kitchenById(id);
  const dishes = dishesForKitchen(id);

  if (!kitchen) {
    return (
      <>
        <div className={cn(PAGE, "pb-16 pt-12")}>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">Kitchen not found</h1>
          <Link to="/kitchens" className={`${BACK} mt-4`}>
            <ChevronLeft className="size-4" aria-hidden />
            All kitchens
          </Link>
        </div>
      </>
    );
  }

  return (
    <>
      <div className={cn(PAGE, "pb-16 pt-4 lg:pt-6")}>
        <Link to="/kitchens" className={BACK}>
          <ChevronLeft className="size-4" aria-hidden />
          All kitchens
        </Link>
        <FoodPicture
          src={kitchen.image}
          alt=""
          sizes="(min-width: 1440px) 1352px, 100vw"
          eager
          className="mt-2 h-56 w-full rounded-xl object-cover sm:h-80 lg:h-96"
        />
        <div className="mt-8 max-w-2xl">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">{kitchen.name}</h1>
          <p className="mt-2 text-base font-medium text-ink-2">
            {kitchen.cuisine} · {kitchen.neighborhood}
          </p>
          <p className="mt-4 text-xl text-ink-2">{kitchen.blurb}</p>
        </div>
        <section aria-labelledby="kitchen-menu" className="mt-14">
          <h2 id="kitchen-menu" className="text-2xl font-semibold tracking-tight">
            Menu
          </h2>
          <div className="mt-6 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3">
            {dishes.map((dish) => (
              <DishCard key={dish.id} dish={dish} sizes="(min-width: 1024px) 33vw, 50vw" />
            ))}
          </div>
        </section>
      </div>
    </>
  );
}
