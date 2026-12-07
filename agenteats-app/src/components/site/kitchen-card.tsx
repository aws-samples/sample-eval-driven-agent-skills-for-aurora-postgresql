import { Link } from "@tanstack/react-router";
import { type Kitchen } from "@/lib/catalog";
import { FoodPicture } from "./food-picture";

/** A kitchen, one link, titled under the Kitchens page's heading. */
export function KitchenCard({ kitchen }: { kitchen: Kitchen }) {
  return (
    <Link
      to="/kitchens/$id"
      params={{ id: kitchen.id }}
      className="group block rounded-lg bg-tile pb-4"
    >
      <div className="overflow-hidden rounded-t-lg">
        <FoodPicture
          src={kitchen.image}
          alt=""
          sizes="(min-width: 1024px) 25vw, 50vw"
          className="aspect-photo w-full object-cover transition-transform duration-500 ease-out motion-safe:group-hover:scale-103"
        />
      </div>
      <h2 className="px-3 pt-3 text-base font-semibold text-ink sm:px-4">{kitchen.name}</h2>
      <p className="mt-0.5 px-3 text-xs text-ink-3 sm:px-4">
        {kitchen.cuisine} · {kitchen.neighborhood}
      </p>
    </Link>
  );
}
