import { createFileRoute, Link } from "@tanstack/react-router";
import { FoodPicture } from "@/components/site/food-picture";
import { LiveTrackerPanel } from "@/components/site/live-tracker";
import { StartNewOrder } from "@/components/site/start-new-order";
import { PageReturnToLab } from "@/components/site/return-to-lab";
import { useCart, type PlacedOrder } from "@/lib/cart";
import { dishById, formatPrice, kitchenById } from "@/lib/catalog";
import { formatStageTime } from "@/lib/workshop/storefront-live";

export const Route = createFileRoute("/_shop/track")({
  head: () => ({ meta: [{ title: "Your order · AgentEats" }] }),
  component: TrackPage,
});

const PANEL = "mt-8 rounded-xl bg-tile px-6 py-12 text-center sm:py-16";
const ACTION =
  "mt-6 inline-flex h-12 items-center rounded-pill bg-accent px-6 text-base font-medium text-on-accent transition-colors duration-150 hover:bg-accent-strong";

function TrackPage() {
  const order = useCart((s) => s.order);
  const orderHydration = useCart((s) => s.orderHydration);
  const setOrderHydration = useCart((s) => s.setOrderHydration);

  return (
    <>
      <div className="mx-auto max-w-6xl px-4 pb-16 pt-8 sm:px-6 lg:pt-12">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-4xl">Your order</h1>
          <div className="flex flex-wrap items-center gap-3">
            {order ? <StartNewOrder /> : null}
            <PageReturnToLab orderOnly />
          </div>
        </div>
        {order ? (
          <>
            <p className="mt-2 text-base text-ink-2">
              <span className="tabular">{order.id}</span> · placed at{" "}
              {formatStageTime(order.placed_at)} · {order.address}
            </p>
            <div className="mt-8 grid gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] lg:items-start">
              <LiveTrackerPanel orderReference={order.id} />
              <OrderSummary order={order} />
            </div>
          </>
        ) : orderHydration.state === "unavailable" ? (
          <section aria-live="polite" className={PANEL}>
            <h2 className="text-xl font-semibold">We couldn’t load your order</h2>
            <p className="mx-auto mt-2 max-w-md text-base text-ink-2">
              We couldn’t check for an order, so we can’t say yet whether you have one.
            </p>
            <button
              type="button"
              onClick={() => setOrderHydration({ state: "loading" })}
              className={ACTION}
            >
              Try again
            </button>
          </section>
        ) : orderHydration.state === "empty" ? (
          <section className={PANEL}>
            <h2 className="text-xl font-semibold">No orders yet</h2>
            <p className="mx-auto mt-2 max-w-md text-base text-ink-2">
              Place an order and you can follow it here, stage by stage.
            </p>
            <Link to="/" className={ACTION}>
              Browse the menu
            </Link>
          </section>
        ) : (
          <section aria-live="polite" className={PANEL}>
            <p className="text-base text-ink-2">Looking for your latest order…</p>
          </section>
        )}
      </div>
    </>
  );
}

function OrderSummary({ order }: { order: PlacedOrder }) {
  return (
    <section aria-labelledby="summary-heading" className="rounded-xl bg-tile p-6 sm:p-8">
      <h2 id="summary-heading" className="text-xl font-semibold">
        Order summary
      </h2>
      <ul className="mt-5 space-y-4">
        {order.lines.map((line) => {
          const dish = dishById(line.dish_id);
          if (!dish) return null;
          const kitchen = kitchenById(dish.kitchenId);
          return (
            <li
              key={line.dish_id}
              className="grid grid-cols-[4rem_minmax(0,1fr)_auto] items-center gap-4 text-base"
            >
              <FoodPicture
                src={dish.image}
                alt=""
                sizes="64px"
                className="size-16 rounded-md object-cover"
              />
              <span className="min-w-0">
                <span className="block font-semibold text-ink">{dish.name}</span>
                <span className="block text-sm text-ink-2">
                  {kitchen?.name} · {line.qty} {line.qty === 1 ? "item" : "items"}
                </span>
              </span>
              <span className="tabular text-ink">{formatPrice(line.line_total)}</span>
            </li>
          );
        })}
      </ul>
      <p className="mt-6 flex items-baseline justify-between border-t border-line pt-4 text-base font-semibold">
        <span>Total</span>
        <span className="text-xl tabular">{formatPrice(order.total)}</span>
      </p>
      {order.discount > 0 ? (
        <p className="mt-1 text-sm tabular text-ink-2">
          {order.promo_code} saved {formatPrice(order.discount)}
        </p>
      ) : null}
    </section>
  );
}
