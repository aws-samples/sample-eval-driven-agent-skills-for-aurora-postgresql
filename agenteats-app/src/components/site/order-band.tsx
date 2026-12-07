import { Link } from "@tanstack/react-router";
import { ChevronRight } from "lucide-react";
import { dishById } from "@/lib/catalog";
import type { StorefrontOrder } from "@/lib/workshop/storefront-live";
import { FoodPicture } from "./food-picture";
import { cn } from "@/lib/utils";
import { PAGE } from "./page";

/** The customer's placed order, one tap from its tracker. It states only what the order record
 *  holds, never a delivery status it has not read. Its link keeps the confirmation's **Track this
 *  order** wording, which the workshop guides quote. Below 400 px it drops the picture and says
 *  "Order", so the ID, the item count and the area each stay whole. */
export function OrderBand({ order }: { order: StorefrontOrder }) {
  const dish = dishById(order.lead_dish_id);
  const count = order.lines.reduce((total, line) => total + line.qty, 0);
  return (
    <section aria-label="Your order" className={cn(PAGE, "pt-4")}>
      <div className="flex items-center gap-3 rounded-card bg-tile py-2 pl-2 pr-2 sm:pr-3">
        {dish ? (
          <FoodPicture
            src={dish.image}
            alt=""
            sizes="48px"
            className="hidden size-12 shrink-0 rounded-md object-cover min-[400px]:block"
          />
        ) : null}
        <p className={cn("min-w-0 flex-1 pl-2 text-sm", dish && "min-[400px]:pl-0")}>
          <span className="block font-semibold text-ink">
            <span className="min-[400px]:hidden">Order</span>
            <span className="hidden min-[400px]:inline">Your order</span>{" "}
            <span className="whitespace-nowrap tabular">{order.id}</span>
          </span>
          <span className="block text-ink-2">
            {count} {count === 1 ? "item" : "items"} · {order.address}
          </span>
        </p>
        <Link
          to="/track"
          className="inline-flex min-h-11 shrink-0 items-center gap-0.5 rounded-pill px-2 text-sm font-medium text-accent-ink hover:underline"
        >
          Track this order
          <ChevronRight className="size-4" aria-hidden />
        </Link>
      </div>
    </section>
  );
}
